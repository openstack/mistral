=============================
Mistral Client Advanced Usage
=============================

The OpenStack client (``openstack``) is the command-line interface for
Mistral deployed in an OpenStack cloud, see :doc:`index`. It authenticates
against Keystone with the usual ``OS_*`` variables or ``clouds.yaml``.

Mistral can also be deployed without Keystone. For that case,
python-mistralclient provides the ``mistral-standalone`` command. It offers
the same commands as the OpenStack client, with the same names:

.. code-block:: console

    $ mistral-standalone --url http://<Mistral host>:8989/v2 workflow list
    $ mistral-standalone help workflow execution create

The Mistral API URL is given with ``--url`` or ``MISTRAL_URL`` and defaults to
``http://localhost:8989/v2``. Run ``mistral-standalone --help`` for the full
list of options.

Authentication Without Keystone
-------------------------------

``--auth-type`` (or ``MISTRAL_AUTH_TYPE``) selects how ``mistral-standalone``
authenticates:

``none`` (default)
    No authentication, for a Mistral server with ``auth_enable = False``.

``token``
    Send a token obtained elsewhere as ``X-Auth-Token``:

    .. code-block:: console

        $ export MISTRAL_AUTH_TYPE=token
        $ export MISTRAL_AUTH_TOKEN=<token>

``keycloak-oidc``
    Get a token from a Keycloak server with OpenID Connect, see below.

To skip the TLS certificate check of the Mistral API, use ``--insecure`` (or
``MISTRAL_INSECURE=true``). To give a CA bundle, use ``--cacert`` (or
``MISTRAL_CACERT``).

Configure Authentication Against Keycloak
-----------------------------------------

Mistral supports authentication against a Keycloak server via the OpenID
Connect protocol (see :doc:`/admin/configuration/config-guide` for the server
side).
On the client side the environment should look as follows:

.. code-block:: console

    $ export MISTRAL_URL=http://<Mistral host>:8989/v2
    $ export MISTRAL_AUTH_TYPE=keycloak-oidc
    $ export KEYCLOAK_URL=https://<Keycloak-server-host>:<Keycloak-server-port>/auth
    $ export KEYCLOAK_REALM=my_keycloak_realm
    $ export OPENID_CLIENT_ID=my_keycloak_client
    $ export OPENID_CLIENT_SECRET=my_keycloak_client_secret
    $ export MISTRAL_USERNAME=admin
    $ export MISTRAL_PASSWORD=secret
    $ mistral-standalone workflow list

.. note:: Unlike Keystone, Keycloak requires registering, in advance, a
    client that accesses resources (Mistral server in our case) protected by
    Keycloak. For this reason, ``OPENID_CLIENT_ID`` and
    ``OPENID_CLIENT_SECRET`` should be assigned with the values registered
    in Keycloak.

The ``--insecure`` and ``--cacert`` options described above also apply to
the requests to the Keycloak server.

Targeting Non-preconfigured Clouds
----------------------------------

Mistral is capable of executing workflows on external OpenStack clouds,
different from the one defined in the `mistral.conf` file in the
`keystone_authtoken` section. (More detail in the
:doc:`/admin/configuration/index`).

The target cloud is given with the ``--os-target-*`` options (or the
``OS_TARGET_*`` variables). The OpenStack client and ``mistral-standalone``
have the same ones:

.. code-block:: console

    $ export OS_AUTH_URL=http://keystone1.example.com:5000/v3
    $ export OS_USERNAME=mistral_user
    ...
    $ export OS_TARGET_AUTH_URL=http://keystone2.example.com:5000/v3
    $ export OS_TARGET_USERNAME=cloud_user
    $ export OS_TARGET_PASSWORD=secret
    $ export OS_TARGET_PROJECT_NAME=cloud_project
    $ export OS_TARGET_USER_DOMAIN_NAME=Default
    $ export OS_TARGET_PROJECT_DOMAIN_NAME=Default
    $ openstack action execution run heat.stacks_list

The ``OS_*`` parameters authenticate you to Mistral through its Keystone, as
usual, while the ``OS_TARGET_*`` parameters define the user that executes the
OpenStack actions of the workflow on the external cloud,
keystone2.example.com.

For a Mistral deployed without Keystone, use ``mistral-standalone`` with the
same ``OS_TARGET_*`` parameters, see the special case below.

The deprecated ``mistral`` command uses older names for some of these
options and environment variables. The others keep the same name:

=================================  ============================
``mistral``                        ``openstack`` and
                                   ``mistral-standalone``
=================================  ============================
``--os-target-tenant-name``        ``--os-target-project-name``
``OS_TARGET_TENANT_NAME``          ``OS_TARGET_PROJECT_NAME``
``--os-target-tenant-id``          ``--os-target-project-id``
``OS_TARGET_TENANT_ID``            ``OS_TARGET_PROJECT_ID``
``--os-target-auth-token``         ``--os-target-token``
``--target_insecure``              ``--os-target-insecure``
``TARGET_MISTRALCLIENT_INSECURE``  ``OS_TARGET_INSECURE``
=================================  ============================

Ownership of and access to Mistral resources (workflows, executions,
environments, ...) always follow the `OS_*` identity. The `OS_TARGET_*`
credentials are only handed to the OpenStack actions run on the external
cloud; they never change who the user is for Mistral itself.

Use cases
^^^^^^^^^

**Authenticate in Mistral and execute OpenStack actions with different users**

As a user of Mistral, I want to execute a workflow with a different user on the
cloud.

**Execute workflows on any OpenStack cloud**

As a user of Mistral, I want to execute a workflow on a cloud of my choice.

Special cases
^^^^^^^^^^^^^

**Using Mistral with zero OpenStack configuration**:

With the targeting feature, it is possible to execute a workflow on any
arbitrary cloud without additional configuration on the Mistral server side.
If authentication is turned off in the Mistral server (Pecan's
`auth_enable = False` option in `mistral.conf`), there is no need to set the
`keystone_authtoken` section. It is possible to have Mistral use an external
OpenStack cloud even when it isn't deployed in an OpenStack environment (i.e.
no Keystone integration).

With this setup, the following call will return the heat stack list:

.. code-block:: console

    $ mistral-standalone \
        --url=http://<Mistral host>:8989/v2 \
        --os-target-auth-url=http://keystone2.example.com:5000/v3 \
        --os-target-username=testuser \
        --os-target-project-name=testproject \
        --os-target-password="MistralRuleZ" \
        action execution run heat.stacks_list

This setup is useful when the Mistral service is not part of the OpenStack
cloud and runs separately. Only the ``OS_TARGET_*`` parameters enable this
operation.
