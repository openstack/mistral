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

import json
import os
import tempfile
from unittest import mock

import requests

from mistral.actions import std_actions as std
from mistral import exceptions as exc
from mistral.tests.unit import base

URL = 'http://some_url'


class HttpActionHardeningTest(base.BaseTest):
    @mock.patch.object(requests.Session, 'request')
    def test_default_timeout_applied_when_unset(self, req):
        self.override_config('default_timeout', 42, group='action_std_http')
        req.return_value = base.FakeHTTPResponse(
            json.dumps({'a': 1}),
            200,
            headers={'Content-Type': 'application/json'},
        )

        std.HTTPAction(url=URL).run(mock.Mock())

        self.assertEqual(42, req.call_args.kwargs['timeout'])

    @mock.patch.object(requests.Session, 'request')
    def test_action_timeout_overrides_default(self, req):
        self.override_config('default_timeout', 42, group='action_std_http')
        req.return_value = base.FakeHTTPResponse(json.dumps({}), 200)

        std.HTTPAction(url=URL, timeout=5).run(mock.Mock())

        self.assertEqual(5, req.call_args.kwargs['timeout'])

    @mock.patch.object(requests.Session, 'request')
    def test_oversized_response_is_rejected(self, req):
        self.override_config(
            'max_response_size_bytes', 100, group='action_std_http'
        )
        req.return_value = base.FakeHTTPResponse(
            'x', 200, headers={'Content-Length': '10000000'}
        )

        self.assertRaises(
            exc.ActionException, std.HTTPAction(url=URL).run, mock.Mock()
        )

    @mock.patch.object(requests.Session, 'request')
    def test_default_response_cap_rejects_huge_response(self, req):
        # With the default 5 MiB cap (no override), a response declaring a
        # very large Content-Length is rejected.
        req.return_value = base.FakeHTTPResponse(
            'x', 200, headers={'Content-Length': str(50 * 1024 * 1024)}
        )

        self.assertRaises(
            exc.ActionException, std.HTTPAction(url=URL).run, mock.Mock()
        )

    @mock.patch.object(requests.Session, 'request')
    def test_response_within_limit_is_allowed(self, req):
        self.override_config(
            'max_response_size_bytes', 100, group='action_std_http'
        )
        req.return_value = base.FakeHTTPResponse(
            json.dumps({'a': 1}),
            200,
            headers={
                'Content-Length': '20',
                'Content-Type': 'application/json',
            },
        )

        result = std.HTTPAction(url=URL).run(mock.Mock())

        self.assertEqual(200, result['status'])

    @mock.patch.object(requests.Session, 'request')
    def test_response_is_streamed(self, req):
        req.return_value = base.FakeHTTPResponse(json.dumps({}), 200)

        std.HTTPAction(url=URL).run(mock.Mock())

        self.assertTrue(req.call_args.kwargs['stream'])

    @mock.patch.object(requests.Session, 'request')
    def test_oversized_body_without_content_length_is_rejected(self, req):
        self.override_config(
            'max_response_size_bytes', 100, group='action_std_http'
        )
        resp = base.FakeHTTPResponse('x' * 101, 200)
        resp.close = mock.Mock()
        req.return_value = resp

        self.assertRaises(
            exc.ActionException, std.HTTPAction(url=URL).run, mock.Mock()
        )
        resp.close.assert_called_once_with()

    @mock.patch.object(requests.Session, 'request')
    def test_body_larger_than_content_length_is_rejected(self, req):
        self.override_config(
            'max_response_size_bytes', 100, group='action_std_http'
        )
        req.return_value = base.FakeHTTPResponse(
            'x' * 101, 200, headers={'Content-Length': '10'}
        )

        self.assertRaises(
            exc.ActionException, std.HTTPAction(url=URL).run, mock.Mock()
        )

    @mock.patch.object(requests.Session, 'request')
    def test_read_error_is_wrapped(self, req):
        resp = base.FakeHTTPResponse('x', 200)
        resp.iter_content = mock.Mock(
            side_effect=requests.exceptions.ChunkedEncodingError('boom')
        )
        req.return_value = resp

        self.assertRaises(
            exc.ActionException, std.HTTPAction(url=URL).run, mock.Mock()
        )


