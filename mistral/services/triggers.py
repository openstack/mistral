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

import croniter
import datetime
import re

from oslo_config import cfg
from oslo_log import log as logging
from oslo_utils import timeutils

from mistral.db.v2 import api as db_api
from mistral.engine import utils as eng_utils
from mistral import exceptions as exc
from mistral.lang import parser
from mistral.rpc import clients as rpc
from mistral.services import security
from mistral.services import workflows as wf_service


LOG = logging.getLogger(__name__)

CONF = cfg.CONF

_EVENT_RE = re.compile(r'[A-Za-z0-9_.:-]+')
_TARGET_RE = re.compile(r'[A-Za-z0-9_.-]+')


def get_next_execution_time(pattern, start_time):
    return croniter.croniter(pattern, start_time).get_next(datetime.datetime)


# Triggers v2.


def get_next_cron_triggers():
    return db_api.get_next_cron_triggers(
        timeutils.utcnow() + datetime.timedelta(0, 2)
    )


def validate_cron_trigger_input(pattern, first_time, count):
    if not (first_time or pattern):
        raise exc.InvalidModelException(
            'Pattern or first_execution_time must be specified.'
        )

    if first_time:
        valid_min_time = timeutils.utcnow() + datetime.timedelta(0, 60)

        if valid_min_time > first_time:
            raise exc.InvalidModelException(
                'first_execution_time must be at least 1 minute in the future.'
            )
        if not pattern and count and count > 1:
            raise exc.InvalidModelException(
                'Pattern must be provided if count is superior to 1.'
            )

    if pattern:
        try:
            croniter.croniter(pattern)
        except (ValueError, KeyError):
            raise exc.InvalidModelException(
                'The specified pattern is not valid: {}'.format(pattern)
            )


def create_cron_trigger(
    name,
    workflow_name,
    workflow_input,
    workflow_params=None,
    pattern=None,
    first_time=None,
    count=None,
    start_time=None,
    workflow_id=None,
    scope='private',
):
    if not start_time:
        start_time = timeutils.utcnow()

    if isinstance(first_time, str):
        try:
            first_time = datetime.datetime.strptime(
                first_time, '%Y-%m-%d %H:%M'
            )
        except ValueError as e:
            raise exc.InvalidModelException(str(e))

    validate_cron_trigger_input(pattern, first_time, count)
    wf_service.validate_workflow_params(workflow_params)

    if first_time:
        next_time = first_time

        if not (pattern or count):
            count = 1
    else:
        next_time = get_next_execution_time(pattern, start_time)

    with db_api.transaction():
        wf_def = db_api.get_workflow_definition(
            workflow_id if workflow_id else workflow_name
        )

        wf_spec = parser.get_workflow_spec_by_definition_id(
            wf_def.id, wf_def.updated_at
        )

        # TODO(rakhmerov): Use Workflow object here instead of utils.
        eng_utils.validate_input(
            wf_spec.get_input(),
            workflow_input,
            wf_spec.get_name(),
            wf_spec.__class__.__name__,
        )

        trigger_parameters = {
            'name': name,
            'pattern': pattern,
            'first_execution_time': first_time,
            'next_execution_time': next_time,
            'remaining_executions': count,
            'workflow_name': wf_def.name,
            'workflow_id': wf_def.id,
            'workflow_input': workflow_input or {},
            'workflow_params': workflow_params or {},
            'scope': scope,
        }

        security.add_trust_id(trigger_parameters)

        try:
            trig = db_api.create_cron_trigger(trigger_parameters)
        except Exception:
            # Delete trust before raising exception.
            security.delete_trust(trigger_parameters.get('trust_id'))
            raise

    return trig


def delete_cron_trigger(identifier, trust_id=None, delete_trust=True):
    if not trust_id:
        trigger = db_api.get_cron_trigger(identifier)
        trust_id = trigger.trust_id

    modified_count = db_api.delete_cron_trigger(identifier)

    if modified_count and delete_trust:
        # Delete trust only together with deleting trigger.
        security.delete_trust(trust_id)

    return modified_count


def _validate_name(kind, value, regex, chars):
    if not isinstance(value, str) or not regex.fullmatch(value):
        raise exc.EventTriggerException(
            "Invalid %s '%s': only letters, digits and '%s' are "
            "allowed." % (kind, value, chars)
        )


