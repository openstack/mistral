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

import ipaddress
import socket
from urllib import parse

from oslo_config import cfg
from oslo_log import log as logging
import requests
from requests import adapters
from requests import utils as requests_utils

from mistral import exceptions as exc

LOG = logging.getLogger(__name__)

CONF = cfg.CONF

# RFC 6052 well-known prefix: a NAT64 gateway connects to the IPv4 address
# held in the last 32 bits.
NAT64_PREFIX = ipaddress.ip_network('64:ff9b::/96')


def validate_host(host, port, group):
    """Validate a host against the [<group>] allowed_hosts / denied_cidrs.

    :returns: the addresses the host resolved to, which the caller must
        connect to so DNS cannot rebind between this check and the
        connection. Empty if the host does not resolve.
    :raises exc.UrlNotAllowedException: if the host is not permitted.
    """
    allowed_hosts = CONF[group].allowed_hosts

    if allowed_hosts and host not in allowed_hosts:
        raise exc.UrlNotAllowedException(
            "Host '%s' is not in [%s] allowed_hosts." % (host, group)
        )

    return _checked_addresses(host, port, group)


def _denied_networks(group='action_std_http'):
    # The whole deny-list is operator-controlled via
    # [<group>] denied_cidrs (which defaults to loopback and
    # link-local, so the cloud metadata service at 169.254.169.254 is
    # blocked out of the box). An operator can widen it (e.g. add RFC1918)
    # or narrow it - even to empty - to re-enable those targets.
    networks = []

    for cidr in CONF[group].denied_cidrs:
        try:
            networks.append(ipaddress.ip_network(cidr, strict=False))
        except ValueError:
            LOG.warning(
                "Ignoring invalid [%s] denied_cidrs entry: %s", group, cidr
            )

    return networks


def allowed_addresses(url):
    """Validate an outbound URL against the egress policy.

    Mitigates SSRF: rejects non-http(s) schemes and hosts that resolve to
    a blocked network (loopback / link-local by default - which covers the
    cloud metadata service - plus any operator-configured CIDR), and
    honors an optional [action_std_http] allowed_hosts allow-list.

    :returns: the addresses the host resolved to, which the caller must
        connect to (see :class:`EgressAdapter`) so DNS cannot rebind
        between this check and the connection. Empty if the host does not
        resolve.
    :raises exc.UrlNotAllowedException: if the URL is not permitted.
    """
    parsed = parse.urlsplit(url)

    if parsed.scheme not in ('http', 'https'):
        raise exc.UrlNotAllowedException(
            "URL scheme '%s' is not allowed (only http and https are)."
            % parsed.scheme
        )

    host = parsed.hostname

    if not host:
        raise exc.UrlNotAllowedException("URL does not contain a host.")

    allowed_hosts = CONF.action_std_http.allowed_hosts

    if allowed_hosts and host not in allowed_hosts:
        raise exc.UrlNotAllowedException(
            "Host '%s' is not in [action_std_http] allowed_hosts." % host
        )

    return _checked_addresses(host, parsed.port)


def _checked_addresses(host, port, group='action_std_http'):
    """Resolve host, raise if any address is in denied_cidrs."""
    try:
        addr_infos = socket.getaddrinfo(host, port)
    except socket.gaierror:
        return []

    denied = _denied_networks(group)
    addresses = []

    for info in addr_infos:
        # NOTE(amorin) split to read addresses like 'fe80::1%eth0'
        address = ipaddress.ip_address(info[4][0].split('%', 1)[0])
        candidates = [address]

        # An IPv4-mapped IPv6 address (::ffff:127.0.0.1) reaches the
        # embedded IPv4 host, so it must be matched against IPv4 CIDRs too.
        if address.version == 6 and address.ipv4_mapped:
            candidates.append(address.ipv4_mapped)

        if address in NAT64_PREFIX:
            candidates.append(ipaddress.IPv4Address(int(address) & 0xFFFFFFFF))

        for candidate in candidates:
            for network in denied:
                if candidate in network:
                    raise exc.UrlNotAllowedException(
                        "Host '%s' resolves to a blocked address (%s)."
                        % (host, address)
                    )

        if str(address) not in addresses:
            addresses.append(str(address))

    return addresses


