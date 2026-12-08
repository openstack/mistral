.. -*- rst -*-

==============
 Tasks (tasks)
==============

Manage task executions.

A task represents a particular step of a workflow execution. It is created
by the Mistral engine when a workflow is running and tracks the state and
result of an individual unit of work within the workflow.

List Tasks
==========

.. rest_method:: GET /v2/tasks

Lists all task executions.

Normal response codes: 200

Error response codes: unauthorized(401), forbidden(403)

Request
-------

.. rest_parameters:: parameters.yaml

  - marker: marker
  - limit: limit
  - sort_keys: sort_keys
  - sort_dirs: sort_dirs
  - fields: fields
  - name: task_filter_name
  - workflow_name: task_filter_workflow_name
  - workflow_id: task_filter_workflow_id
  - workflow_execution_id: task_filter_workflow_execution_id
  - tags: task_filter_tags
  - state: task_filter_state
  - state_info: task_filter_state_info
  - published: task_filter_published
  - processed: task_filter_processed
  - created_at: task_filter_created_at
  - updated_at: task_filter_updated_at

Response
--------

.. rest_parameters:: parameters.yaml

  - tasks: tasks
  - id: task_id_body
  - name: task_name
  - type: task_type
  - workflow_name: task_workflow_name
  - workflow_namespace: task_workflow_namespace
  - workflow_id: task_workflow_id
  - workflow_execution_id: task_workflow_execution_id
  - tags: task_tags
  - state: task_state
  - state_info: task_state_info
  - project_id: task_project_id
  - runtime_context: task_runtime_context
  - result: task_result
  - published: task_published
  - published_global: task_published_global
  - processed: task_processed
  - created_at: task_created_at
  - updated_at: task_updated_at
  - started_at: task_started_at
  - finished_at: task_finished_at

Show Task
=========

.. rest_method:: GET /v2/tasks/{task_id}

Shows details for a task execution.

Normal response codes: 200

Error response codes: unauthorized(401), forbidden(403), itemNotFound(404)

Request
-------

.. rest_parameters:: parameters.yaml

  - task_id: task_id
  - fields: fields

Response
--------

.. rest_parameters:: parameters.yaml

  - id: task_id_body
  - name: task_name
  - type: task_type
  - workflow_name: task_workflow_name
  - workflow_namespace: task_workflow_namespace
  - workflow_id: task_workflow_id
  - workflow_execution_id: task_workflow_execution_id
  - tags: task_tags
  - state: task_state
  - state_info: task_state_info
  - project_id: task_project_id
  - runtime_context: task_runtime_context
  - result: task_result
  - published: task_published
  - published_global: task_published_global
  - processed: task_processed
  - created_at: task_created_at
  - updated_at: task_updated_at
  - started_at: task_started_at
  - finished_at: task_finished_at

Rerun Task
==========

.. rest_method:: PUT /v2/tasks/{task_id}

Reruns or skips a task execution.

This operation can be used to rerun a failed task or to skip a task
that is in ``ERROR`` state. To rerun a task, set ``state`` to ``RUNNING``
and ``reset`` to ``true``. To skip a task, set ``state`` to ``SKIPPED``.

Normal response codes: 200

Error response codes: badRequest(400), unauthorized(401), forbidden(403),
itemNotFound(404)

Request
-------

.. rest_parameters:: parameters.yaml

  - task_id: task_id
  - state: task_state_update
  - reset: task_reset
  - env: task_env

Response
--------

.. rest_parameters:: parameters.yaml

  - id: task_id_body
  - name: task_name
  - type: task_type
  - workflow_name: task_workflow_name
  - workflow_namespace: task_workflow_namespace
  - workflow_id: task_workflow_id
  - workflow_execution_id: task_workflow_execution_id
  - tags: task_tags
  - state: task_state
  - state_info: task_state_info
  - project_id: task_project_id
  - runtime_context: task_runtime_context
  - result: task_result
  - published: task_published
  - published_global: task_published_global
  - processed: task_processed
  - created_at: task_created_at
  - updated_at: task_updated_at
  - started_at: task_started_at
  - finished_at: task_finished_at

List Sub-Executions of a Task Execution
=======================================

.. rest_method:: GET /v2/tasks/{task_id}/executions

Lists all sub-executions of a task execution.

This returns the workflow executions that were started by a given task,
which is useful for navigating the execution tree of nested workflows.

Normal response codes: 200

Error response codes: unauthorized(401), forbidden(403), itemNotFound(404)

Request
-------

.. rest_parameters:: parameters.yaml

  - task_id: task_id
  - errors_only: sub_execution_errors_only
  - max_depth: sub_execution_max_depth
  - include_output: sub_execution_include_output

