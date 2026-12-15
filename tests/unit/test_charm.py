# Copyright 2025 Canonical Ltd.
# See LICENSE file for licensing details.

"""tmate-ssh-server charm unit tests."""

import json
from unittest.mock import MagicMock, patch

import ops
import pytest
from ops.testing import Harness

import tmate
from charm import TmateSSHServerOperatorCharm
from state import DEBUG_SSH_INTEGRATION_NAME, HAPROXY_ROUTE_TCP_INTEGRATION_NAME

# Need access to protected functions for testing
# pylint: disable=protected-access


@pytest.fixture(name="workload")
def workload_fixture(monkeypatch: pytest.MonkeyPatch, fingerprints: tmate.Fingerprints):
    """Mock the tmate workload functions on a single parent mock."""
    workload_mock = MagicMock()
    workload_mock.ensure_keys.return_value = fingerprints
    workload_mock.ensure_daemon_running.return_value = tmate.DaemonChange.NONE
    for name in (
        "install_dependencies",
        "ensure_keys",
        "ensure_daemon_running",
        "remove_stopped_containers",
    ):
        monkeypatch.setattr(tmate, name, getattr(workload_mock, name))
    return workload_mock


@pytest.mark.parametrize(
    "event_name",
    ["install", "start", "upgrade_charm", "update_status", "config_changed", "leader_elected"],
)
def test_reconcile(
    harness: Harness, workload: MagicMock, fingerprints: tmate.Fingerprints, event_name: str
):
    """
    arrange: given a unit with an address and a debug-ssh integration.
    act: when a charm event is emitted.
    assert: the workload is set up with the unit address, the port is opened, the debug-ssh
        integration data is published and the unit is active.
    """
    debug_ssh_relation_id = harness.add_relation(DEBUG_SSH_INTEGRATION_NAME, "github-runner")
    harness.begin()

    getattr(harness.charm.on, event_name).emit()

    workload.install_dependencies.assert_called_once_with(None)
    workload.ensure_keys.assert_called_once()
    workload.ensure_daemon_running.assert_called_once_with(
        address="10.0.0.10", port=tmate.PORT, advertised_port=tmate.PORT
    )
    workload.remove_stopped_containers.assert_not_called()
    assert harness.charm.unit.opened_ports() == {ops.Port(protocol="tcp", port=tmate.PORT)}
    assert harness.get_relation_data(debug_ssh_relation_id, harness.charm.unit.name) == {
        "host": "10.0.0.10",
        "port": str(tmate.PORT),
        "rsa_fingerprint": fingerprints.rsa,
        "ed25519_fingerprint": fingerprints.ed25519,
    }
    assert harness.charm.unit.status == ops.ActiveStatus()


def test_reconcile_debug_ssh_relation_joined(harness: Harness, workload: MagicMock):
    """
    arrange: given a running charm.
    act: when a debug-ssh integration is joined.
    assert: the connection details are published to the new integration.
    """
    harness.begin()

    relation_id = harness.add_relation(
        DEBUG_SSH_INTEGRATION_NAME, "github-runner", unit_data={"foo": "bar"}
    )

    workload.ensure_daemon_running.assert_called()
    assert harness.get_relation_data(relation_id, harness.charm.unit.name)["host"] == "10.0.0.10"


@pytest.mark.parametrize(
    "change, startup_logged, restart_logged",
    [
        pytest.param(tmate.DaemonChange.NONE, False, False, id="unchanged"),
        pytest.param(tmate.DaemonChange.STARTED, True, False, id="started"),
        pytest.param(tmate.DaemonChange.RECONFIGURED, False, False, id="reconfigured"),
        pytest.param(tmate.DaemonChange.RECOVERED, False, True, id="recovered"),
    ],
)
def test_reconcile_daemon_change(
    harness: Harness,
    workload: MagicMock,
    change: tmate.DaemonChange,
    startup_logged: bool,
    restart_logged: bool,
):
    """
    arrange: given a workload change applied by ensure_daemon_running.
    act: when the charm reconciles.
    assert: the matching security event is emitted, and stopped containers are removed after a
        recovery.
    """
    workload.ensure_daemon_running.return_value = change
    harness.begin()

    with patch("charm.owasp_log") as mock_log:
        harness.charm.on.update_status.emit()

    assert mock_log.sys_startup.called == startup_logged
    assert mock_log.sys_restart.called == restart_logged
    assert workload.remove_stopped_containers.called == restart_logged
    assert harness.charm.unit.status == ops.ActiveStatus()


