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

from unittest import mock

from mistral_lib import actions as ml_actions

from mistral.rpc import clients
from mistral.tests.unit import base

SECRET = 'SYNTHETIC-123'


class EngineClientLoggingTest(base.BaseTest):
    @mock.patch('mistral.rpc.clients.auth_ctx')
    @mock.patch('mistral.rpc.clients.LOG')
    def test_on_action_complete_logs_only_id(self, mock_log, mock_ctx):
        client = clients.EngineClient.__new__(clients.EngineClient)
        client._client = mock.Mock()
        result = ml_actions.Result(data={'content': {'api_key': SECRET}})

        client.on_action_complete('action-ex-123', result)

        logged = ' '.join(
            str(a) for call in mock_log.info.call_args_list for a in call.args
        )
        self.assertIn('action-ex-123', logged)
        self.assertNotIn(SECRET, logged)
        self.assertNotIn('result=', logged)
        self.assertIs(
            result, client._client.sync_call.call_args.kwargs['result']
        )
