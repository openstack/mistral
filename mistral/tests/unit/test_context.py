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

from mistral import context
from mistral import exceptions
from mistral.tests.unit.engine import base


class ContextTest(base.EngineTestCase):
    def setUp(self):
        super(ContextTest, self).setUp()

        self.override_config('auth_enable', True, group='pecan')

    def test_target_insecure(self):
        # Defaults to False if X-Target-Auth-Uri isn't passed.
        headers = context._extract_mistral_auth_params(
            {
                'X-Target-Insecure': 'True',
            }
        )
        self.assertFalse(headers['insecure'])

        headers = {
            "X-Target-Auth-Uri": "uri",
            'X-Target-Auth-Token': 'Token',
        }

        params = context._extract_mistral_auth_params(headers)
        self.assertFalse(params['insecure'])

        headers['X-Target-Insecure'] = 'True'
        params = context._extract_mistral_auth_params(headers)
        self.assertTrue(params['insecure'])

        headers['X-Target-Insecure'] = 'False'
        params = context._extract_mistral_auth_params(headers)
        self.assertFalse(params['insecure'])

        headers['X-Target-Insecure'] = 'S3cure'
        self.assertRaises(
            exceptions.MistralException,
            context._extract_mistral_auth_params,
            headers,
        )

    def _target_headers(self):
        return {
            'X-Target-Auth-Uri': 'http://keystone2:5000/v3',
            'X-Target-Auth-Token': 'target-token',
            'X-Target-Project-Id': 'victim-project',
            'X-Target-User-Id': 'target-user',
            'X-Target-User-Name': 'target-user-name',
        }

    def _keystone_env(self):
        return {
            'HTTP_X_AUTH_TOKEN': 'local-token',
            'HTTP_X_PROJECT_ID': 'my-project',
            'HTTP_X_PROJECT_NAME': 'my-project-name',
            'HTTP_X_USER_ID': 'my-user',
            'HTTP_X_USER_NAME': 'me',
            'HTTP_X_ROLES': 'member',
            'keystone.token_info': {'token': {'expires_at': 'later'}},
        }

    def _use_ctx(self, ctx):
        if context.has_ctx():
            self.addCleanup(context.set_ctx, context.ctx())

        context.set_ctx(ctx)

    def test_target_headers_do_not_override_identity(self):
        ctx = context.MistralContext.from_environ(
            self._target_headers(), self._keystone_env()
        )

        self.assertEqual('my-project', ctx.project_id)
        self.assertEqual('my-user', ctx.user_id)
        self.assertEqual('me', ctx.user_name)
        self.assertEqual('local-token', ctx.auth_token)
        self.assertFalse(ctx.is_admin)

        self.assertTrue(ctx.is_target)
        self.assertEqual('http://keystone2:5000/v3', ctx.auth_uri)
        self.assertEqual('target-token', ctx.target_auth_token)
        self.assertEqual('victim-project', ctx.target_project_id)
        self.assertEqual('target-user-name', ctx.target_user_name)

    def test_is_admin_depends_on_auth(self):
        ctx = context.MistralContext.from_environ({}, self._keystone_env())

        self.assertFalse(ctx.is_admin)

        self.override_config('auth_enable', False, group='pecan')

        ctx = context.MistralContext.from_environ({}, {})

        self.assertTrue(ctx.is_admin)

    def test_action_context_uses_target_credentials(self):
        self._use_ctx(
            context.MistralContext.from_environ(
                self._target_headers(), self._keystone_env()
            )
        )

        security = context.create_action_context({}).security

        self.assertTrue(security.is_target)
        self.assertEqual('target-token', security.auth_token)
        self.assertEqual('victim-project', security.project_id)
        self.assertIsNone(security.project_name)
        self.assertEqual('target-user-name', security.user_name)
        self.assertEqual('http://keystone2:5000/v3', security.auth_uri)

    def test_action_context_without_target(self):
        self._use_ctx(
            context.MistralContext.from_environ({}, self._keystone_env())
        )

        security = context.create_action_context({}).security

        self.assertFalse(security.is_target)
        self.assertEqual('local-token', security.auth_token)
        self.assertEqual('my-project', security.project_id)
        self.assertEqual('my-project-name', security.project_name)
        self.assertEqual('me', security.user_name)

    def test_target_credentials_survive_serialization(self):
        ctx = context.MistralContext.from_environ(
            self._target_headers(), self._keystone_env()
        )

        restored = context.MistralContext.from_dict(ctx.to_dict())

        self.assertEqual('my-project', restored.project_id)
        self.assertTrue(restored.is_target)
        self.assertEqual('target-token', restored.target_auth_token)
        self.assertEqual('victim-project', restored.target_project_id)
        self.assertEqual('target-user-name', restored.target_user_name)

    def test_action_context_drops_local_trust_for_target(self):
        ctx = context.MistralContext.from_environ(
            self._target_headers(), self._keystone_env()
        )
        ctx.trust_id = 'local-trust'
        ctx.is_trust_scoped = True
        self._use_ctx(ctx)

        security = context.create_action_context({}).security

        self.assertFalse(security.is_trust_scoped)
        self.assertIsNone(security.trust_id)

    def test_action_context_keeps_local_trust(self):
        ctx = context.MistralContext.from_environ({}, self._keystone_env())
        ctx.trust_id = 'local-trust'
        ctx.is_trust_scoped = True
        self._use_ctx(ctx)

        security = context.create_action_context({}).security

        self.assertTrue(security.is_trust_scoped)
        self.assertEqual('local-trust', security.trust_id)
