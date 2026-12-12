# Copyright 2018 - Extreme Networks, Inc.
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

from http import HTTPStatus
import json

from oslo_log import log as logging

from mistral.notifiers import base
from mistral.utils import egress
from mistral.utils import redact


LOG = logging.getLogger(__name__)


class WebhookPublisher(base.NotificationPublisher):
    def publish(self, ctx, ex_id, data, event, timestamp, **kwargs):
        url = kwargs.get('url')
        headers = kwargs.get('headers', {})

        # The webhook url comes from the caller-supplied notify params:
        # the egress session enforces the SSRF policy on it.
        # See lp-2168429
        with egress.session() as session:
            resp = session.post(
                url,
                data=json.dumps(data),
                headers=headers,
                timeout=(3, 10),
                allow_redirects=False,
                stream=True,
            )

            LOG.info(
                "Webook request url=%s code=%s",
                redact.redact_url(url),
                resp.status_code,
            )

            try:
                if resp.status_code not in [HTTPStatus.OK, HTTPStatus.CREATED]:
                    raise Exception(
                        "Webhook returned HTTP %s" % resp.status_code
                    )
            finally:
                resp.close()
