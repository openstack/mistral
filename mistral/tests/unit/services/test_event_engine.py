# Copyright 2016 Catalyst IT Ltd
# Copyright 2017 Brocade Communications Systems, Inc.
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

import copy
import time
from unittest import mock

from oslo_config import cfg

from mistral import context as auth_context
from mistral.db.v2.sqlalchemy import api as db_api
from mistral.event_engine import default_event_engine as evt_eng
from mistral.rpc import clients as rpc
from mistral.services import maintenance
from mistral.services import workflows
from mistral.tests.unit import base

WORKFLOW_LIST = """
---
version: '2.0'

my_wf:
  type: direct

  tasks:
    task1:
      action: std.echo output='Hi!'
"""

EXCHANGE_TOPIC = ('openstack', 'notification')
EVENT_TYPE = 'compute.instance.create.start'

EVENT_TRIGGER = {
    'name': 'trigger1',
    'workflow_id': '',
    'workflow_input': {},
    'workflow_params': {},
    'exchange': 'openstack',
    'topic': 'notification',
    'event': EVENT_TYPE,
}

cfg.CONF.set_default('auth_enable', False, group='pecan')


class EventEngineTest(base.DbTestCase):
    def setUp(self):
        super(EventEngineTest, self).setUp()

        self.wf = workflows.create_workflows(WORKFLOW_LIST)[0]

        EVENT_TRIGGER['workflow_id'] = self.wf.id

    @mock.patch(
        'mistral.event_engine.default_event_engine.db_api'
        '.get_maintenance_status'
    )
    @mock.patch.object(rpc, 'get_engine_client', mock.Mock())
    def test_start_workflow_skipped_during_maintenance(self, mock_status):
        e_engine = evt_eng.DefaultEventEngine()

        # Event triggers must not start workflows while the cluster is
        # entering or in maintenance mode.
        for status in (maintenance.PAUSING, maintenance.PAUSED):
            mock_status.return_value = status
            e_engine.engine_client.start_workflow.reset_mock()

            e_engine._start_workflow([EVENT_TRIGGER], {})

            e_engine.engine_client.start_workflow.assert_not_called()

    @mock.patch.object(rpc, 'get_engine_client', mock.Mock())
    def test_event_engine_start_with_no_triggers(self):
        e_engine = evt_eng.DefaultEventEngine()
        e_engine.start()
        self.addCleanup(e_engine.stop)

        self.assertEqual(0, len(e_engine.event_triggers_map))
        self.assertEqual(0, len(e_engine.exchange_topic_events_map))
        self.assertEqual(0, len(e_engine.exchange_topic_listener_map))

    @mock.patch('mistral.messaging.start_listener')
    @mock.patch.object(rpc, 'get_engine_client', mock.Mock())
    def test_event_engine_start_with_triggers(self, mock_start):
        trigger = db_api.create_event_trigger(EVENT_TRIGGER)

        e_engine = evt_eng.DefaultEventEngine()
        e_engine.start()
        self.addCleanup(e_engine.stop)

        self.assertEqual(1, len(e_engine.exchange_topic_events_map))
        self.assertEqual(
            EVENT_TYPE,
            list(e_engine.exchange_topic_events_map[EXCHANGE_TOPIC])[0],
        )
        self.assertEqual(1, len(e_engine.event_triggers_map))
        self.assertEqual(1, len(e_engine.event_triggers_map[EVENT_TYPE]))
        self._assert_dict_contains_subset(
            trigger.to_dict(), e_engine.event_triggers_map[EVENT_TYPE][0]
        )
        self.assertEqual(1, len(e_engine.exchange_topic_listener_map))

    @mock.patch('mistral.messaging.start_listener')
    @mock.patch.object(rpc, 'get_engine_client', mock.Mock())
    def test_event_engine_start_skips_not_allowed_target(self, mock_start):
        self.override_config(
            'allowed_targets', ['nova:notifications'], 'event_engine'
        )

        db_api.create_event_trigger(EVENT_TRIGGER)

        allowed = db_api.create_event_trigger(
            dict(
                EVENT_TRIGGER,
                name='allowed',
                exchange='nova',
                topic='notifications',
            )
        )

        e_engine = evt_eng.DefaultEventEngine()
        e_engine.start()
        self.addCleanup(e_engine.stop)

        self.assertEqual(
            [allowed.id],
            [t['id'] for t in e_engine.event_triggers_map[EVENT_TYPE]],
        )
        self.assertEqual(
            [('nova', 'notifications')],
            list(e_engine.exchange_topic_listener_map),
        )
        self.assertEqual(1, mock_start.call_count)

    @mock.patch('mistral.messaging.start_listener')
    @mock.patch.object(rpc, 'get_engine_client', mock.Mock())
    def test_event_engine_ignores_not_allowed_target(self, mock_start):
        allowed = dict(
            EVENT_TRIGGER,
            name='allowed',
            exchange='nova',
            topic='notifications',
        )

        db_api.create_event_trigger(allowed)

        skipped = db_api.create_event_trigger(EVENT_TRIGGER).to_dict()

        self.override_config(
            'allowed_targets', ['nova:notifications'], 'event_engine'
        )

        e_engine = evt_eng.DefaultEventEngine()
        e_engine.start()
        self.addCleanup(e_engine.stop)

        self.assertEqual(1, mock_start.call_count)

        e_engine.update_event_trigger(skipped)
        e_engine.delete_event_trigger(skipped, [])
        e_engine.delete_event_trigger(skipped, [EVENT_TYPE])
        e_engine.create_event_trigger(skipped, [EVENT_TYPE])

        self.assertEqual(1, mock_start.call_count)
        self.assertEqual(1, len(e_engine.event_triggers_map[EVENT_TYPE]))
        self.assertEqual(
            [('nova', 'notifications')],
            list(e_engine.exchange_topic_listener_map),
        )

    @mock.patch('mistral.messaging.start_listener')
    @mock.patch.object(rpc, 'get_engine_client', mock.Mock())
    def test_event_engine_start_with_regex_event(self, mock_start):
        t = copy.deepcopy(EVENT_TRIGGER)
        t['event'] = '('
        db_api.create_event_trigger(t)

        e_engine = evt_eng.DefaultEventEngine()
        e_engine.start()
        self.addCleanup(e_engine.stop)

        self.assertEqual(1, len(e_engine.exchange_topic_listener_map))

        endpoint = mock_start.call_args[0][3][0]

        self.assertTrue(endpoint.filter_rule.match({}, 'pub', '(', {}, {}))
        self.assertFalse(
            endpoint.filter_rule.match({}, 'pub', EVENT_TYPE, {}, {})
        )

    @mock.patch('mistral.messaging.start_listener')
    @mock.patch.object(rpc, 'get_engine_client', mock.Mock())
    def test_event_engine_public_trigger(self, mock_start):
        t = copy.deepcopy(EVENT_TRIGGER)

        # Create public trigger as an admin
        self.ctx = base.get_context(default=False, admin=True)
        auth_context.set_ctx(self.ctx)

        t['scope'] = 'public'
        t['project_id'] = self.ctx.project_id
        trigger = db_api.create_event_trigger(t)

        # Switch to the user.
        self.ctx = base.get_context(default=True)
        auth_context.set_ctx(self.ctx)

        e_engine = evt_eng.DefaultEventEngine()
        e_engine.start()
        self.addCleanup(e_engine.stop)

        event = {
            'event_type': EVENT_TYPE,
            'payload': {},
            'publisher': 'fake_publisher',
            'timestamp': '',
            'context': {
                'project_id': '%s' % self.ctx.project_id,
                'user_id': 'fake_user',
            },
        }

        # Moreover, assert that trigger.project_id != event.project_id
        self.assertNotEqual(trigger.project_id, event['context']['project_id'])

        with mock.patch.object(e_engine, 'engine_client') as client_mock:
            e_engine.event_queue.put(event)

            time.sleep(1)

            self.assertEqual(1, client_mock.start_workflow.call_count)

            args, kwargs = client_mock.start_workflow.call_args

            self.assertEqual(
                (EVENT_TRIGGER['workflow_id'], '', None, {}), args
            )
            self.assertDictEqual(
                {
                    'service': 'fake_publisher',
                    'project_id': '%s' % self.ctx.project_id,
                    'user_id': 'fake_user',
                    'timestamp': '',
                },
                kwargs['event_params'],
            )
            self.assertDictEqual(
                {
                    'type': 'event_trigger',
                    'id': trigger.id,
                    'name': trigger.name,
                },
                kwargs['triggered_by'],
            )

    @mock.patch('mistral.messaging.start_listener')
    @mock.patch.object(rpc, 'get_engine_client', mock.Mock())
    def test_idle_loop_blocks_until_stopped(self, mock_start):
        e_engine = evt_eng.DefaultEventEngine()
        get = mock.Mock(wraps=e_engine.event_queue.get)
        e_engine.event_queue.get = get

        e_engine.start()
        time.sleep(0.5)
        e_engine.stop()

        # At most one get() waiting while idle and one returning the stop
        # sentinel. A polling loop makes thousands.
        self.assertLessEqual(get.call_count, 2)
        self.assertFalse(e_engine._thread.is_alive())

    @mock.patch('mistral.messaging.start_listener')
    @mock.patch.object(rpc, 'get_engine_client', mock.Mock())
    def test_process_event_queue(self, mock_start):
        EVENT_TRIGGER['project_id'] = self.ctx.project_id
        db_api.create_event_trigger(EVENT_TRIGGER)

        e_engine = evt_eng.DefaultEventEngine()
        e_engine.start()
        self.addCleanup(e_engine.stop)

        event = {
            'event_type': EVENT_TYPE,
            'payload': {},
            'publisher': 'fake_publisher',
            'timestamp': '',
            'context': {
                'project_id': '%s' % self.ctx.project_id,
                'user_id': 'fake_user',
            },
        }

        with mock.patch.object(e_engine, 'engine_client') as client_mock:
            e_engine.event_queue.put(event)

            time.sleep(1)

            self.assertEqual(1, client_mock.start_workflow.call_count)

            args, kwargs = client_mock.start_workflow.call_args

            self.assertEqual(
                (EVENT_TRIGGER['workflow_id'], '', None, {}), args
            )
            self.assertDictEqual(
                {
                    'service': 'fake_publisher',
                    'project_id': '%s' % self.ctx.project_id,
                    'user_id': 'fake_user',
                    'timestamp': '',
                },
                kwargs['event_params'],
            )

    @mock.patch('mistral.messaging.start_listener')
    @mock.patch.object(rpc, 'get_engine_client', mock.Mock())
    def test_process_event_queue_conversion_error(self, mock_start):
        EVENT_TRIGGER['project_id'] = self.ctx.project_id
        db_api.create_event_trigger(EVENT_TRIGGER)

        e_engine = evt_eng.DefaultEventEngine()
        e_engine.notification_converter.definitions = [
            evt_eng.EventDefinition(
                {
                    'event_types': EVENT_TYPE,
                    'properties': {
                        'resource_id': '<% $.payload.instance_id %>'
                    },
                }
            )
        ]
        e_engine.start()
        self.addCleanup(e_engine.stop)

        def _event(payload):
            return {
                'event_type': EVENT_TYPE,
                'payload': payload,
                'publisher': 'fake_publisher',
                'timestamp': '',
                'context': {
                    'project_id': '%s' % self.ctx.project_id,
                    'user_id': 'fake_user',
                },
            }

        with mock.patch.object(e_engine, 'engine_client') as client_mock:
            e_engine.event_queue.put(_event({}))
            e_engine.event_queue.put(_event({'instance_id': '12345'}))

            self._await(
                lambda: client_mock.start_workflow.call_count == 1,
                delay=0.1,
                timeout=10,
            )

            self.assertTrue(e_engine._thread.is_alive())

            _, kwargs = client_mock.start_workflow.call_args

            self.assertDictEqual(
                {'resource_id': '12345'}, kwargs['event_params']
            )

    @mock.patch.object(evt_eng.security, 'create_context')
    @mock.patch.object(rpc, 'get_engine_client', mock.Mock())
    def test_start_workflow_trigger_context_error(self, mock_create_ctx):
        mock_create_ctx.side_effect = [Exception('boom'), mock.Mock()]

        e_engine = evt_eng.DefaultEventEngine()

        triggers = []

        for i in range(2):
            t = copy.deepcopy(EVENT_TRIGGER)
            t.update(
                {
                    'id': 'trigger-%s' % i,
                    'workflow_id': 'wf-%s' % i,
                    'workflow_namespace': '',
                    'trust_id': None,
                    'project_id': self.ctx.project_id,
                }
            )
            triggers.append(t)

        e_engine._start_workflow(triggers, {})

        e_engine.engine_client.start_workflow.assert_called_once()
        self.assertEqual(
            'wf-1', e_engine.engine_client.start_workflow.call_args[0][0]
        )

    @mock.patch.object(evt_eng.security, 'create_context', mock.Mock())
    @mock.patch.object(rpc, 'get_engine_client', mock.Mock())
    def test_start_workflow_strips_internal_params(self):
        e_engine = evt_eng.DefaultEventEngine()

        t = copy.deepcopy(EVENT_TRIGGER)
        t.update(
            {
                'id': 'trigger-id',
                'workflow_namespace': '',
                'trust_id': None,
                'project_id': self.ctx.project_id,
                'workflow_params': {
                    'env': {'k': 'v'},
                    'task_execution_id': 'foreign-task-id',
                },
            }
        )

        e_engine._start_workflow([t], {})

        _, kwargs = e_engine.engine_client.start_workflow.call_args

        self.assertEqual({'k': 'v'}, kwargs['env'])
        self.assertNotIn('task_execution_id', kwargs)