class HttpActionVerifyPathTest(base.BaseTest):
    def setUp(self):
        super().setUp()
        self.ca_dir = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(os.rmdir, self.ca_dir)

    def _run(self, req, verify, url='https://some_url'):
        req.return_value = base.FakeHTTPResponse(json.dumps({}), 200)
        std.HTTPAction(url=url, verify=verify).run(mock.Mock())
        return req.call_args.kwargs['verify']

    @mock.patch.object(requests.Session, 'request')
    def test_booleans_unchanged(self, req):
        self.assertIs(True, self._run(req, True))
        self.assertIs(False, self._run(req, False))
        self.assertIsNone(self._run(req, None))

    @mock.patch.object(requests.Session, 'request')
    def test_path_rejected_by_default(self, req):
        self.assertRaises(
            exc.DataAccessException,
            self._run,
            req,
            '/etc/ssl/certs/ca-certificates.crt',
        )
        req.assert_not_called()

    @mock.patch.object(requests.Session, 'request')
    def test_relative_path_inside_dir_allowed(self, req):
        self.override_config('ca_bundle_dir', self.ca_dir, 'action_std_http')

        self.assertEqual(
            os.path.join(self.ca_dir, 'ca.pem'), self._run(req, 'ca.pem')
        )

    @mock.patch.object(requests.Session, 'request')
    def test_absolute_path_inside_dir_allowed(self, req):
        self.override_config('ca_bundle_dir', self.ca_dir, 'action_std_http')
        ca = os.path.join(self.ca_dir, 'ca.pem')

        self.assertEqual(ca, self._run(req, ca))

    @mock.patch.object(requests.Session, 'request')
    def test_path_outside_dir_rejected(self, req):
        self.override_config('ca_bundle_dir', self.ca_dir, 'action_std_http')

        for verify in ('/etc/passwd', '../etc/passwd', '/nonexistent/x'):
            self.assertRaises(exc.DataAccessException, self._run, req, verify)
        req.assert_not_called()

    @mock.patch.object(requests.Session, 'request')
    def test_sibling_prefix_dir_rejected(self, req):
        self.override_config('ca_bundle_dir', self.ca_dir, 'action_std_http')

        self.assertRaises(
            exc.DataAccessException, self._run, req, self.ca_dir + 'x/ca.pem'
        )
        req.assert_not_called()

    @mock.patch.object(requests.Session, 'request')
    def test_symlink_escaping_dir_rejected(self, req):
        self.override_config('ca_bundle_dir', self.ca_dir, 'action_std_http')
        link = os.path.join(self.ca_dir, 'link.pem')
        os.symlink('/etc/passwd', link)
        self.addCleanup(os.unlink, link)

        self.assertRaises(exc.DataAccessException, self._run, req, 'link.pem')

    @mock.patch.object(requests.Session, 'request')
    def test_error_does_not_reveal_existence(self, req):
        self.override_config('ca_bundle_dir', self.ca_dir, 'action_std_http')

        errors = {
            str(
                self.assertRaises(
                    exc.DataAccessException, self._run, req, verify
                )
            )
            for verify in ('/etc/passwd', '/nonexistent/x')
        }
        self.assertEqual(1, len(errors))

    @mock.patch.object(requests.Session, 'request')
    def test_path_ignored_for_plain_http(self, req):
        self.assertIsNone(self._run(req, '/etc/passwd', url='http://x'))

    @mock.patch.object(requests.Session, 'request')
    def test_mistral_http_action_rejects_path(self, req):
        req.return_value = base.FakeHTTPResponse(json.dumps({}), 200)
        action = std.MistralHTTPAction(
            url='https://some_url', verify='/etc/passwd'
        )

        self.assertRaises(exc.DataAccessException, action.run, mock.Mock())
