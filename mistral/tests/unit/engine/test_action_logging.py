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

from mistral.db.v2 import api as db_api
from mistral.engine import actions
from mistral.services import workflows as wf_service
from mistral.tests.unit import base
from mistral.tests.unit.engine import base as engine_base
from mistral.workflow import states

SECRET = 'SYNTHETIC-123'

FAILING_WF = f"""---
version: '2.0'

wf:
  tasks:
    task1:
      action: std.fail
      input:
        error_data:
          api_key: {SECRET}
"""


class ActionLoggingTest(base.BaseTest):
    @mock.patch('mistral.engine.actions.wf_trace')
    def test_complete_does_not_trace_result(self, mock_trace):
        action_ex = mock.Mock(state=states.RUNNING)
        action = actions.RegularAction(mock.Mock(), action_ex=action_ex)
        result = ml_actions.Result(data={'content': {'api_key': SECRET}})

        action.complete(result)

        self.assertEqual(states.SUCCESS, action_ex.state)
        traced = ' '.join(
            str(a) for c in mock_trace.info.call_args_list for a in c.args
        )
        self.assertIn(states.SUCCESS, traced)
        self.assertNotIn(SECRET, traced)


class ErrorTraceTest(engine_base.EngineTestCase):
    @mock.patch('mistral.utils.wf_trace.WF_TRACE')
    def test_failed_action_error_not_traced(self, mock_trace):
        wf_service.create_workflows(FAILING_WF)

        wf_ex = self.engine.start_workflow('wf')

        self.await_workflow_error(wf_ex.id)

        with db_api.transaction():
            wf_ex = db_api.get_workflow_execution(wf_ex.id)
            self.assertIn(SECRET, wf_ex.task_executions[0].state_info)

        traced = ' '.join(
            str(a) for c in mock_trace.info.call_args_list for a in c.args
        )
        self.assertIn(states.ERROR, traced)
        self.assertNotIn(SECRET, traced)
