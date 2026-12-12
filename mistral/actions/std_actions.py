# Copyright 2014 - Mirantis, Inc.
# Copyright 2014 - StackStorm, Inc.
# Copyright 2022 - NetCracker Technology Corp.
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

from email import header
from email.mime import multipart
from email.mime import text
import os
import smtplib
import time
from urllib import parse

from oslo_config import cfg
from oslo_log import log as logging
import requests

from mistral import exceptions as exc
from mistral import utils
from mistral.utils import egress
from mistral.utils import javascript
from mistral.utils import redact
from mistral.utils import rest_utils
from mistral.utils import ssh_utils
from mistral_lib import actions

LOG = logging.getLogger(__name__)

CONF = cfg.CONF


def _resolve_ca_bundle(verify):
    if not isinstance(verify, str):
        return verify

    ca_dir = CONF.action_std_http.ca_bundle_dir
    if ca_dir:
        ca_dir = os.path.realpath(os.path.expanduser(ca_dir))
        ca_path = os.path.realpath(os.path.join(ca_dir, verify))
        if os.path.commonpath([ca_dir, ca_path]) == ca_dir:
            return ca_path

    raise exc.DataAccessException(
        "'verify' must be a boolean or a CA bundle path located in the "
        "[action_std_http] ca_bundle_dir directory."
    )


def _check_wait(seconds):
    max_seconds = CONF.action_std_sleep.max_seconds

    if max_seconds and seconds > max_seconds:
        raise exc.ActionException(
            "Requested wait of %s seconds exceeds the maximum allowed "
            "([action_std_sleep] max_seconds=%s)." % (seconds, max_seconds)
        )


class EchoAction(actions.Action):
    """Echo action.

    This action just returns a configured value as a result without doing
    anything else. The value of such action implementation is that it
    can be used in development (for testing), demonstration and designing
    of workflows themselves where echo action can play the role of temporary
    stub.
    """

    def __init__(self, output, delay=0):
        super(EchoAction, self).__init__()

        self.output = output

        try:
            self._delay = float(delay)
            self._delay = 0 if self._delay < 0 else self._delay
        except ValueError:
            self._delay = 0

    def run(self, context):
        LOG.info(
            'Running echo action [output=%s, delay=%s]',
            self.output,
            self._delay,
        )

        _check_wait(self._delay)

        time.sleep(self._delay)

        return self.output

    def test(self, context):
        return 'Echo'

    def __eq__(self, other):
        if type(other) is not EchoAction:
            return False

        if self.output != other.output or self._delay != other._delay:
            return False

        return True


class NoOpAction(actions.Action):
    """No-operation action.

    This action does nothing. It can be mostly useful for testing and
    debugging purposes.
    """

    def run(self, context):
        LOG.info('Running no-op action')

        return None

    def test(self, context):
        return None


class AsyncNoOpAction(NoOpAction):
    """Asynchronous no-operation action."""

    def is_sync(self):
        return False


class FailAction(actions.Action):
    """'Always fail' action.

    If you pass the `error_data` parameter, this action will be failed and
    return this data as error data. Otherwise, the action just throws an
    instance of ActionException.

    This behavior is useful in a number of cases, especially if we need to
    test a scenario where some of workflow tasks fail.

    :param error_data: Action will be failed with this data
    """

    def __init__(self, error_data=None):
        super(FailAction, self).__init__()

        self.error_data = error_data

    def __repr__(self):
        return 'Fail action'

    def run(self, context):
        LOG.info('Running fail action.')

        if self.error_data:
            return actions.Result(error=self.error_data)

        raise exc.ActionException('Fail action expected exception.')

    def test(self, context):
        if self.error_data:
            return actions.Result(error=self.error_data)

        raise exc.ActionException('Fail action expected exception.')


def _read_body(resp, max_size):
    if not max_size:
        return resp.content

    content_length = resp.headers.get('Content-Length')

    if content_length and int(content_length) > max_size:
        raise exc.ActionException(
            "HTTP response is too large (Content-Length=%s, "
            "limit=%s bytes)." % (content_length, max_size)
        )

    body = bytearray()

    for chunk in resp.iter_content(chunk_size=65536):
        body.extend(chunk)

        if len(body) > max_size:
            raise exc.ActionException(
                "HTTP response is too large (limit=%s bytes)." % max_size
            )

    return bytes(body)


