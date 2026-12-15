# Copyright 2025 Canonical Ltd.
# See LICENSE file for licensing details.

"""tmate-ssh-server charm sshdebug module unit tests."""

from ops.testing import Harness

import ssh_debug
import tmate
from state import DEBUG_SSH_INTEGRATION_NAME, Endpoint


def test_update_relation_data(harness: Harness, fingerprints: tmate.Fingerprints):
    """
    arrange: given two debug-ssh integrations.
    act: when update_relation_data is called.
    assert: the connection details are published over every integration.
    """
    relation_ids = [
        harness.add_relation(DEBUG_SSH_INTEGRATION_NAME, app) for app in ("runner-a", "runner-b")
    ]
    harness.begin()

    ssh_debug.update_relation_data(harness.model, Endpoint(host="host", port=2222), fingerprints)

    for relation_id in relation_ids:
        assert harness.get_relation_data(relation_id, harness.charm.unit) == {
            "host": "host",
            "port": "2222",
            "rsa_fingerprint": fingerprints.rsa,
            "ed25519_fingerprint": fingerprints.ed25519,
        }


def test_update_relation_data_no_relations(harness: Harness, fingerprints: tmate.Fingerprints):
    """
    arrange: given no debug-ssh integration.
    act: when update_relation_data is called.
    assert: nothing is published and no error is raised.
    """
    harness.begin()

    ssh_debug.update_relation_data(harness.model, Endpoint(host="host", port=2222), fingerprints)

    assert not harness.model.relations[DEBUG_SSH_INTEGRATION_NAME]
