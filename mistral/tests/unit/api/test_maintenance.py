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

from mistral.tests.unit.api import base
from mistral.tests.unit import base as unit_base


class TestMaintenanceController(base.APITest):
    """Checks that the maintenance endpoint is admin-only.

    Pausing maintenance is a cluster-wide operation that pauses running
    executions across all projects, and reading the status exposes
    cluster-wide operational state, so both GET and PUT /maintenance
    must be restricted to administrators (policies 'maintenance:get'
    and 'maintenance:update').
    """

    @mock.patch('mistral.db.v2.api.get_maintenance_status')
    @mock.patch('mistral.context.MistralContext.from_environ')
    def test_get_status_admin_allowed(self, mock_context, mock_get):
        mock_context.return_value = unit_base.get_context(admin=True)
        mock_get.return_value = 'RUNNING'

        resp = self.app.get('/maintenance')

        self.assertEqual(200, resp.status_int)
        self.assertEqual('RUNNING', resp.json['status'])

    @mock.patch('mistral.db.v2.api.get_maintenance_status')
    def test_get_status_non_admin_forbidden(self, mock_get):
        # The default request context is a non-admin user.
        resp = self.app.get('/maintenance', expect_errors=True)

        self.assertEqual(403, resp.status_int)
        self.assertEqual('Client', resp.json['faultcode'])
        # The maintenance state must not have been read.
        self.assertFalse(mock_get.called)

    @mock.patch('mistral.services.maintenance.change_maintenance_mode')
    @mock.patch('mistral.context.MistralContext.from_environ')
    def test_put_status_admin_allowed(self, mock_context, mock_change):
        mock_context.return_value = unit_base.get_context(admin=True)
        mock_change.return_value = 'PAUSED'

        resp = self.app.put_json('/maintenance', {'status': 'PAUSED'})

        self.assertEqual(200, resp.status_int)
        self.assertEqual('PAUSED', resp.json['status'])
        mock_change.assert_called_once_with('PAUSED')

    @mock.patch('mistral.services.maintenance.change_maintenance_mode')
    def test_put_status_non_admin_forbidden(self, mock_change):
        # The default request context is a non-admin user.
        resp = self.app.put_json(
            '/maintenance', {'status': 'PAUSED'}, expect_errors=True
        )

        self.assertEqual(403, resp.status_int)
        # The maintenance state must not have been touched.
        self.assertFalse(mock_change.called)

    @mock.patch('mistral.context.MistralContext.from_environ')
    def test_put_invalid_status(self, mock_context):
        mock_context.return_value = unit_base.get_context(admin=True)

        # PAUSING is only an intermediate status and can not be set, and
        # unknown statuses are refused: both are client errors.
        for body in (
            {'status': 'PAUSING'},
            {'status': 'UNKNOWN'},
            {},
            {'status': None},
        ):
            resp = self.app.put_json('/maintenance', body, expect_errors=True)

            self.assertEqual(400, resp.status_int)
            self.assertNotIn('Unset', resp.json['faultstring'])

    @mock.patch('mistral.db.v2.api.get_maintenance_status')
    def test_request_refused_in_maintenance(self, mock_get):
        mock_get.return_value = 'PAUSED'

        resp = self.app.post_json(
            '/v2/executions',
            {'workflow_name': 'wf'},
            headers={'Accept': 'application/json'},
            expect_errors=True,
        )

        self.assertEqual(423, resp.status_int)
        self.assertEqual('application/json', resp.content_type)
        self.assertEqual('Client', resp.json['faultcode'])
        self.assertIn('PAUSED', resp.json['faultstring'])

    def test_pecan_errors_are_faults(self):
        json_accept = {'Accept': 'application/json'}

        for method, url, status, headers, msg in (
            ('POST', '/maintenance', 405, {}, 'Method Not Allowed'),
            (
                'GET',
                '/v2/executions',
                406,
                {'Accept': 'text/html'},
                'Not Acceptable',
            ),
            ('GET', '/v2/unknown', 404, json_accept, 'could not be found'),
        ):
            resp = self.app.request(
                url, method=method, headers=headers, expect_errors=True
            )

            self.assertEqual(status, resp.status_int)
            self.assertEqual('application/json', resp.content_type)
            self.assertEqual('Client', resp.json['faultcode'])
            self.assertIn(msg, resp.json['faultstring'])
