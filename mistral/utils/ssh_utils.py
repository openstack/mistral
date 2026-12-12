# Copyright 2014 - Mirantis, Inc.
#
#    Licensed under the Apache License, Version 2.0 (the "License");
#    you may not use this file except in compliance with the License.
#    You may obtain a copy of the License at
#
#        http://www.apache.org/licenses/LICENSE-2.0
#
#    Unless required by applicable law or agreed to in writing, software
#    distributed under the License is distributed on an "AS IS" BASIS,
#    WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
#    See the License for the specific language governing permissions and
#    limitations under the License.

from os import path

import io
import ipaddress
import re
import select
import shlex
import time

from oslo_config import cfg
from oslo_log import log as logging
import paramiko
from paramiko.ecdsakey import ECDSAKey
from paramiko.ed25519key import Ed25519Key
from paramiko.rsakey import RSAKey
from paramiko.ssh_exception import PasswordRequiredException
from paramiko.ssh_exception import SSHException

from mistral import exceptions as exc
from mistral.utils import egress


SSH_PORT = 22
LOG = logging.getLogger(__name__)


def _connect_timeouts():
    timeout = cfg.CONF.action_std_ssh.connect_timeout or None

    return {
        'timeout': timeout,
        'banner_timeout': timeout,
        'auth_timeout': timeout,
    }


def _read_output(chan):
    max_size = cfg.CONF.action_std_ssh.max_output_size_bytes
    timeout = cfg.CONF.action_std_ssh.exec_timeout
    deadline = time.monotonic() + timeout if timeout else None

    stdout = bytearray()
    stderr = bytearray()

    while True:
        wait = 1.0

        if deadline is not None:
            wait = deadline - time.monotonic()

            if wait <= 0:
                raise exc.ActionException(
                    "SSH command did not finish within %s seconds." % timeout
                )

        if chan.recv_ready():
            stdout += chan.recv(65536)
        elif chan.recv_stderr_ready():
            stderr += chan.recv_stderr(65536)
        elif chan.exit_status_ready():
            break
        else:
            # The exit status alone does not wake select, hence the cap.
            select.select([chan], [], [], min(wait, 1.0))

        if max_size and len(stdout) + len(stderr) > max_size:
            raise exc.ActionException(
                "SSH command output is too large (limit=%s bytes)." % max_size
            )

    return stdout.decode('utf-8'), stderr.decode('utf-8')


def _resolve_private_key_path(private_key_filename):
    key_dir = path.realpath(
        path.expanduser(cfg.CONF.action_std_ssh.private_key_dir)
    )
    key_path = path.realpath(path.join(key_dir, private_key_filename))

    if path.commonpath([key_dir, key_path]) != key_dir:
        raise exc.DataAccessException(
            "Private key file must be located in the [action_std_ssh] "
            "private_key_dir directory. Actual: %s" % private_key_filename
        )

    return key_path


def _to_paramiko_private_key(
    private_key_filename, private_key=None, password=None
):

    if private_key_filename:
        private_key_path = _resolve_private_key_path(private_key_filename)

    exception = None
    for pkey_class in (RSAKey, ECDSAKey, Ed25519Key):
        try:
            if private_key:
                return pkey_class.from_private_key(
                    file_obj=io.StringIO(private_key), password=password
                )
            if private_key_filename:
                return pkey_class.from_private_key_file(
                    filename=private_key_path, password=password
                )
        except (IOError, PasswordRequiredException, SSHException) as e:
            exception = e
    if exception is not None:
        raise exception

    return None


_HOSTNAME_RE = re.compile(
    r'[A-Za-z0-9]([A-Za-z0-9_-]{0,61}[A-Za-z0-9])?'
    r'(\.[A-Za-z0-9]([A-Za-z0-9_-]{0,61}[A-Za-z0-9])?)*'
)


def _validate_host_literal(host):
    if isinstance(host, str):
        try:
            ip = ipaddress.ip_address(host)
        except ValueError:
            ip = None

        if ip is not None:
            if not getattr(ip, 'scope_id', None):
                return
        elif len(host) <= 253 and _HOSTNAME_RE.fullmatch(host):
            return

    raise exc.ActionException(
        "Invalid host: it must be a hostname or an IP address."
    )


