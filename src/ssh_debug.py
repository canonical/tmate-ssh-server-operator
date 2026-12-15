# Copyright 2025 Canonical Ltd.
# See LICENSE file for licensing details.

"""Functions for the ssh-debug integration."""

import ops

import tmate
from state import DEBUG_SSH_INTEGRATION_NAME, Endpoint


def update_relation_data(
    model: ops.Model, endpoint: Endpoint, fingerprints: tmate.Fingerprints
) -> None:
    """Publish the tmate-ssh-server connection details over all ssh-debug integrations.

    Args:
        model: The charm model.
        endpoint: The endpoint tmate clients connect to.
        fingerprints: The tmate-ssh-server generated fingerprint for RSA and ED25519 keys.
    """
    for relation in model.relations[DEBUG_SSH_INTEGRATION_NAME]:
        relation.data[model.unit].update(
            {
                "host": endpoint.host,
                "port": str(endpoint.port),
                "rsa_fingerprint": fingerprints.rsa,
                "ed25519_fingerprint": fingerprints.ed25519,
            }
        )