class HTTPAction(actions.Action):
    """HTTP action.

    :param url: URL for the new HTTP request.
    :param method: (optional, 'GET' by default) method for the new HTTP
        request.
    :param params: (optional) Dictionary or bytes to be sent in the
        query string for the HTTP request.
    :param body: (optional) Dictionary, bytes, or file-like object to send
        in the body of the HTTP request.
    :param json: (optional) A JSON serializable Python object to send
        in the body of the HTTP request.
    :param headers: (optional) Dictionary of HTTP Headers to send with
        the HTTP request.
    :param cookies: (optional) Dict or CookieJar object to send with
        the HTTP request.
    :param auth: (optional) Auth tuple to enable Basic/Digest/Custom
        HTTP Auth.
    :param timeout: (optional) Float describing the timeout of the request
        in seconds.
    :param allow_redirects: (optional) Boolean. Set to True to follow HTTP
        redirects. Every redirect target is validated against the egress
        policy like the initial URL.
    :param proxies: (optional) Dictionary mapping protocol to the URL of
        the proxy.
    :param verify: (optional) if ``True``, the SSL cert will be verified.
        A CA_BUNDLE path inside [action_std_http] ca_bundle_dir can also be
        provided.
    """

    def __init__(
        self,
        url,
        method="GET",
        params=None,
        body=None,
        json=None,
        headers=None,
        cookies=None,
        auth=None,
        timeout=None,
        allow_redirects=None,
        proxies=None,
        verify=None,
    ):
        super(HTTPAction, self).__init__()

        if auth and len(auth.split(':')) == 2:
            self.auth = (auth.split(':')[0], auth.split(':')[1])
        else:
            self.auth = auth

        if isinstance(headers, dict):
            for key, val in headers.items():
                if isinstance(val, (int, float)):
                    headers[key] = str(val)

        if body and json:
            raise exc.ActionException(
                "Only one of the parameters 'json' and 'body' can be passed"
            )

        self.url = url
        self.method = method
        self.params = params
        self.body = utils.to_json_str(body) if isinstance(body, dict) else body
        self.json = json
        self.headers = headers
        self.cookies = cookies
        self.timeout = timeout
        self.allow_redirects = allow_redirects
        self.proxies = proxies
        self.verify = verify

    def run(self, context):
        # Redact credentials so they never reach the logs: 'auth' holds an
        # HTTP Basic/Digest password or a bearer token, 'cookies' hold
        # session secrets, 'params', 'url' and 'proxies' may carry
        # tokens/API keys or passwords. The raw 'body' is not logged at all.
        if isinstance(self.auth, tuple):
            safe_auth = (self.auth[0], '***') if len(self.auth) > 1 else '***'
        elif self.auth:
            safe_auth = '***'
        else:
            safe_auth = self.auth

        safe_cookies = '***' if self.cookies else self.cookies

        LOG.info(
            "Running HTTP action "
            "[url=%s, method=%s, params=%s, json=%s,"
            " headers=%s, cookies=%s, auth=%s, timeout=%s,"
            " allow_redirects=%s, proxies=%s, verify=%s]",
            redact.redact_url(self.url),
            self.method,
            redact.redact_sensitive(self.params),
            rest_utils.prepare_request_body_log(
                redact.redact_sensitive(self.json)
            ),
            rest_utils.clear_sensitive_headers(self.headers),
            safe_cookies,
            safe_auth,
            self.timeout,
            self.allow_redirects,
            redact.redact_proxies(self.proxies),
            self.verify,
        )

        # The egress session enforces the SSRF policy (scheme, denied
        # CIDRs, allowed hosts) on the URL and on every redirect hop,
        # and pins each connection to the address it validated.
        # See lp-2168429
        with egress.session() as session:
            try:
                url_data = parse.urlsplit(self.url)
                if 'https' == url_data.scheme:
                    action_verify = _resolve_ca_bundle(self.verify)
                else:
                    action_verify = None

                # Default the request timeout so a slow/never-ending peer
                # cannot pin the executor forever.
                timeout = self.timeout
                if timeout is None:
                    timeout = CONF.action_std_http.default_timeout

                resp = session.request(
                    self.method,
                    self.url,
                    params=self.params,
                    data=self.body,
                    json=self.json,
                    headers=self.headers,
                    cookies=self.cookies,
                    auth=self.auth,
                    timeout=timeout,
                    allow_redirects=self.allow_redirects,
                    proxies=egress.pin_proxies(session, self.proxies),
                    verify=action_verify,
                    stream=True,
                )
            except (exc.UrlNotAllowedException, exc.DataAccessException):
                raise
            except Exception as e:
                LOG.exception(
                    "Failed to send HTTP request for action execution: %s",
                    context.execution.action_execution_id,
                )
                raise exc.ActionException(
                    "Failed to send HTTP request: %s" % e
                )

            try:
                resp._content = _read_body(
                    resp, CONF.action_std_http.max_response_size_bytes
                )
            except requests.RequestException as e:
                raise exc.ActionException(
                    "Failed to read HTTP response: %s" % e
                )
            finally:
                resp.close()

        LOG.info("HTTP action response: %s", resp.status_code)
        LOG.debug(
            "HTTP action response body:\n%s",
            rest_utils.prepare_response_body_log(resp.content),
        )

        # Represent important resp data as a dictionary.
        try:
            content = resp.json()
        except Exception:
            LOG.debug("HTTP action response is not json.")
            content = resp.content
            if content and resp.encoding not in (None, 'utf-8'):
                content = content.decode(resp.encoding).encode('utf-8')

        _result = {
            'content': content,
            'status': resp.status_code,
            'headers': dict(resp.headers.items()),
            'url': resp.url,
            'history': resp.history,
            'encoding': resp.encoding,
            'reason': resp.reason,
            'cookies': dict(resp.cookies.items()),
            'elapsed': resp.elapsed.total_seconds(),
        }

        if resp.status_code not in range(200, 307):
            return actions.Result(error=_result)

        return _result

    def test(self, context):
        # TODO(rakhmerov): Implement.
        return None


