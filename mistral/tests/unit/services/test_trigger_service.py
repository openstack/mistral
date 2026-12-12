# Copyright 2014 - Mirantis, Inc.
#
# Licensed under the Apache License, Version 2.0 (the "License");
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

import datetime
import time
from unittest import mock

from oslo_config import cfg
from oslo_utils import timeutils

from mistral import context as auth_context
from mistral.db.v2 import api as db_api
from mistral import exceptions as exc
from mistral.rpc import clients as rpc
from mistral.services import periodic
from mistral.services import security
from mistral.services import triggers as t_s
from mistral.services import workflows
from mistral.tests.unit import base
from mistral_lib import utils

# Use the set_default method to set value otherwise in certain test cases
# the change in value is not permanent.
cfg.CONF.set_default('auth_enable', False, group='pecan')


WORKFLOW_LIST = """
---
version: '2.0'

my_wf:
  type: direct

  tasks:
    task1:
      action: std.echo output='Hi!'
"""


class TriggerServiceV2Test(base.DbTestCase):
    def setUp(self):
        super(TriggerServiceV2Test, self).setUp()

        self.wf = workflows.create_workflows(WORKFLOW_LIST)[0]

    def test_trigger_create(self):
        trigger = t_s.create_cron_trigger(
            'trigger-%s' % utils.generate_unicode_uuid(),
            self.wf.name,
            {},
            {},
            '*/5 * * * *',
            None,
            None,
            datetime.datetime(2010, 8, 25),
        )

        self.assertEqual(
            datetime.datetime(2010, 8, 25, 0, 5), trigger.next_execution_time
        )

        next_time = t_s.get_next_execution_time(
            trigger['pattern'], trigger.next_execution_time
        )

        self.assertEqual(datetime.datetime(2010, 8, 25, 0, 10), next_time)

    def test_trigger_create_with_wf_id(self):
        trigger = t_s.create_cron_trigger(
            'trigger-%s' % utils.generate_unicode_uuid(),
            None,
            {},
            {},
            '*/5 * * * *',
            None,
            None,
            datetime.datetime(2010, 8, 25),
            workflow_id=self.wf.id,
        )

        self.assertEqual(self.wf.name, trigger.workflow_name)

    def test_trigger_create_the_same_first_time_or_count(self):
        t_s.create_cron_trigger(
            'trigger-%s' % utils.generate_unicode_uuid(),
            self.wf.name,
            {},
            {},
            '*/5 * * * *',
            "4242-12-25 13:37",
            2,
            datetime.datetime(2010, 8, 25),
        )

        t_s.create_cron_trigger(
            'trigger-%s' % utils.generate_unicode_uuid(),
            self.wf.name,
            {},
            {},
            '*/5 * * * *',
            "4242-12-25 13:37",
            4,
            datetime.datetime(2010, 8, 25),
        )

        t_s.create_cron_trigger(
            'trigger-%s' % utils.generate_unicode_uuid(),
            self.wf.name,
            {},
            {},
            '*/5 * * * *',
            "5353-12-25 13:37",
            2,
            datetime.datetime(2010, 8, 25),
        )

        # Creations above should be ok.

        # But creation with the same count and first time
        # simultaneously leads to error.
        self.assertRaises(
            exc.DBDuplicateEntryError,
            t_s.create_cron_trigger,
            'trigger-%s' % utils.generate_unicode_uuid(),
            self.wf.name,
            {},
            {},
            '*/5 * * * *',
            "4242-12-25 13:37",
            2,
            None,
        )

    def test_trigger_create_wrong_workflow_input(self):
        wf_with_input = """---
        version: '2.0'

        some_wf:
          input:
            - some_var
          tasks:
            some_task:
              action: std.echo output=<% $.some_var %>
        """
        workflows.create_workflows(wf_with_input)
        exception = self.assertRaises(
            exc.InputException,
            t_s.create_cron_trigger,
            'trigger-%s' % utils.generate_unicode_uuid(),
            'some_wf',
            {},
            {},
            '*/5 * * * *',
            None,
            None,
            datetime.datetime(2010, 8, 25),
        )

        self.assertIn('Invalid input', str(exception))
        self.assertIn('some_wf', str(exception))

    def test_trigger_create_with_internal_workflow_params(self):
        exception = self.assertRaises(
            exc.InputException,
            t_s.create_cron_trigger,
            'trigger-%s' % utils.generate_unicode_uuid(),
            self.wf.name,
            {},
            {'task_execution_id': utils.generate_unicode_uuid()},
            '*/5 * * * *',
            None,
            None,
            datetime.datetime(2010, 8, 25),
        )

        self.assertIn('task_execution_id', str(exception))

    def test_event_trigger_with_internal_workflow_params(self):
        self.assertRaises(
            exc.InputException,
            t_s.create_event_trigger,
            'trigger',
            'openstack',
            'notification',
            'compute.instance.create.start',
            self.wf.id,
            workflow_params={'root_execution_id': 'foo'},
        )

        self.assertRaises(
            exc.InputException,
            t_s.update_event_trigger,
            utils.generate_unicode_uuid(),
            {'workflow_params': {'index': 1}},
        )

    def test_oneshot_trigger_create(self):
        trigger = t_s.create_cron_trigger(
            'trigger-%s' % utils.generate_unicode_uuid(),
            self.wf.name,
            {},
            {},
            None,
            "4242-12-25 13:37",
            None,
            datetime.datetime(2010, 8, 25),
        )

        self.assertEqual(
            datetime.datetime(4242, 12, 25, 13, 37),
            trigger.next_execution_time,
        )

    @mock.patch.object(
        security,
        'create_trust',
        type('trust', (object,), {'id': 'my_trust_id'}),
    )
    def test_create_trust_in_trigger(self):
        cfg.CONF.set_default('auth_enable', True, group='pecan')
        self.addCleanup(
            cfg.CONF.set_default, 'auth_enable', False, group='pecan'
        )

        trigger = t_s.create_cron_trigger(
            'trigger-%s' % utils.generate_unicode_uuid(),
            self.wf.name,
            {},
            {},
            '*/2 * * * *',
            None,
            None,
            datetime.datetime(2010, 8, 25),
        )

        self.assertEqual('my_trust_id', trigger.trust_id)

    @mock.patch.object(
        security,
        'create_trust',
        type('trust', (object,), {'id': 'my_trust_id'}),
    )
    @mock.patch.object(security, 'create_context')
    @mock.patch.object(rpc.EngineClient, 'start_workflow', mock.Mock())
    @mock.patch(
        'mistral.services.periodic.advance_cron_trigger',
        mock.MagicMock(side_effect=periodic.advance_cron_trigger),
    )
    @mock.patch.object(security, 'delete_trust')
    def test_create_delete_trust_in_trigger(self, delete_trust, create_ctx):
        create_ctx.return_value = self.ctx
        cfg.CONF.set_default('auth_enable', True, group='pecan')
        trigger_thread = periodic.setup()
        self.addCleanup(trigger_thread.stop)
        self.addCleanup(
            cfg.CONF.set_default, 'auth_enable', False, group='pecan'
        )

        t_s.create_cron_trigger(
            'trigger-%s' % utils.generate_unicode_uuid(),
            self.wf.name,
            {},
            {},
            '* * * * * *',
            None,
            1,
            datetime.datetime(2010, 8, 25),
        )

        time.sleep(1)
        self.assertEqual(0, delete_trust.call_count)

    def test_get_trigger_in_correct_orders(self):
        t1_name = 'trigger-%s' % utils.generate_unicode_uuid()

        t_s.create_cron_trigger(
            t1_name,
            self.wf.name,
            {},
            pattern='*/5 * * * *',
            start_time=datetime.datetime(2010, 8, 25),
        )

        t2_name = 'trigger-%s' % utils.generate_unicode_uuid()

        t_s.create_cron_trigger(
            t2_name,
            self.wf.name,
            {},
            pattern='*/1 * * * *',
            start_time=datetime.datetime(2010, 8, 22),
        )

        t3_name = 'trigger-%s' % utils.generate_unicode_uuid()

        t_s.create_cron_trigger(
            t3_name,
            self.wf.name,
            {},
            pattern='*/2 * * * *',
            start_time=datetime.datetime(2010, 9, 21),
        )

        t4_name = 'trigger-%s' % utils.generate_unicode_uuid()

        t_s.create_cron_trigger(
            t4_name,
            self.wf.name,
            {},
            pattern='*/3 * * * *',
            start_time=timeutils.utcnow() + datetime.timedelta(0, 50),
        )

        trigger_names = [t.name for t in t_s.get_next_cron_triggers()]

        self.assertEqual([t2_name, t1_name, t3_name], trigger_names)

    @mock.patch.object(rpc, 'get_event_engine_client')
    def test_event_trigger_create_valid_event(self, mock_client):
        for i, event in enumerate(
            [
                'compute.instance.create.end',
                'identity.project.created',
                'compute_task.build_instances',
                'dns.zone-create:v2',
            ]
        ):
            trig = t_s.create_event_trigger(
                'trigger-%s' % i,
                'openstack',
                'notification',
                event,
                self.wf.id,
            )

            self.assertEqual(event, trig.event)

    @mock.patch.object(rpc, 'get_event_engine_client')
    def test_event_trigger_create_invalid_event(self, mock_client):
        for event in [
            '(',
            'a|b',
            'compute.*',
            '(a+)+$',
            '^x',
            'a b',
            '',
            None,
        ]:
            self.assertRaises(
                exc.EventTriggerException,
                t_s.create_event_trigger,
                'trigger',
                'openstack',
                'notification',
                event,
                self.wf.id,
            )

        mock_client.assert_not_called()

    @mock.patch.object(rpc, 'get_event_engine_client')
    def test_event_trigger_create_invalid_exchange_topic(self, mock_client):
        for exchange, topic in [
            ('open stack', 'notification'),
            ('openstack', 'notif#cation'),
            ('', 'notification'),
            ('openstack', None),
            ('amq.*', 'notification'),
            ('nova:x', 'notification'),
            ('nova', 'x:notification'),
        ]:
            self.assertRaises(
                exc.EventTriggerException,
                t_s.create_event_trigger,
                'trigger',
                exchange,
                topic,
                'compute.instance.create.end',
                self.wf.id,
            )

        mock_client.assert_not_called()

    @mock.patch.object(rpc, 'get_event_engine_client')
    def test_event_trigger_create_allowed_targets(self, mock_client):
        self.override_config(
            'allowed_targets',
            ['nova:notifications', 'openstack:notification'],
            'event_engine',
        )

        trig = t_s.create_event_trigger(
            'trigger',
            'nova',
            'notifications',
            'compute.instance.create.end',
            self.wf.id,
        )

        self.assertEqual('nova', trig.exchange)
        self.assertEqual('notifications', trig.topic)

        for exchange, topic in [
            ('nova', 'notification'),
            ('glance', 'notifications'),
            ('openstack', 'notifications'),
        ]:
            self.assertRaises(
                exc.EventTriggerException,
                t_s.create_event_trigger,
                'trigger-denied',
                exchange,
                topic,
                'compute.instance.create.end',
                self.wf.id,
            )

        self.assertEqual(
            1, mock_client.return_value.create_event_trigger.call_count
        )

    @mock.patch.object(rpc, 'get_event_engine_client')
    def test_event_trigger_update_invalid_event(self, mock_client):
        trig = t_s.create_event_trigger(
            'trigger',
            'openstack',
            'notification',
            'compute.instance.create.end',
            self.wf.id,
        )

        self.assertRaises(
            exc.EventTriggerException,
            t_s.update_event_trigger,
            trig.id,
            {'event': '('},
        )