def is_target_allowed(exchange, topic):
    allowed = CONF.event_engine.allowed_targets

    return not allowed or '%s:%s' % (exchange, topic) in allowed


def _validate_event(event):
    _validate_name('event', event, _EVENT_RE, '_.:-')


def _validate_target(exchange, topic):
    _validate_name('exchange', exchange, _TARGET_RE, '_.-')
    _validate_name('topic', topic, _TARGET_RE, '_.-')

    if not is_target_allowed(exchange, topic):
        raise exc.EventTriggerException(
            "Exchange '%s' and topic '%s' are not allowed." % (exchange, topic)
        )


def create_event_trigger(
    name,
    exchange,
    topic,
    event,
    workflow_id,
    scope='private',
    workflow_input=None,
    workflow_params=None,
):
    _validate_target(exchange, topic)
    _validate_event(event)
    wf_service.validate_workflow_params(workflow_params)

    with db_api.transaction():
        wf_def = db_api.get_workflow_definition_by_id(workflow_id)

        wf_spec = parser.get_workflow_spec_by_definition_id(
            wf_def.id, wf_def.updated_at
        )

        # TODO(rakhmerov): Use Workflow object here instead of utils.
        eng_utils.validate_input(
            wf_spec.get_input(),
            workflow_input,
            wf_spec.get_name(),
            wf_spec.__class__.__name__,
        )

        values = {
            'name': name,
            'workflow_id': workflow_id,
            'workflow_input': workflow_input or {},
            'workflow_params': workflow_params or {},
            'exchange': exchange,
            'topic': topic,
            'event': event,
            'scope': scope,
        }

        security.add_trust_id(values)

        trig = db_api.create_event_trigger(values)

        trigs = db_api.get_event_triggers(
            insecure=True, exchange=exchange, topic=topic
        )
        events = [t.event for t in trigs]

        # NOTE(kong): Send RPC message within the db transaction, rollback if
        # any error occurs.
        trig_dict = trig.to_dict()
        trig_dict['workflow_namespace'] = wf_def.namespace

        rpc.get_event_engine_client().create_event_trigger(trig_dict, events)

    return trig


def delete_event_trigger(event_trigger):
    db_api.delete_event_trigger(event_trigger['id'])

    trigs = db_api.get_event_triggers(
        insecure=True,
        exchange=event_trigger['exchange'],
        topic=event_trigger['topic'],
    )
    events = set([t.event for t in trigs])

    # NOTE(kong): Send RPC message within the db transaction, rollback if
    # any error occurs.
    rpc.get_event_engine_client().delete_event_trigger(
        event_trigger, list(events)
    )

    security.delete_trust(event_trigger['trust_id'])


def update_event_trigger(id, values):
    wf_service.validate_workflow_params(values.get('workflow_params'))

    if values.get('event') is not None:
        _validate_event(values['event'])

    trig = db_api.get_event_trigger(id)

    wf_def = db_api.get_workflow_definition_by_id(
        values.get('workflow_id', trig.workflow_id)
    )

    wf_spec = parser.get_workflow_spec_by_definition_id(
        wf_def.id, wf_def.updated_at
    )

    eng_utils.validate_input(
        wf_spec.get_input(),
        values.get('workflow_input', trig.workflow_input),
        wf_spec.get_name(),
        wf_spec.__class__.__name__,
    )

    trig = db_api.update_event_trigger(id, values)

    trig_dict = trig.to_dict()
    trig_dict['workflow_namespace'] = wf_def.namespace

    # NOTE(kong): Send RPC message within the db transaction, rollback if
    # any error occurs.
    rpc.get_event_engine_client().update_event_trigger(trig_dict)

    return trig


def on_workflow_complete(wf_ex):
    if wf_ex.task_execution_id:
        return

    triggered = (wf_ex.runtime_context or {}).get('triggered_by')

    if not triggered:
        return

    if 'type' in triggered and 'id' in triggered:
        if triggered['type'] == 'cron_trigger':
            if not db_api.load_cron_trigger(triggered['id']):
                security.delete_trust()
        elif triggered['type'] == 'event_trigger':
            if not db_api.load_event_trigger(triggered['id'], True):
                security.delete_trust()
