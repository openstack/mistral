:tocdepth: 2

==============================
OpenStack Workflow Service API
==============================

This is a reference for the OpenStack Workflow Service API which is provided
by the Mistral project. All of the v2 resources described below are rooted at
the ``/v2`` path and exchange JSON payloads. A few endpoints, described in
the last section, are served at the root of the API.

.. rest_expand_all::
.. include:: workflow.inc
.. include:: workbook.inc
.. include:: task.inc
.. include:: execution.inc
.. include:: action.inc
.. include:: action-execution.inc
.. include:: cron-trigger.inc
.. include:: event-trigger.inc
.. include:: environment.inc
.. include:: code-source.inc
.. include:: dynamic-action.inc
.. include:: root.inc