class MistralHTTPAction(HTTPAction):
    def run(self, context):
        self.headers = self.headers or {}

        exec_ctx = context.execution
        wf_ex_id = exec_ctx.workflow_execution_id
        self.headers.update(
            {
                'Mistral-Workflow-Name': exec_ctx.workflow_name,
                'Mistral-Workflow-Execution-Id': wf_ex_id,
                'Mistral-Task-Id': exec_ctx.task_execution_id,
                'Mistral-Action-Execution-Id': exec_ctx.action_execution_id,
                'Mistral-Callback-URL': exec_ctx.callback_url,
            }
        )

        return super(MistralHTTPAction, self).run(context)

    def is_sync(self):
        return False

    def test(self, context):
        return None


class _PinnedSMTP(smtplib.SMTP):
    """Connects to the checked addresses, keeps the host name for TLS."""

    def __init__(self, host, port, addresses, **kwargs):
        self._addresses = addresses

        super().__init__(host, port, **kwargs)

    def _get_socket(self, host, port, timeout):
        error = OSError("Host %s does not resolve." % host)

        for address in self._addresses:
            try:
                return super()._get_socket(address, port, timeout)
            except OSError as e:
                error = e

        raise error


class SendEmailAction(actions.Action):
    def __init__(
        self,
        from_addr,
        to_addrs,
        smtp_server,
        reply_to=None,
        cc_addrs=None,
        bcc_addrs=None,
        smtp_password=None,
        subject=None,
        body=None,
        html_body=None,
    ):
        super(SendEmailAction, self).__init__()
        # TODO(dzimine): validate parameters

        # Task invocation parameters.
        self.to = to_addrs
        self.cc = cc_addrs or []
        self.bcc = bcc_addrs or []
        self.reply_to = reply_to or []
        self.subject = subject or "<No subject>"
        self.body = body or "<No body>"
        self.html_body = html_body

        # Action provider settings.
        self.smtp_server = smtp_server
        self.sender = from_addr
        self.password = smtp_password

    def run(self, context):
        LOG.info(
            "Sending email message "
            "[from=%s, to=%s, reply_to=%s, cc=%s, bcc=%s, subject=%s, "
            "using smtp=%s, body=%s...]",
            self.sender,
            self.to,
            self.reply_to,
            self.cc,
            self.bcc,
            self.subject,
            self.smtp_server,
            self.body[:128],
        )
        if not self.html_body:
            message = text.MIMEText(self.body, _charset='utf-8')
        else:
            message = multipart.MIMEMultipart('alternative')
            message.attach(text.MIMEText(self.body, 'plain', _charset='utf-8'))
            message.attach(
                text.MIMEText(self.html_body, 'html', _charset='utf-8')
            )
        message['Subject'] = header.Header(self.subject, 'utf-8')
        message['From'] = self.sender
        message['Reply-To'] = header.Header(', '.join(self.reply_to))
        message['To'] = ', '.join(self.to)

        if self.cc:
            message['cc'] = ', '.join(self.cc)

        rcpt = self.cc + self.bcc + self.to

        host, port = self._parse_smtp_server()

        addresses = egress.validate_host(host, port, 'action_std_email')

        smtp_kwargs = {}

        if CONF.action_std_email.timeout:
            smtp_kwargs['timeout'] = CONF.action_std_email.timeout

        try:
            s = _PinnedSMTP(host, port, addresses, **smtp_kwargs)

            if self.password is not None:
                # Sequence to request TLS connection and log in (RFC-2487).
                s.ehlo()
                s.starttls()
                s.ehlo()
                s.login(self.sender, self.password)

            s.sendmail(
                from_addr=self.sender, to_addrs=rcpt, msg=message.as_string()
            )
        except (smtplib.SMTPException, IOError):
            # Connection errors are not returned so the action cannot be
            # used as a port scanner.
            LOG.exception(
                "Failed to send an email message for action execution: %s",
                context.execution.action_execution_id,
            )
            raise exc.ActionException("Failed to send an email message.")

    def _parse_smtp_server(self):
        # Mirrors smtplib: a single colon separates the port.
        server = str(self.smtp_server)

        if server.count(':') != 1:
            return server, smtplib.SMTP_PORT

        host, port = server.split(':')

        try:
            return host, int(port)
        except ValueError:
            raise exc.ActionException("Invalid smtp_server port: '%s'." % port)

    def test(self, context):
        # Just logging the operation since this action is not supposed
        # to return a result.
        LOG.info(
            "Sending email message "
            "[from=%s, to=%s, reply_to=%s, cc=%s, bcc=%s, subject=%s, "
            " using smtp=%s, body=%s...]",
            self.sender,
            self.to,
            self.reply_to,
            self.cc,
            self.bcc,
            self.subject,
            self.smtp_server,
            self.body[:128],
        )