def test_reconcile_applies_config(
    harness: Harness, workload: MagicMock, fingerprints: tmate.Fingerprints
):
    """
    arrange: given host, port, haproxy-route-tcp and debug-ssh integrations.
    act: when the configuration changes.
    assert: tmate listens on the port, which is opened and requested from haproxy without TLS,
        and the configured host is advertised.
    """
    harness.set_leader(True)
    harness.update_config({"advertised-host": "tmate.example.com", "port": 2222})
    haproxy_relation_id = harness.add_relation(HAPROXY_ROUTE_TCP_INTEGRATION_NAME, "haproxy")
    debug_ssh_relation_id = harness.add_relation(DEBUG_SSH_INTEGRATION_NAME, "github-runner")
    harness.begin()

    harness.charm.on.config_changed.emit()

    workload.ensure_daemon_running.assert_called_once_with(
        address="tmate.example.com", port=2222, advertised_port=2222
    )
    assert harness.charm.unit.opened_ports() == {ops.Port(protocol="tcp", port=2222)}
    app_data = harness.get_relation_data(haproxy_relation_id, harness.charm.app.name)
    assert json.loads(app_data["port"]) == 2222
    assert json.loads(app_data["backend_port"]) == 2222
    assert json.loads(app_data["enforce_tls"]) is False
    assert json.loads(app_data["tls_terminate"]) is False
    unit_data = harness.get_relation_data(haproxy_relation_id, harness.charm.unit.name)
    assert json.loads(unit_data["address"]) == "10.0.0.10"
    assert harness.get_relation_data(debug_ssh_relation_id, harness.charm.unit.name) == {
        "host": "tmate.example.com",
        "port": "2222",
        "rsa_fingerprint": fingerprints.rsa,
        "ed25519_fingerprint": fingerprints.ed25519,
    }


def test_reconcile_haproxy_route_tcp_created(harness: Harness, workload: MagicMock):
    """
    arrange: given a leader unit with a haproxy-route-tcp integration.
    act: when the integration is created.
    assert: the requirements are published before the library handles the event, so it does
        not warn about a missing port.
    """
    harness.set_leader(True)
    relation_id = harness.add_relation(HAPROXY_ROUTE_TCP_INTEGRATION_NAME, "haproxy")
    harness.begin()
    relation = harness.model.get_relation(HAPROXY_ROUTE_TCP_INTEGRATION_NAME, relation_id)

    with patch("charms.haproxy.v2.haproxy_route_tcp.logger") as lib_logger:
        harness.charm.on[HAPROXY_ROUTE_TCP_INTEGRATION_NAME].relation_created.emit(relation)

    lib_logger.warning.assert_not_called()
    app_data = harness.get_relation_data(relation_id, harness.charm.app.name)
    assert json.loads(app_data["port"]) == tmate.PORT
    workload.ensure_daemon_running.assert_called_once()


def test_reconcile_ingress_endpoint(
    harness: Harness, workload: MagicMock, fingerprints: tmate.Fingerprints
):
    """
    arrange: given haproxy-route-tcp and debug-ssh integrations, with published endpoints.
    act: when the haproxy-route-tcp integration changes.
    assert: the workload and the debug-ssh integration advertise the haproxy endpoint.
    """
    relation_id = harness.add_relation(
        HAPROXY_ROUTE_TCP_INTEGRATION_NAME,
        "haproxy",
        app_data={"endpoints": json.dumps(["10.1.0.2:10022", "10.1.0.1:10022"])},
    )
    debug_ssh_relation_id = harness.add_relation(DEBUG_SSH_INTEGRATION_NAME, "github-runner")
    harness.begin()
    relation = harness.model.get_relation(HAPROXY_ROUTE_TCP_INTEGRATION_NAME, relation_id)
    assert relation

    harness.charm.on[HAPROXY_ROUTE_TCP_INTEGRATION_NAME].relation_changed.emit(
        relation, app=relation.app
    )

    workload.ensure_daemon_running.assert_called_once_with(
        address="10.1.0.1", port=tmate.PORT, advertised_port=tmate.PORT
    )
    assert harness.get_relation_data(debug_ssh_relation_id, harness.charm.unit.name) == {
        "host": "10.1.0.1",
        "port": str(tmate.PORT),
        "rsa_fingerprint": fingerprints.rsa,
        "ed25519_fingerprint": fingerprints.ed25519,
    }
    assert harness.charm.unit.status == ops.ActiveStatus()


