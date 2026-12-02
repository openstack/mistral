# Copyright 2026 - OVHcloud.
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

import socket
from unittest import mock

import requests
from requests import adapters

from mistral import exceptions as exc
from mistral.tests.unit import base
from mistral.utils import egress


def _addrinfo(*ips):
    return [
        (socket.AF_INET6 if ':' in ip else socket.AF_INET,
         socket.SOCK_STREAM, 6, '', (ip, 80))
        for ip in ips
    ]


class EgressAllowedAddressesTest(base.BaseTest):
    @mock.patch.object(socket, 'getaddrinfo')
    def test_metadata_service_is_blocked(self, gai):
        gai.return_value = _addrinfo('169.254.169.254')

        self.assertRaises(
            exc.UrlNotAllowedException,
            egress.allowed_addresses,
            'http://169.254.169.254/latest/meta-data/'
        )

    @mock.patch.object(socket, 'getaddrinfo')
    def test_loopback_is_blocked(self, gai):
        gai.return_value = _addrinfo('127.0.0.1')

        self.assertRaises(
            exc.UrlNotAllowedException,
            egress.allowed_addresses,
            'http://localhost:8080/'
        )

    @mock.patch.object(socket, 'getaddrinfo')
    def test_ipv4_mapped_loopback_is_blocked(self, gai):
        gai.return_value = _addrinfo('::ffff:127.0.0.1')

        self.assertRaises(
            exc.UrlNotAllowedException,
            egress.allowed_addresses,
            'http://[::ffff:127.0.0.1]/'
        )

    @mock.patch.object(socket, 'getaddrinfo')
    def test_nat64_metadata_address_is_blocked(self, gai):
        gai.return_value = _addrinfo('64:ff9b::a9fe:a9fe')

        self.assertRaises(
            exc.UrlNotAllowedException,
            egress.allowed_addresses,
            'http://[64:ff9b::a9fe:a9fe]/'
        )

    @mock.patch.object(socket, 'getaddrinfo')
    def test_nat64_public_address_is_allowed(self, gai):
        gai.return_value = _addrinfo('64:ff9b::5db8:d822')

        self.assertEqual(['64:ff9b::5db8:d822'],
                         egress.allowed_addresses('http://example.com/'))

    @mock.patch.object(socket, 'getaddrinfo')
    def test_unspecified_addresses_are_blocked_by_default(self, gai):
        # Linux connects 0.0.0.0 and :: to the local host.
        for ip, url in (('0.0.0.0', 'http://0.0.0.0:8989/'),
                        ('::', 'http://[::]:8989/')):
            gai.return_value = _addrinfo(ip)

            self.assertRaises(
                exc.UrlNotAllowedException,
                egress.allowed_addresses,
                url
            )

    @mock.patch.object(socket, 'getaddrinfo')
    def test_operator_can_re_enable_by_emptying_denied_cidrs(self, gai):
        # An operator that wants std.http to reach loopback / the metadata
        # service can clear the deny-list.
        self.override_config('denied_cidrs', [], group='action_std_http')
        gai.return_value = _addrinfo('169.254.169.254')

        self.assertEqual(
            ['169.254.169.254'],
            egress.allowed_addresses('http://169.254.169.254/latest/')
        )

    @mock.patch.object(socket, 'getaddrinfo')
    def test_any_blocked_address_rejects_the_host(self, gai):
        gai.return_value = _addrinfo('93.184.216.34', '127.0.0.1')

        self.assertRaises(
            exc.UrlNotAllowedException,
            egress.allowed_addresses,
            'http://evil.example.com/'
        )

    @mock.patch.object(socket, 'getaddrinfo')
    def test_dns_pointing_to_metadata_is_blocked(self, gai):
        # A public-looking hostname that resolves to the metadata IP.
        gai.return_value = _addrinfo('169.254.169.254')

        self.assertRaises(
            exc.UrlNotAllowedException,
            egress.allowed_addresses,
            'http://evil.example.com/'
        )

    def test_non_http_scheme_is_blocked(self):
        self.assertRaises(
            exc.UrlNotAllowedException,
            egress.allowed_addresses,
            'file:///etc/passwd'
        )

    @mock.patch.object(socket, 'getaddrinfo')
    def test_public_host_returns_its_addresses(self, gai):
        gai.return_value = _addrinfo('93.184.216.34', '2606:2800::1',
                                     '93.184.216.34')

        self.assertEqual(
            ['93.184.216.34', '2606:2800::1'],
            egress.allowed_addresses('http://example.com/')
        )

    @mock.patch.object(socket, 'getaddrinfo')
    def test_rfc1918_allowed_by_default(self, gai):
        # Internal OpenStack endpoints must keep working out of the box.
        gai.return_value = _addrinfo('10.0.0.5')

        self.assertEqual(
            ['10.0.0.5'],
            egress.allowed_addresses('http://internal-keystone:5000/')
        )

    @mock.patch.object(socket, 'getaddrinfo')
    def test_denied_cidrs_config_blocks_rfc1918(self, gai):
        self.override_config('denied_cidrs', ['10.0.0.0/8'],
                             group='action_std_http')
        gai.return_value = _addrinfo('10.0.0.5')

        self.assertRaises(
            exc.UrlNotAllowedException,
            egress.allowed_addresses,
            'http://internal-keystone:5000/'
        )

    @mock.patch.object(socket, 'getaddrinfo')
    def test_allowed_hosts_allowlist(self, gai):
        self.override_config('allowed_hosts', ['ok.example.com'],
                             group='action_std_http')
        gai.return_value = _addrinfo('93.184.216.34')

        egress.allowed_addresses('http://ok.example.com/')
        self.assertRaises(
            exc.UrlNotAllowedException,
            egress.allowed_addresses,
            'http://other.example.com/'
        )

    def test_unresolvable_host_fails_open(self):
        # If the host cannot be resolved the request would fail to connect
        # anyway, so validation must not raise (and must not break the
        # existing tests that use non-resolvable hostnames).
        with mock.patch.object(socket, 'getaddrinfo',
                               side_effect=socket.gaierror):
            self.assertEqual([], egress.allowed_addresses('http://some_url/'))


