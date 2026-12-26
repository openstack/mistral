# Copyright 2018 Nokia Networks. All rights reserved.
#
#    Licensed under the Apache License, Version 2.0 (the "License"); you may
#    not use this file except in compliance with the License. You may obtain
#    a copy of the License at
#
#       http://www.apache.org/licenses/LICENSE-2.0
#
#    Unless required by applicable law or agreed to in writing, software
#    distributed under the License is distributed on an "AS IS" BASIS, WITHOUT
#    WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied. See the
#    License for the specific language governing permissions and limitations
#    under the License.

from unittest import mock

from oslotest import base
import webob

from mistral.api.controllers.v2 import resources


class TestResourceList(base.BaseTestCase):
    def _get_next(self, url, limit=1):
        with mock.patch('pecan.request', webob.Request.blank(url)):
            return resources.Tasks.convert_with_links(
                [resources.Task.sample()], limit
            ).next

    def test_next_link_correctness(self):
        url = (
            'https://localhost:8080/v2/tasks?limit=1&state=eq:RUNNING'
            '&sort_keys=created_at,id&name=a%26b'
        )
        marker = '&marker=' + resources.Task.sample().id

        self.assertEqual(url + marker, self._get_next(url))

        # The marker of the request is replaced.
        self.assertEqual(url + marker, self._get_next(url + '&marker=old'))

    def test_next_link_nested_resource(self):
        url = 'https://localhost:8080/v2/executions/1/tasks?limit=1'

        self.assertEqual(
            url + '&marker=' + resources.Task.sample().id, self._get_next(url)
        )

    def test_no_next_link(self):
        url = 'https://localhost:8080/v2/tasks'

        self.assertFalse(self._get_next(url, limit=2))
        self.assertFalse(self._get_next(url, limit=None))