class NotificationsConverterTest(base.BaseTest):
    def test_convert(self):
        definition_cfg = [
            {
                'event_types': EVENT_TYPE,
                'properties': {'resource_id': '<% $.payload.instance_id %>'},
            }
        ]

        converter = evt_eng.NotificationsConverter()
        converter.definitions = [
            evt_eng.EventDefinition(event_def)
            for event_def in reversed(definition_cfg)
        ]

        notification = {
            'event_type': EVENT_TYPE,
            'payload': {'instance_id': '12345'},
            'publisher': 'fake_publisher',
            'timestamp': '',
            'context': {'project_id': 'fake_project', 'user_id': 'fake_user'},
        }

        event = converter.convert(EVENT_TYPE, notification)

        self.assertDictEqual({'resource_id': '12345'}, event)

    def test_convert_event_type_not_defined(self):
        definition_cfg = [
            {
                'event_types': EVENT_TYPE,
                'properties': {'resource_id': '<% $.payload.instance_id %>'},
            }
        ]

        converter = evt_eng.NotificationsConverter()
        converter.definitions = [
            evt_eng.EventDefinition(event_def)
            for event_def in reversed(definition_cfg)
        ]

        notification = {
            'event_type': 'fake_event',
            'payload': {'instance_id': '12345'},
            'publisher': 'fake_publisher',
            'timestamp': '',
            'context': {'project_id': 'fake_project', 'user_id': 'fake_user'},
        }

        event = converter.convert('fake_event', notification)

        self.assertDictEqual(
            {
                'service': 'fake_publisher',
                'project_id': 'fake_project',
                'user_id': 'fake_user',
                'timestamp': '',
            },
            event,
        )
