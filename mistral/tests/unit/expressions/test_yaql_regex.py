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

from mistral import exceptions as exc
from mistral.expressions import yaql_expression as expr
from mistral.tests.unit import base


class YaqlRegexOptionTest(base.BaseTest):
    def setUp(self):
        super(YaqlRegexOptionTest, self).setUp()

        def _restore_context(old_context):
            expr.ROOT_YAQL_CONTEXT = old_context

        self.addCleanup(_restore_context, expr.ROOT_YAQL_CONTEXT)

        expr.ROOT_YAQL_CONTEXT = None

    def test_regex_functions_available_when_enabled(self):
        self.override_config('regex', True, 'yaql')

        self.assertTrue(
            expr.YAQLEvaluator.evaluate('regex("^a+$").matches("aaa")', {})
        )
        self.assertTrue(expr.YAQLEvaluator.evaluate('"aaa" =~ "^a+$"', {}))

    def test_regex_functions_removed_when_disabled(self):
        self.override_config('regex', False, 'yaql')

        for expression in ('regex("^a+$").matches("aaa")',
                           '"aaa" =~ "^a+$"',
                           '"aaa" !~ "^a+$"',
                           '"aaa".matches("^a+$")'):
            self.assertRaises(
                exc.YaqlEvaluationException,
                expr.YAQLEvaluator.evaluate,
                expression,
                {}
            )
