# Copyright 2025 Canonical Ltd.
# See LICENSE file for licensing details.

"""tmate-ssh-server charm actions."""

import logging
import typing

import ops

import tmate
from security_log import owasp_log
from state import CharmStateBaseError, State

logger = logging.getLogger(__name__)


class Observer(ops.Object):
    """Tmate-ssh-server charm actions observer."""

    def __init__(self, charm: ops.CharmBase, get_state: typing.Callable[[], State]):
        """Initialize the observer and register actions handlers.

        Args:
            charm: The parent charm to attach the observer to.
            get_state: Gathers the current charm state.
        """
        super().__init__(charm, "actions-observer")
        self.charm = charm
        self.get_state = get_state

        charm.framework.observe(charm.on.get_server_config_action, self.on_get_server_config)

    def on_get_server_config(self, event: ops.ActionEvent) -> None:
        """Get server configuration values for .tmate.conf.

        Args:
            event: The get-server-config action event.
        """
        try:
            endpoint = self.get_state().advertised_endpoint
        except CharmStateBaseError as exc:
            logger.error("Charm state not ready, %s.", exc)
            event.fail(f"Charm state not ready: {exc}")
            return
        try:
            conf = tmate.generate_tmate_conf(host=endpoint.host, port=endpoint.port)
        except tmate.FingerprintError as exc:
            logger.error("Failed to generate .tmate.conf, %s.", exc)
            event.fail("Failed to generate .tmate.conf. See juju debug-log output.")
            return
        owasp_log.authz_admin(
            userid=self.charm.unit.name,
            admin_activity="get-server-config",
            description=(
                "tmate server configuration (host and SSH key fingerprints) "
                "disclosed via Juju action"
            ),
        )
        event.set_results({"tmate-config": conf})