Response
--------

.. rest_parameters:: parameters.yaml

  - executions: executions

List Action Executions of a Task
================================

.. rest_method:: GET /v2/tasks/{task_id}/action_executions

Lists the action executions of a task execution. It accepts the same
filters as ``GET /v2/action_executions``, the task execution being given
in the path.

Normal response codes: 200

Error response codes: unauthorized(401), forbidden(403), itemNotFound(404)

Request
-------

.. rest_parameters:: parameters.yaml

  - task_id: task_id
  - marker: marker
  - limit: limit
  - sort_keys: sort_keys
  - sort_dirs: sort_dirs
  - fields: fields
  - name: action_execution_filter_name
  - workflow_name: action_execution_filter_workflow_name
  - state: action_execution_filter_state
  - state_info: action_execution_filter_state_info
  - accepted: action_execution_filter_accepted
  - description: action_execution_filter_description
  - tags: action_execution_filter_tags
  - created_at: action_execution_filter_created_at
  - updated_at: action_execution_filter_updated_at
  - include_output: action_execution_include_output

Response
--------

.. rest_parameters:: parameters.yaml

  - action_executions: action_executions
  - id: action_execution_id
  - name: action_execution_name
  - workflow_name: action_execution_workflow_name
  - workflow_namespace: action_execution_workflow_namespace
  - task_name: action_execution_task_name
  - task_execution_id: action_execution_task_execution_id
  - state: action_execution_state
  - state_info: action_execution_state_info
  - tags: action_execution_tags
  - description: action_execution_description
  - project_id: action_execution_project_id
  - accepted: action_execution_accepted
  - input: action_execution_input
  - output: action_execution_output
  - created_at: action_execution_created_at
  - updated_at: action_execution_updated_at

Show Action Execution of a Task
===============================

.. rest_method:: GET /v2/tasks/{task_id}/action_executions/{action_execution_id}

Shows details for an action execution of a task execution.

Normal response codes: 200

Error response codes: unauthorized(401), forbidden(403), itemNotFound(404)

Request
-------

.. rest_parameters:: parameters.yaml

  - task_id: task_id
  - action_execution_id: action_execution_id_path
  - fields: fields

Response
--------

.. rest_parameters:: parameters.yaml

  - id: action_execution_id
  - name: action_execution_name
  - workflow_name: action_execution_workflow_name
  - workflow_namespace: action_execution_workflow_namespace
  - task_name: action_execution_task_name
  - task_execution_id: action_execution_task_execution_id
  - state: action_execution_state
  - state_info: action_execution_state_info
  - tags: action_execution_tags
  - description: action_execution_description
  - project_id: action_execution_project_id
  - accepted: action_execution_accepted
  - input: action_execution_input
  - output: action_execution_output
  - created_at: action_execution_created_at
  - updated_at: action_execution_updated_at

List Workflow Executions of a Task
==================================

.. rest_method:: GET /v2/tasks/{task_id}/workflow_executions

Lists the workflow executions (sub-workflows) started by a task
execution. It accepts the filters of ``GET /v2/executions`` that apply
to them, the task execution being given in the path. Unlike
``GET /v2/tasks/{task_id}/executions``, it does not walk the whole
execution tree.

Normal response codes: 200

Error response codes: unauthorized(401), forbidden(403), itemNotFound(404)

Request
-------

.. rest_parameters:: parameters.yaml

  - task_id: task_id
  - marker: marker
  - limit: limit
  - sort_keys: sort_keys
  - sort_dirs: sort_dirs
  - fields: fields
  - workflow_name: execution_filter_workflow_name
  - workflow_id: execution_filter_workflow_id
  - description: execution_filter_description
  - tags: execution_filter_tags
  - params: execution_filter_params
  - state: execution_filter_state
  - state_info: execution_filter_state_info
  - input: execution_filter_input
  - output: execution_filter_output
  - created_at: execution_filter_created_at
  - updated_at: execution_filter_updated_at

Response
--------

.. rest_parameters:: parameters.yaml

  - executions: executions
  - id: execution_id_body
  - workflow_id: execution_workflow_id
  - workflow_name: execution_workflow_name
  - workflow_namespace: execution_workflow_namespace
  - description: execution_description
  - tags: execution_tags
  - params: execution_params
  - task_execution_id: execution_task_execution_id
  - root_execution_id: execution_root_execution_id
  - state: execution_state
  - state_info: execution_state_info
  - input: execution_input
  - output: execution_output
  - created_at: execution_created_at
  - updated_at: execution_updated_at
  - project_id: execution_project_id
