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

import io
from unittest import mock

import requests

from mistral.notifiers.publishers import webhook
from mistral.tests.unit import base


class Body(io.BytesIO):
    read_bytes = None

    def close(self):
        self.read_bytes = self.tell()
        super().close()


def _response(status, body):
    resp = requests.Response()
    resp.status_code = status
    resp.raw = Body(body)

    return resp


class WebhookResponseTest(base.BaseTest):
    def _publish(self):
        webhook.WebhookPublisher().publish(
            {}, 'ex-id', {'a': 1}, 'event', 'ts', url='http://example.com/'
        )

    @mock.patch('requests.Session.post')
    def test_success_does_not_read_body(self, post):
        resp = _response(200, b'x' * 100)
        post.return_value = resp

        self._publish()

        self.assertTrue(post.call_args.kwargs['stream'])
        self.assertEqual(0, resp.raw.read_bytes)
        self.assertTrue(resp.raw.closed)

    @mock.patch('requests.Session.post')
    def test_error_does_not_read_body(self, post):
        resp = _response(500, b'boom')
        post.return_value = resp

        self.assertRaisesRegex(
            Exception, '^Webhook returned HTTP 500$', self._publish
        )

        self.assertEqual(0, resp.raw.read_bytes)
        self.assertTrue(resp.raw.closed)