def _response(request, status, location=None):
    resp = requests.Response()
    resp.status_code = status
    resp.url = request.url
    resp.request = request
    resp._content = b''
    resp._content_consumed = True

    if location:
        resp.headers['Location'] = location

    return resp


class EgressAdapterTest(base.BaseTest):
    def setUp(self):
        super().setUp()

        self.adapter = egress.EgressAdapter()
        self.sent = []

        def fake_send(request, **kwargs):
            self.sent.append((
                request.url,
                request.headers.get('Host'),
                getattr(request, 'pinned_address', None)
            ))

            return _response(request, 200)

        patcher = mock.patch.object(adapters.HTTPAdapter, 'send',
                                    side_effect=fake_send)
        self.super_send = patcher.start()
        self.addCleanup(patcher.stop)

    def _request(self, url, headers=None):
        return requests.Request('GET', url, headers=headers).prepare()

    @mock.patch.object(socket, 'getaddrinfo')
    def test_blocked_host_is_never_contacted(self, gai):
        gai.return_value = _addrinfo('169.254.169.254')

        self.assertRaises(
            exc.UrlNotAllowedException,
            self.adapter.send,
            self._request('http://169.254.169.254/latest/meta-data/')
        )

        self.super_send.assert_not_called()

    @mock.patch.object(socket, 'getaddrinfo')
    def test_connection_is_pinned_with_host_header(self, gai):
        gai.return_value = _addrinfo('93.184.216.34')
        request = self._request('http://example.com:8080/path')

        self.adapter.send(request)

        self.assertEqual(
            [('http://example.com:8080/path', 'example.com:8080',
              '93.184.216.34')],
            self.sent
        )
        # Nothing must leak into the copy requests makes for a redirect.
        self.assertNotIn('Host', request.headers)
        self.assertFalse(hasattr(request, 'pinned_address'))

    @mock.patch.object(socket, 'getaddrinfo')
    def test_user_host_header_is_kept(self, gai):
        gai.return_value = _addrinfo('93.184.216.34')
        request = self._request('http://example.com/',
                                headers={'Host': 'vhost.example.com'})

        self.adapter.send(request)

        self.assertEqual('vhost.example.com', self.sent[0][1])
        self.assertEqual('vhost.example.com', request.headers['Host'])

    @mock.patch.object(socket, 'getaddrinfo')
    def test_proxied_request_is_validated_but_not_pinned(self, gai):
        gai.return_value = _addrinfo('93.184.216.34')

        self.adapter.send(
            self._request('http://example.com/'),
            proxies={'http': 'http://proxy:3128'}
        )

        self.assertEqual([('http://example.com/', None, None)], self.sent)

        gai.return_value = _addrinfo('127.0.0.1')

        self.assertRaises(
            exc.UrlNotAllowedException,
            self.adapter.send,
            self._request('http://localhost/'),
            proxies={'http': 'http://proxy:3128'}
        )

    @mock.patch.object(socket, 'getaddrinfo')
    def test_unresolvable_host_is_never_contacted(self, gai):
        gai.side_effect = socket.gaierror

        self.assertRaises(
            requests.ConnectionError,
            self.adapter.send,
            self._request('http://some_url/')
        )

        self.super_send.assert_not_called()

    @mock.patch.object(socket, 'getaddrinfo')
    def test_unresolvable_host_error_hides_credentials(self, gai):
        gai.side_effect = socket.gaierror

        e = self.assertRaises(
            requests.ConnectionError,
            self.adapter.send,
            self._request('http://bob:urlpw@some_url/x?token=qtok')
        )

        self.assertEqual('Host some_url does not resolve.', str(e))

    @mock.patch.object(socket, 'getaddrinfo')
    def test_unresolvable_host_goes_through_proxy(self, gai):
        gai.side_effect = socket.gaierror

        self.adapter.send(
            self._request('http://some_url/'),
            proxies={'http': 'http://proxy:3128'}
        )

        self.assertEqual([('http://some_url/', None, None)], self.sent)

    @mock.patch.object(socket, 'getaddrinfo')
    def test_next_address_is_tried_on_connection_error(self, gai):
        gai.return_value = _addrinfo('2606:2800::1', '93.184.216.34')
        request = self._request('http://example.com/')
        error = requests.ConnectionError('unreachable')
        self.super_send.side_effect = [error, _response(request, 200)]

        resp = self.adapter.send(request)

        self.assertEqual(200, resp.status_code)
        self.assertEqual(2, self.super_send.call_count)

        self.super_send.side_effect = error

        self.assertRaises(requests.ConnectionError,
                          self.adapter.send, request)

    def test_pool_key_targets_pinned_address(self):
        request = self._request('https://example.com/')
        request.pinned_address = '93.184.216.34'

        host_params, pool_kwargs = (
            self.adapter.build_connection_pool_key_attributes(request, True)
        )

        self.assertEqual(
            {'scheme': 'https', 'host': '93.184.216.34', 'port': None},
            host_params
        )
        self.assertEqual('example.com', pool_kwargs['server_hostname'])
        self.assertEqual('example.com', pool_kwargs['assert_hostname'])

    def test_pool_key_plain_http_has_no_tls_hostname(self):
        request = self._request('http://example.com/')
        request.pinned_address = '93.184.216.34'

        host_params, pool_kwargs = (
            self.adapter.build_connection_pool_key_attributes(request, True)
        )

        self.assertEqual('93.184.216.34', host_params['host'])
        self.assertNotIn('server_hostname', pool_kwargs)
        self.assertNotIn('assert_hostname', pool_kwargs)

    def test_pool_key_untouched_without_pinning(self):
        request = self._request('https://example.com/')

        host_params, pool_kwargs = (
            self.adapter.build_connection_pool_key_attributes(request, True)
        )

        self.assertEqual('example.com', host_params['host'])
        self.assertNotIn('server_hostname', pool_kwargs)


