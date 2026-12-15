=============================
Mistral Client Commands Guide
=============================

The Mistral CLI is available through the OpenStack client (``openstack``),
which is the preferred command-line interface for Mistral deployed in an
OpenStack cloud. For Mistral deployed without Keystone, python-mistralclient
provides ``mistral-standalone``, which offers the same commands (see
:doc:`advanced`). The ``mistral`` command is deprecated: use ``openstack``
or ``mistral-standalone`` instead.

Installation
------------

To install ``openstack``, ``mistral-standalone`` and the deprecated
``mistral`` command via ``pip``:

.. code-block:: console

    $ pip install python-mistralclient python-openstackclient

``mistral-standalone`` needs a python-mistralclient release newer than 6.4.0.
Until then, install python-mistralclient from source:

.. code-block:: console

    $ pip install git+https://opendev.org/openstack/python-mistralclient

See here for more info about `OpenStackClient
<https://docs.openstack.org/python-openstackclient/latest/>`_.

OpenStack Client
----------------

The command ``openstack help`` shows all the available commands and then
``openstack help <sub-command>`` will show the detailed usage.

The full list of Mistral commands that are registered with OpenStack client
can be listed with ``openstack command list``. By default it will list all
commands grouped together, but we can specify only the Mistral command group.

.. code-block:: console

    $ openstack command list --group openstack.workflow_engine.v2
    +------------------------------+-----------------------------------+
    | Command Group                | Commands                          |
    +------------------------------+-----------------------------------+
    | openstack.workflow_engine.v2 | action definition create          |
    |                              | action definition definition show |
    |                              | action definition delete          |
    |                              | action definition list            |
    |                              | action definition show            |
    |                              | action definition update          |
    |                              | action execution delete           |
    ...

Then detailed help output can be requested for an individual command.

.. code-block:: console

    $ openstack help workflow execution create

Deprecated ``mistral`` Command
------------------------------

The deprecated ``mistral`` command exposes the same commands with a
hyphenated syntax (for example ``mistral execution-create`` instead of
``openstack workflow execution create``). Use ``openstack``, or
``mistral-standalone`` for Mistral deployed without Keystone, instead. The
command names differ, run ``openstack help`` or ``mistral-standalone help``
to list them. The ``mistral help`` command lists the deprecated ones.

.. code-block:: console

    $ mistral help
    usage: mistral [--version] [-v] [--log-file LOG_FILE] [-q] [-h] [--debug]
                   [--os-mistral-url MISTRAL_URL]
                   [--os-mistral-version MISTRAL_VERSION]
                   [--os-mistral-service-type SERVICE_TYPE]
    ...

It can also be used with the name of a sub-command.

.. code-block:: console

    $ mistral help execution-create