WORKFLOW_WITH_INPUT = """
---
version: '2.0'

my_wf_with_input:
  type: direct

  input:
    - param

  tasks:
    task1:
      action: std.echo output=<% $.param %>
"""


@mock.patch.object(rpc, 'get_event_engine_client', mock.Mock())
class EventTriggerServiceTest(base.DbTestCase):
    def setUp(self):
        super(EventTriggerServiceTest, self).setUp()

        self.wf = workflows.create_workflows(WORKFLOW_LIST)[0]

        self.trigger = t_s.create_event_trigger(
            'trigger',
            'openstack',
            'notification',
            'compute.instance.create.start',
            self.wf.id,
        )

    def test_event_trigger_update(self):
        wf = workflows.create_workflows(WORKFLOW_WITH_INPUT)[0]

        updated = t_s.update_event_trigger(
            self.trigger.id,
            {'workflow_id': wf.id, 'workflow_input': {'param': 'value'}},
        )

        self.assertEqual(wf.id, updated.workflow_id)
        self.assertEqual({'param': 'value'}, updated.workflow_input)

    def test_event_trigger_update_wrong_workflow_input(self):
        self.assertRaises(
            exc.InputException,
            t_s.update_event_trigger,
            self.trigger.id,
            {'workflow_input': {'wrong_param': 'value'}},
        )

        wf = workflows.create_workflows(WORKFLOW_WITH_INPUT)[0]

        self.assertRaises(
            exc.InputException,
            t_s.update_event_trigger,
            self.trigger.id,
            {'workflow_id': wf.id},
        )

        fetched = db_api.get_event_trigger(self.trigger.id)

        self.assertEqual(self.wf.id, fetched.workflow_id)
        self.assertEqual({}, fetched.workflow_input)

    def test_event_trigger_update_other_project_workflow(self):
        cfg.CONF.set_default('auth_enable', True, group='pecan')
        self.addCleanup(
            cfg.CONF.set_default, 'auth_enable', False, group='pecan'
        )

        auth_context.set_ctx(base.get_context(default=False))

        wf = workflows.create_workflows(WORKFLOW_WITH_INPUT)[0]

        auth_context.set_ctx(self.ctx)

        self.assertRaises(
            exc.DBEntityNotFoundError,
            t_s.update_event_trigger,
            self.trigger.id,
            {'workflow_id': wf.id, 'workflow_input': {'param': 'value'}},
        )

        fetched = db_api.get_event_trigger(self.trigger.id)

        self.assertEqual(self.wf.id, fetched.workflow_id)