def test_reconcile_ingress_removed(harness: Harness, workload: MagicMock):
    """
    arrange: given a haproxy-route-tcp integration with published endpoints.
    act: when the integration is removed.
    assert: the workload advertises the unit address again.
    """
    relation_id = harness.add_relation(
        HAPROXY_ROUTE_TCP_INTEGRATION_NAME,
        "haproxy",
        app_data={"endpoints": json.dumps(["10.1.0.1:10022"])},
    )
    harness.begin()

    harness.remove_relation(relation_id)

    workload.ensure_daemon_running.assert_called_with(
        address="10.0.0.10", port=tmate.PORT, advertised_port=tmate.PORT
    )
    assert harness.charm.unit.status == ops.ActiveStatus()


@pytest.mark.parametrize(
    "config, message",
    [
        pytest.param({"port": 0}, "Invalid port configuration 0.", id="invalid port"),
        pytest.param(
            {"advertised-host": "a b"},
            "Invalid advertised-host configuration 'a b'.",
            id="invalid host",
        ),
    ],
)
def test_reconcile_invalid_config(
    harness: Harness, workload: MagicMock, config: dict, message: str
):
    """
    arrange: given an invalid charm configuration.
    act: when the charm reconciles.
    assert: the reconcile loop is aborted and the unit is blocked.
    """
    harness.update_config(config)
    harness.begin()

    harness.charm.on.config_changed.emit()

    workload.install_dependencies.assert_not_called()
    workload.ensure_daemon_running.assert_not_called()
    assert harness.charm.unit.status == ops.BlockedStatus(message)


def test_reconcile_invalid_proxy_config(
    monkeypatch: pytest.MonkeyPatch, harness: Harness, workload: MagicMock
):
    """
    arrange: given an invalid juju model proxy configuration.
    act: when the charm reconciles.
    assert: the reconcile loop is aborted and the unit is blocked.
    """
    monkeypatch.setenv("JUJU_CHARM_HTTP_PROXY", "INVALID_URL")
    harness.begin()

    harness.charm.on.install.emit()

    workload.install_dependencies.assert_not_called()
    assert harness.charm.unit.status == ops.BlockedStatus("Invalid model proxy configuration.")


def test_reconcile_haproxy_route_tcp_multiple_units(harness: Harness, workload: MagicMock):
    """
    arrange: given an application with multiple units and a haproxy-route-tcp integration.
    act: when the charm reconciles.
    assert: the reconcile loop is aborted and the unit is blocked.
    """
    harness.set_planned_units(2)
    harness.add_relation(HAPROXY_ROUTE_TCP_INTEGRATION_NAME, "haproxy")
    harness.begin()

    harness.charm.on.update_status.emit()

    workload.ensure_daemon_running.assert_not_called()
    assert harness.charm.unit.status == ops.BlockedStatus(
        f"{HAPROXY_ROUTE_TCP_INTEGRATION_NAME} integration requires a single unit."
    )


def test_reconcile_no_address(workload: MagicMock):
    """
    arrange: given a unit without an address.
    act: when the charm is installed.
    assert: the reconcile loop is aborted and the unit is waiting.
    """
    harness = Harness(TmateSSHServerOperatorCharm)
    harness.begin()
    with patch.object(harness.model, "get_binding", return_value=None):
        harness.charm.on.install.emit()

    workload.install_dependencies.assert_not_called()
    assert harness.charm.unit.status == ops.WaitingStatus("Waiting for unit address.")
    harness.cleanup()


@pytest.mark.parametrize(
    "function_name, exception",
    [
        pytest.param("install_dependencies", tmate.DependencySetupError, id="dependencies"),
        pytest.param("ensure_keys", tmate.KeyInstallError, id="keys"),
        pytest.param("ensure_daemon_running", tmate.DaemonError, id="daemon"),
    ],
)
def test_reconcile_workload_error(
    harness: Harness, workload: MagicMock, function_name: str, exception: type[Exception]
):
    """
    arrange: given a workload step that fails.
    act: when the charm reconciles.
    assert: the error is raised so that the unit goes into error status and Juju retries.
    """
    getattr(workload, function_name).side_effect = exception
    harness.begin()

    with pytest.raises(exception):
        harness.charm.on.install.emit()


def test_reconcile_remove_stopped_containers_error(harness: Harness, workload: MagicMock):
    """
    arrange: given a recovered workload whose stopped containers cannot be removed.
    act: when the charm reconciles.
    assert: the error is raised so that the unit goes into error status and Juju retries.
    """
    workload.ensure_daemon_running.return_value = tmate.DaemonChange.RECOVERED
    workload.remove_stopped_containers.side_effect = tmate.DockerError
    harness.begin()

    with pytest.raises(tmate.DockerError):
        harness.charm.on.update_status.emit()
