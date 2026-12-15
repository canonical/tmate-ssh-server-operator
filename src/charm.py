#!/usr/bin/env python3

# Copyright 2025 Canonical Ltd.
# See LICENSE file for licensing details.

"""Charm tmate-ssh-server."""

import logging
import typing

import ops
from charms.haproxy.v2.haproxy_route_tcp import HaproxyRouteTcpRequirer

import actions
import ssh_debug
import tmate
from security_log import owasp_log
from state import (
    DEBUG_SSH_INTEGRATION_NAME,
    HAPROXY_ROUTE_TCP_INTEGRATION_NAME,
    BlockedError,
    State,
    WaitingError,
)

logger = logging.getLogger(__name__)


class TmateSSHServerOperatorCharm(ops.CharmBase):
    """Charm tmate-ssh-server."""

    def __init__(self, *args: typing.Any):
        """Initialize the charm and register event handlers.

        Args:
            args: Arguments to initialize the charm base.
        """
        super().__init__(*args)
        for event in (
            self.on.install,
            self.on.start,
            self.on.upgrade_charm,
            self.on.update_status,
            self.on.config_changed,
            self.on.leader_elected,
            self.on[DEBUG_SSH_INTEGRATION_NAME].relation_joined,
            self.on[HAPROXY_ROUTE_TCP_INTEGRATION_NAME].relation_created,
            self.on[HAPROXY_ROUTE_TCP_INTEGRATION_NAME].relation_changed,
            self.on[HAPROXY_ROUTE_TCP_INTEGRATION_NAME].relation_broken,
        ):
            self.framework.observe(event, self._on_event)
        self.haproxy_route_tcp = HaproxyRouteTcpRequirer(self, HAPROXY_ROUTE_TCP_INTEGRATION_NAME)
        self.actions = actions.Observer(self, self._get_state)

    def _get_state(self) -> State:
        """Gather the charm inputs.

        Returns:
            The current charm state.
        """
        relation = self.model.get_relation(HAPROXY_ROUTE_TCP_INTEGRATION_NAME)
        proxied_endpoints = []
        if relation and relation.app and "endpoints" in relation.data[relation.app]:
            proxied_endpoints = self.haproxy_route_tcp.get_proxied_endpoints()
        return State.from_charm(self, proxied_endpoints)

    def _on_event(self, _: ops.EventBase) -> None:
        """Run the reconcile loop and convert aborts into the unit status.

        Errors the operator cannot fix by changing the configuration or the integrations, such
        as failures to install packages or to start the workload, are raised so that the unit
        goes into error status and Juju retries the hook.
        """
        try:
            self._reconcile()
        except BlockedError as exc:
            logger.error("Reconcile blocked: %s", exc.msg)
            self.unit.status = ops.BlockedStatus(exc.msg)
        except WaitingError as exc:
            logger.warning("Reconcile waiting: %s", exc.msg)
            self.unit.status = ops.WaitingStatus(exc.msg)

    def _reconcile(self) -> None:
        """Gather the charm inputs and converge the unit to the desired state."""
        state = self._get_state()
        endpoint = state.advertised_endpoint
        fingerprints = self._reconcile_workload(state)
        self.unit.set_ports(state.config.port)
        self.haproxy_route_tcp.provide_haproxy_route_tcp_requirements(
            port=state.config.port,
            backend_port=state.config.port,
            enforce_tls=False,
            tls_terminate=False,
        )
        ssh_debug.update_relation_data(self.model, endpoint=endpoint, fingerprints=fingerprints)
        self.unit.status = ops.ActiveStatus()

    def _reconcile_workload(self, state: State) -> tmate.Fingerprints:
        """Install the dependencies and keys, then run the workload with the desired endpoint.

        Args:
            state: The charm state.

        Returns:
            The SSH host key fingerprints.

        Raises:
            DependencySetupError: if the dependencies required to start charm has failed.
            KeyInstallError: if the ssh-key installation and fingerprint generation failed.
            DaemonError: if the workload daemon was unable to start.
            DockerError: if the stopped containers could not be removed.
        """
        try:
            tmate.install_dependencies(state.proxy_config)
            fingerprints = tmate.ensure_keys(host_ip=state.ip_addr)
            change = tmate.ensure_daemon_running(
                address=state.advertised_endpoint.host,
                port=state.config.port,
                advertised_port=state.advertised_endpoint.port,
            )
        except (tmate.DependencySetupError, tmate.KeyInstallError, tmate.DaemonError):
            logger.exception("Failed to set up the tmate-ssh-server workload.")
            raise
        if change == tmate.DaemonChange.STARTED:
            owasp_log.sys_startup(
                userid=self.unit.name,
                description="tmate-ssh-server daemon started during charm installation",
            )
        elif change == tmate.DaemonChange.RECOVERED:
            owasp_log.sys_restart(
                userid=self.unit.name,
                description="tmate-ssh-server daemon restarted after being found not running",
            )
            try:
                tmate.remove_stopped_containers()
            except tmate.DockerError:
                logger.exception("Failed to remove stopped containers.")
                raise
        return fingerprints


if __name__ == "__main__":  # pragma: nocover
    ops.main.main(TmateSSHServerOperatorCharm)