def pin_proxies(session, proxies):
    """Validate the proxies a workflow passes, pin them to an address.

    A proxy is contacted by the executor itself, so it gets the
    allowed_hosts and denied_cidrs checks of a target. The operator's
    proxies, from the environment, are trusted and never go through here.

    :param session: the :func:`session` the proxies are used with. Its
        adapter falls back to the other addresses of an http proxy when the
        first one cannot be reached.
    :returns: the proxies, http ones with their host replaced by the address
        that was checked, so DNS cannot rebind. An https proxy keeps its
        name for TLS, and stays exposed to rebinding.
    :raises exc.UrlNotAllowedException: if a proxy is not permitted.
    """
    if not proxies:
        return proxies

    adapter = session.get_adapter('http://')
    pinned = {}

    for key, proxy in proxies.items():
        # no_proxy holds host names, and None disables a proxy.
        if key == 'no_proxy' or not proxy:
            pinned[key] = proxy
            continue

        if '://' not in proxy:
            # As requests reads it.
            proxy = 'http://' + proxy

        parsed = parse.urlsplit(proxy)

        if parsed.scheme not in ('http', 'https'):
            raise exc.UrlNotAllowedException(
                "Proxy scheme '%s' is not allowed (only http and https "
                "are)." % parsed.scheme
            )

        if not parsed.hostname:
            raise exc.UrlNotAllowedException("Proxy does not contain a host.")

        allowed_hosts = CONF.action_std_http.allowed_hosts

        if allowed_hosts and parsed.hostname not in allowed_hosts:
            raise exc.UrlNotAllowedException(
                "Proxy host '%s' is not in [action_std_http] allowed_hosts."
                % parsed.hostname
            )

        addresses = _checked_addresses(parsed.hostname, parsed.port)

        if not addresses:
            raise requests.ConnectionError(
                "Proxy host %s does not resolve." % parsed.hostname
            )

        if parsed.scheme == 'http':
            candidates = [_pin_url(parsed, a) for a in addresses]
            adapter.proxy_fallbacks[candidates[0]] = candidates
            proxy = candidates[0]

        pinned[key] = proxy

    return pinned


def _pin_url(parsed, address):
    if ':' in address:
        address = '[%s]' % address

    userinfo, _sep, _hostport = parsed.netloc.rpartition('@')
    netloc = '%s@%s' % (userinfo, address) if _sep else address

    if parsed.port:
        netloc += ':%d' % parsed.port

    return parsed._replace(netloc=netloc).geturl()


class EgressAdapter(adapters.HTTPAdapter):
    """Transport adapter enforcing the egress policy on every request.

    Each request sent through it - redirect hops included - is validated
    with :func:`allowed_addresses` and the TCP connection is pinned to one
    of the addresses that check resolved, while the Host header, TLS SNI
    and certificate verification keep the original hostname. Requests
    going through a proxy are validated but not pinned, as the proxy does
    the name resolution.
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        # First pinned URL of a workflow proxy -> all its pinned URLs.
        self.proxy_fallbacks = {}

    def send(self, request, **kwargs):
        addresses = allowed_addresses(request.url)
        proxies = kwargs.get('proxies')
        proxy = requests_utils.select_proxy(request.url, proxies)

        if proxy:
            # ProxyError is only raised before the proxy is connected, so
            # the request was not sent yet.
            for candidate in self.proxy_fallbacks.get(proxy, [proxy]):
                kwargs['proxies'] = {
                    k: candidate if v == proxy else v
                    for k, v in proxies.items()
                }

                try:
                    return super().send(request, **kwargs)
                except requests.exceptions.ProxyError as e:
                    error = e

            raise error

        # An unpinned connection would resolve the name again, and that
        # answer could be a blocked address.
        if not addresses:
            raise requests.ConnectionError(
                "Host %s does not resolve."
                % parse.urlsplit(request.url).hostname,
                request=request,
            )

        # http.client would otherwise build the Host header from the
        # pinned address. Our header must not leak into the copy made for
        # a redirect, hence the removal afterwards.
        added_host = 'Host' not in request.headers

        if added_host:
            request.headers['Host'] = parse.urlsplit(
                request.url
            ).netloc.rpartition('@')[2]

        try:
            # Like a regular connect, try the next address of a multi-homed
            # or dual-stack host when one is unreachable.
            for address in addresses:
                request.pinned_address = address

                try:
                    return super().send(request, **kwargs)
                except requests.ConnectionError as e:
                    error = e

            raise error
        finally:
            del request.pinned_address

            if added_host:
                del request.headers['Host']

    def build_connection_pool_key_attributes(self, request, verify, cert=None):
        host_params, pool_kwargs = (
            super().build_connection_pool_key_attributes(request, verify, cert)
        )

        address = getattr(request, 'pinned_address', None)

        if address:
            if host_params['scheme'] == 'https':
                pool_kwargs['server_hostname'] = host_params['host']
                pool_kwargs['assert_hostname'] = host_params['host']

            host_params['host'] = address

        return host_params, pool_kwargs


def session():
    """Return a requests Session that enforces the egress policy."""
    # Older requests never calls build_connection_pool_key_attributes, so
    # connections would silently not be pinned.
    if not hasattr(
        adapters.HTTPAdapter, 'build_connection_pool_key_attributes'
    ):
        raise RuntimeError(
            "requests >= 2.32.3 is required to enforce the egress policy."
        )

    adapter = EgressAdapter()
    s = requests.Session()
    s.mount('http://', adapter)
    s.mount('https://', adapter)

    return s