class EgressSessionRedirectTest(base.BaseTest):
    """Redirects go through the adapter, hop by hop."""

    def _run(self, gai, location):
        hops = []

        def fake_send(request, **kwargs):
            hops.append(request.url)

            if len(hops) == 1:
                return _response(request, 302, location)

            return _response(request, 200)

        with mock.patch.object(adapters.HTTPAdapter, 'send',
                               side_effect=fake_send):
            with egress.session() as session:
                resp = session.get('http://public.example.com/',
                                   allow_redirects=True)

        return hops, resp

    def test_session_requires_pool_key_hook(self):
        with mock.patch.object(adapters, 'HTTPAdapter', object):
            self.assertRaises(RuntimeError, egress.session)

    @mock.patch.object(socket, 'getaddrinfo')
    def test_redirect_to_blocked_host_is_rejected(self, gai):
        gai.side_effect = [
            _addrinfo('93.184.216.34'),
            _addrinfo('169.254.169.254')
        ]

        e = self.assertRaises(
            exc.UrlNotAllowedException,
            self._run, gai, 'http://169.254.169.254/latest/meta-data/'
        )

        self.assertIn('169.254.169.254', str(e))

    @mock.patch.object(socket, 'getaddrinfo')
    def test_allowed_redirect_is_followed(self, gai):
        gai.return_value = _addrinfo('93.184.216.34')

        hops, resp = self._run(gai, 'http://other.example.com/final')

        self.assertEqual(
            ['http://public.example.com/', 'http://other.example.com/final'],
            hops
        )
        self.assertEqual(200, resp.status_code)
        self.assertEqual(1, len(resp.history))
        self.assertEqual('http://other.example.com/final', resp.url)