class SSHAction(actions.Action):
    """Runs Secure Shell (SSH) command on provided single or multiple hosts.

    It is allowed to provide either a single host or a list of hosts in
    action parameter 'host'. In case of a single host the action result
    will be a single value, otherwise a list of results provided in the
    same order as provided hosts.
    """

    @property
    def _execute_cmd_method(self):
        return ssh_utils.execute_command

    def __init__(
        self,
        cmd,
        host,
        username,
        password="",
        private_key_filename=None,
        private_key=None,
        return_result_on_error=False,
    ):
        super(SSHAction, self).__init__()

        self.cmd = cmd
        self.host = host
        self.username = username
        self.password = password
        self.private_key_filename = private_key_filename
        self.private_key = private_key
        self.return_result_on_error = return_result_on_error

        self.params = {
            'cmd': self.cmd,
            'host': self.host,
            'username': self.username,
            'password': self.password,
            'private_key_filename': self.private_key_filename,
            'private_key': self.private_key,
        }

    def run(self, context):
        def raise_exc(parent_exc=None, result=None):
            message = "Failed to execute ssh cmd '%s' on %s" % (
                self.cmd,
                self.host,
            )
            # We suppress the actual parent error messages in favor of
            # more generic ones as we might be leaking information to the CLI
            if parent_exc:
                # The full error message needs to be logged regardless
                LOG.exception(message + " Exception: %s", str(parent_exc))
            # New behavior: return result even on error if flag is set
            if self.return_result_on_error and result is not None:
                return result
            raise exc.ActionException(message)

        try:
            results = []

            if not isinstance(self.host, list):
                self.host = [self.host]

            for host_name in self.host:
                self.params['host'] = host_name

                if self.return_result_on_error:
                    # Execute command - always get the result data and stderr
                    status_code, stdout, stderr = self._execute_cmd_method(
                        raise_when_error=False, get_stderr=True, **self.params
                    )

                    # Always build consistent result structure
                    result = {
                        'stdout': stdout,
                        'stderr': stderr,
                        'exit_code': status_code,
                    }

                    results.append(result)

                else:
                    status_code, result = self._execute_cmd_method(
                        **self.params
                    )

                    if status_code > 0:
                        return raise_exc()
                    results.append(result)

            # return result(s) as a dict if host was a dict
            if len(results) > 1:
                return results

            return result
        except (
            exc.ActionException,
            exc.DataAccessException,
            exc.UrlNotAllowedException,
        ):
            # A typed ActionException already carries a deliberate, safe
            # message. Let it reach the caller as-is.
            raise
        except Exception as e:
            return raise_exc(parent_exc=e)

    def test(self, context):
        return utils.to_json_str(self.params)


