.. -*- rst -*-

===========
 API Root
===========

These endpoints are served at the root of the API, not under ``/v2``.

List API Versions
=================

.. rest_method:: GET /

Lists the versions of the API.

Normal response codes: 200

Response
--------

.. rest_parameters:: parameters.yaml

  - versions: versions
  - id: version_id
  - status: version_status
  - links: version_links

Show Deployment Information
===========================

.. rest_method:: GET /info

Returns the content of the JSON file given by the ``[api]
info_json_file_path`` option, for operators to publish information about
the deployment. The endpoint is disabled unless ``[api]
enable_info_endpoint`` is set.

Normal response codes: 200

Error response codes: badRequest(400)

Show Maintenance Status
=======================

.. rest_method:: GET /maintenance

Shows the maintenance status of the cluster.

Requires the ``maintenance:get`` policy, admin only by default.

Normal response codes: 200

Error response codes: unauthorized(401), forbidden(403)

Response
--------

.. rest_parameters:: parameters.yaml

  - status: maintenance_status

Update Maintenance Status
=========================

.. rest_method:: PUT /maintenance

Updates the maintenance status of the cluster.

Setting ``PAUSED`` pauses the running workflow executions of all projects
and waits for their running tasks to finish: the returned status is
``PAUSING`` until they are done, then ``PAUSED``. Setting ``RUNNING``
resumes the executions.

The pause is run by a scheduled job. The API process doesn't run a
scheduler, so an engine picks up the job only after ``[scheduler]
pickup_job_after`` (60 seconds by default): the status can stay
``PAUSING`` for that long.

While the status is not ``RUNNING``, the API refuses requests other than
``GET`` with ``423 Locked``. The exceptions are this endpoint, cancelling a
workflow execution, and, while ``PAUSING``, completing an action execution.

Requires the ``maintenance:update`` policy, admin only by default.

Normal response codes: 200

Error response codes: badRequest(400), unauthorized(401), forbidden(403)

Request
-------

.. rest_parameters:: parameters.yaml

  - status: maintenance_status_update

Response
--------

.. rest_parameters:: parameters.yaml

  - status: maintenance_status