class PinProxiesTest(base.BaseTest):
    def setUp(self):
        super().setUp()

        self.session = egress.session()

    @mock.patch.object(socket, 'getaddrinfo')
    def test_http_proxy_is_pinned(self, gai):
        gai.return_value = _addrinfo('203.0.113.7')

        self.assertEqual(
            {'http': 'http://user:pw@203.0.113.7:3128'},
            egress.pin_proxies(
                self.session, {'http': 'http://user:pw@proxy:3128'}
            )
        )

    @mock.patch.object(socket, 'getaddrinfo')
    def test_ipv6_proxy_is_bracketed(self, gai):
        gai.return_value = _addrinfo('2001:db8::7')

        self.assertEqual(
            {'http': 'http://[2001:db8::7]:3128'},
            egress.pin_proxies(self.session, {'http': 'proxy:3128'})
        )

    @mock.patch.object(socket, 'getaddrinfo')
    def test_https_proxy_keeps_its_name(self, gai):
        gai.return_value = _addrinfo('203.0.113.7')

        self.assertEqual(
            {'https': 'https://proxy:3128'},
            egress.pin_proxies(self.session, {'https': 'https://proxy:3128'})
        )

    @mock.patch.object(socket, 'getaddrinfo')
    def test_proxy_on_denied_address_is_refused(self, gai):
        gai.return_value = _addrinfo('127.0.0.1')

        self.assertRaises(
            exc.UrlNotAllowedException,
            egress.pin_proxies,
            self.session,
            {'http': 'http://proxy:3128'}
        )

    def test_non_http_proxy_is_refused(self):
        self.assertRaises(
            exc.UrlNotAllowedException,
            egress.pin_proxies,
            self.session,
            {'http': 'socks5://proxy:1080'}
        )

    @mock.patch.object(socket, 'getaddrinfo')
    def test_unresolvable_proxy_is_refused(self, gai):
        gai.side_effect = socket.gaierror

        self.assertRaises(
            requests.ConnectionError,
            egress.pin_proxies,
            self.session,
            {'http': 'http://proxy:3128'}
        )

    @mock.patch.object(socket, 'getaddrinfo')
    def test_proxy_not_in_allowed_hosts_is_refused(self, gai):
        self.override_config('allowed_hosts', ['example.com'],
                             group='action_std_http')
        gai.return_value = _addrinfo('203.0.113.7')

        self.assertRaises(
            exc.UrlNotAllowedException,
            egress.pin_proxies,
            self.session,
            {'http': 'http://proxy:3128'}
        )

    @mock.patch.object(socket, 'getaddrinfo')
    def test_next_proxy_address_is_tried_on_proxy_error(self, gai):
        gai.return_value = _addrinfo('2001:db8::7', '203.0.113.7')
        proxies = egress.pin_proxies(
            self.session, {'http': 'http://proxy:3128'}
        )
        used = []

        def fake_send(request, **kwargs):
            used.append(kwargs['proxies']['http'])

            if len(used) == 1:
                raise requests.exceptions.ProxyError('unreachable')

            return _response(request, 200)

        with mock.patch.object(adapters.HTTPAdapter, 'send',
                               side_effect=fake_send):
            resp = self.session.get('http://example.com/', proxies=proxies)

        self.assertEqual(200, resp.status_code)
        self.assertEqual(
            ['http://[2001:db8::7]:3128', 'http://203.0.113.7:3128'], used
        )

    def test_no_proxy_and_disabled_entries_are_kept(self):
        proxies = {'no_proxy': 'example.com', 'https': None}

        self.assertEqual(proxies, egress.pin_proxies(self.session, proxies))
        self.assertIsNone(egress.pin_proxies(self.session, None))