class SSHProxiedAction(SSHAction):
    @property
    def _execute_cmd_method(self):
        return ssh_utils.execute_command_via_gateway

    def __init__(
        self,
        cmd,
        host,
        username,
        private_key_filename,
        gateway_host,
        gateway_username=None,
        password=None,
        proxy_command=None,
        private_key=None,
    ):
        super(SSHProxiedAction, self).__init__(
            cmd, host, username, password, private_key_filename, private_key
        )

        self.gateway_host = gateway_host
        self.gateway_username = gateway_username

        self.params.update(
            {
                'gateway_host': gateway_host,
                'gateway_username': gateway_username,
                'proxy_command': proxy_command,
            }
        )


class JavaScriptAction(actions.Action):
    """Evaluates given JavaScript."""

    def __init__(self, script, context=None):
        """Context here refers to a javasctript context

        Not the usual mistral context. That is passed during the run method
        """
        super(JavaScriptAction, self).__init__()

        self.script = script
        self.js_context = context

    def run(self, context):
        try:
            script = (
                """function f() {
                %s
            }
            f()
            """
                % self.script
            )
            return javascript.evaluate(script, self.js_context)
        except Exception as e:
            raise exc.ActionException("JavaScriptAction failed: %s" % str(e))

    def test(self, context):
        return self.script


class SleepAction(actions.Action):
    """Sleep action.

    This action sleeps for given amount of seconds. It can be mostly useful
    for testing and debugging purposes.
    """

    def __init__(self, seconds=1):
        super(SleepAction, self).__init__()

        try:
            self._seconds = int(seconds)
            self._seconds = 0 if self._seconds < 0 else self._seconds
        except ValueError:
            self._seconds = 0

    def run(self, context):
        LOG.info('Running sleep action [seconds=%s]', self._seconds)

        _check_wait(self._seconds)

        time.sleep(self._seconds)

        return None

    def test(self, context):
        time.sleep(1)

        return None


class TestDictAction(actions.Action):
    """Generates test dict."""

    def __init__(self, size=0, key_prefix='', val=''):
        super(TestDictAction, self).__init__()

        self.size = size
        self.key_prefix = key_prefix
        self.val = val

    def run(self, context):
        LOG.info(
            'Running test_dict action [size=%s, key_prefix=%s, val=%s]',
            self.size,
            self.key_prefix,
            self.val,
        )

        res = {}

        for i in range(self.size):
            res['%s%s' % (self.key_prefix, i)] = self.val

        return res

    def test(self, context):
        return {}