def _connect(host, username, password=None, pkey=None, proxy=None):
    LOG.debug('Creating SSH connection to %s', host)

    ssh_client = paramiko.SSHClient()
    ssh_client.set_missing_host_key_policy(paramiko.AutoAddPolicy())

    ssh_client.connect(
        host,
        username=username,
        password=password,
        pkey=pkey,
        sock=proxy,
        look_for_keys=False,
        allow_agent=False,
        **_connect_timeouts(),
    )

    return ssh_client


def _connect_to_any(host, addresses, connect):
    error = OSError("Host %s does not resolve." % host)

    for address in addresses:
        try:
            return connect(address)
        except OSError as e:
            error = e

    raise error


def _cleanup(ssh_client):
    ssh_client.close()


def _execute_command(ssh_client, cmd, get_stderr=False, raise_when_error=True):
    try:
        chan = ssh_client.get_transport().open_session(
            timeout=cfg.CONF.action_std_ssh.connect_timeout or None
        )
        chan.exec_command(cmd)

        stdout, stderr = _read_output(chan)

        ret_code = chan.recv_exit_status()

        if ret_code and raise_when_error:
            raise RuntimeError(
                "Cmd: %s\nReturn code: %s\nstdout: %s"
                % (cmd, ret_code, stdout)
            )
        if get_stderr:
            return ret_code, stdout, stderr
        else:
            return ret_code, stdout
    finally:
        _cleanup(ssh_client)


def execute_command_via_gateway(
    cmd,
    host,
    username,
    private_key_filename,
    gateway_host,
    gateway_username=None,
    proxy_command=None,
    password=None,
    private_key=None,
):
    LOG.debug('Creating SSH connection')

    _validate_host_literal(host)

    private_key = _to_paramiko_private_key(
        private_key_filename, private_key, password
    )

    proxy = None

    if proxy_command:
        # SECURITY: paramiko.ProxyCommand runs the given string as a local
        # subprocess on the executor host (before any SSH authentication),
        # so a caller-supplied proxy_command is a remote code execution
        # vector. Only run commands an operator has explicitly allow-listed
        # via [action_std_ssh] allowed_proxy_commands (empty by default,
        # which rejects proxy_command entirely). Match by exact string to
        # avoid argument smuggling.
        allowed = cfg.CONF.action_std_ssh.allowed_proxy_commands

        if proxy_command not in allowed:
            raise exc.ActionException(
                "proxy_command is not permitted. An administrator must add "
                "the exact command to the [action_std_ssh] "
                "allowed_proxy_commands configuration option to enable it."
            )

        LOG.debug('Creating proxy using command: %s', proxy_command)

        proxy = paramiko.ProxyCommand(proxy_command)
    else:
        addresses = egress.validate_host(
            gateway_host, SSH_PORT, 'action_std_ssh'
        )

    _proxy_ssh_client = paramiko.SSHClient()
    _proxy_ssh_client.set_missing_host_key_policy(paramiko.AutoAddPolicy())

    LOG.debug('Connecting to proxy gateway at: %s', gateway_host)

    if not gateway_username:
        gateway_username = username

    connect_kwargs = dict(
        username=gateway_username,
        pkey=private_key,
        sock=proxy,
        look_for_keys=False,
        allow_agent=False,
        **_connect_timeouts(),
    )

    if proxy_command:
        _proxy_ssh_client.connect(gateway_host, **connect_kwargs)
    else:
        _connect_to_any(
            gateway_host,
            addresses,
            lambda a: _proxy_ssh_client.connect(a, **connect_kwargs),
        )

    proxy = _proxy_ssh_client.get_transport().open_session(
        timeout=cfg.CONF.action_std_ssh.connect_timeout or None
    )
    proxy.exec_command("nc {0} 22".format(shlex.quote(host)))

    ssh_client = _connect(
        host, username=username, pkey=private_key, proxy=proxy
    )

    try:
        return _execute_command(
            ssh_client, cmd, get_stderr=False, raise_when_error=True
        )
    finally:
        _cleanup(_proxy_ssh_client)


def execute_command(
    cmd,
    host,
    username,
    password=None,
    private_key_filename=None,
    private_key=None,
    get_stderr=False,
    raise_when_error=True,
):
    LOG.debug('Creating SSH connection')

    addresses = egress.validate_host(host, SSH_PORT, 'action_std_ssh')

    private_key = _to_paramiko_private_key(
        private_key_filename, private_key, password
    )

    ssh_client = _connect_to_any(
        host,
        addresses,
        lambda a: _connect(a, username, password, private_key),
    )

    LOG.debug("Executing command %s", cmd)

    return _execute_command(ssh_client, cmd, get_stderr, raise_when_error)
