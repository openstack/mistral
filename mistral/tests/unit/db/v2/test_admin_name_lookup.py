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

from mistral import context as auth_context
from mistral.db.v2.sqlalchemy import api as db_api
from mistral.tests.unit import base as test_base
from mistral_lib import utils


def _ctx(project_id, is_admin=False):
    return auth_context.MistralContext(
        user_id='user-%s' % project_id,
        project_id=project_id,
        is_admin=is_admin,
    )


TENANT_CTX = _ctx('a-tenant')
OWNER_CTX = _ctx('z-owner')
OTHER_CTX = _ctx('b-tenant')
ADMIN_CTX = _ctx('adm', is_admin=True)


class AdminNameLookupTest(test_base.DbTestCase):
    def setUp(self):
        super(AdminNameLookupTest, self).setUp()

        self.override_config('auth_enable', True, group='pecan')
        self.addCleanup(self._delete_all)

    def _delete_all(self):
        for ctx in (TENANT_CTX, OTHER_CTX, OWNER_CTX, ADMIN_CTX):
            auth_context.set_ctx(ctx)

            db_api.delete_cron_triggers()
            db_api.delete_workbooks()
            db_api.delete_workflow_definitions()
            db_api.delete_action_definitions()

    def _create(self, create, ctx, scope, **values):
        auth_context.set_ctx(ctx)

        values.update(scope=scope, namespace=values.get('namespace', ''))

        return create(values)

    def _create_wf(self, ctx, scope):
        return self._create(
            db_api.create_workflow_definition,
            ctx,
            scope,
            name='shared_name',
            definition='empty',
            spec={},
        )

    def _create_action(self, ctx, scope, **values):
        return self._create(
            db_api.create_action_definition,
            ctx,
            scope,
            name='shared_action',
            action_class='a.b.C',
            **values,
        )

    def test_workflow_by_name_prefers_public_over_tenant_private(self):
        self._create_wf(TENANT_CTX, 'private')
        public = self._create_wf(OWNER_CTX, 'public')
        self._create_wf(OTHER_CTX, 'private')

        auth_context.set_ctx(ADMIN_CTX)

        self.assertEqual(
            public.id, db_api.get_workflow_definition('shared_name').id
        )

    def test_workflow_by_name_prefers_admin_own_project(self):
        self._create_wf(TENANT_CTX, 'private')
        self._create_wf(OWNER_CTX, 'public')
        own = self._create_wf(ADMIN_CTX, 'private')

        self.assertEqual(
            own.id, db_api.get_workflow_definition('shared_name').id
        )

    def test_workflow_by_name_falls_back_to_tenant_private(self):
        private = self._create_wf(TENANT_CTX, 'private')

        auth_context.set_ctx(ADMIN_CTX)

        self.assertEqual(
            private.id, db_api.get_workflow_definition('shared_name').id
        )

    def test_workflow_by_id_reaches_tenant_private(self):
        private = self._create_wf(TENANT_CTX, 'private')
        self._create_wf(OWNER_CTX, 'public')

        auth_context.set_ctx(ADMIN_CTX)

        self.assertEqual(
            private.id, db_api.get_workflow_definition(private.id).id
        )

    def test_action_by_name_prefers_system_over_tenant_private(self):
        self._create_action(TENANT_CTX, 'private')
        system = self._create_action(OWNER_CTX, 'public', is_system=True)

        auth_context.set_ctx(ADMIN_CTX)

        self.assertEqual(
            system.id, db_api.load_action_definition('shared_action').id
        )
        self.assertEqual(
            system.id, db_api.get_action_definition('shared_action').id
        )

    def test_workbook_by_name_prefers_public_over_tenant_private(self):
        def create_wb(ctx, scope):
            return self._create(
                db_api.create_workbook,
                ctx,
                scope,
                name='shared_wb',
                definition='empty',
                spec={},
            )

        create_wb(TENANT_CTX, 'private')
        public = create_wb(OWNER_CTX, 'public')

        auth_context.set_ctx(ADMIN_CTX)

        self.assertEqual(public.id, db_api.get_workbook('shared_wb').id)

    def test_same_rank_pick_is_stable(self):
        first = self._create_wf(OTHER_CTX, 'private')
        second = self._create_wf(TENANT_CTX, 'private')

        expected = min(
            (first, second), key=lambda wf: (wf.created_at, wf.id)
        ).id

        auth_context.set_ctx(ADMIN_CTX)

        self.assertEqual(
            expected, db_api.get_workflow_definition('shared_name').id
        )

    def test_id_match_wins_over_public_object_named_like_the_id(self):
        private = self._create_action(TENANT_CTX, 'private')
        self._create(
            db_api.create_action_definition,
            OWNER_CTX,
            'public',
            name=private.id,
            action_class='a.b.C',
        )

        auth_context.set_ctx(ADMIN_CTX)

        self.assertEqual(
            private.id, db_api.get_action_definition(private.id).id
        )

    def test_cron_trigger_by_name_prefers_public_over_tenant_private(self):
        def create_trigger(ctx, scope):
            auth_context.set_ctx(ctx)

            return db_api.create_cron_trigger(
                {
                    'name': 'shared_trigger',
                    'pattern': '* * * * *',
                    'workflow_name': 'my_wf',
                    'workflow_id': None,
                    'workflow_input': {},
                    'next_execution_time': utils.utc_now_sec(),
                    'scope': scope,
                }
            )

        create_trigger(TENANT_CTX, 'private')
        public = create_trigger(OWNER_CTX, 'public')

        auth_context.set_ctx(ADMIN_CTX)

        self.assertEqual(
            public.id, db_api.get_cron_trigger('shared_trigger').id
        )

    def test_non_admin_by_name_prefers_own_over_public(self):
        self._create_wf(OWNER_CTX, 'public')
        own = self._create_wf(TENANT_CTX, 'private')

        self.assertEqual(
            own.id, db_api.get_workflow_definition('shared_name').id
        )
