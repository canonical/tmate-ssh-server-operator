# Copyright 2025 Canonical Ltd.
# See LICENSE file for licensing details.

"""tmate-ssh-server charm actions unit tests."""

from unittest.mock import MagicMock, patch

import ops
import pytest

import tmate
from charm import TmateSSHServerOperatorCharm
from state import Endpoint, WaitingError

from .factories import StateFactory


def test_on_get_server_config_fail(
    monkeypatch: pytest.MonkeyPatch,
    charm: TmateSSHServerOperatorCharm,
):
    """
    arrange: given a unit without an address.
    act: when on_get_server_config is called.
    assert: the event is failed.
    """
    monkeypatch.setattr(
        charm.actions, "get_state", MagicMock(side_effect=WaitingError("no address"))
    )

    mock_event = MagicMock(spec=ops.ActionEvent)
    charm.actions.on_get_server_config(mock_event)

    mock_event.fail.assert_called_once()


def test_on_get_server_config_error(
    monkeypatch: pytest.MonkeyPatch,
    charm: TmateSSHServerOperatorCharm,
):
    """
    arrange: given a monkeypatched tmate.generate_tmate_conf that raises an exception.
    act: when on_get_server_config is called.
    assert: the event is failed.
    """
    monkeypatch.setattr(
        tmate,
        "generate_tmate_conf",
        MagicMock(spec=tmate.generate_tmate_conf, side_effect=[tmate.FingerprintError]),
    )

    mock_event = MagicMock(spec=ops.ActionEvent)
    charm.actions.on_get_server_config(mock_event)

    mock_event.fail.assert_called_once()


def test_on_get_server_config(
    monkeypatch: pytest.MonkeyPatch,
    charm: TmateSSHServerOperatorCharm,
):
    """
    arrange: given a monkeypatched tmate.generate_tmate_conf that returns a tmate config.
    act: when on_get_server_config is called.
    assert: the event returns the tmate configuration values.
    """
    monkeypatch.setattr(
        tmate,
        "generate_tmate_conf",
        MagicMock(spec=tmate.generate_tmate_conf, return_value=(value := "test_config_value")),
    )

    mock_event = MagicMock(spec=ops.ActionEvent)
    charm.actions.on_get_server_config(mock_event)

    mock_event.set_results.assert_called_once_with({"tmate-config": value})


def test_on_get_server_config_emits_authz_admin(
    monkeypatch: pytest.MonkeyPatch,
    charm: TmateSSHServerOperatorCharm,
):
    """
    arrange: given a monkeypatched tmate.generate_tmate_conf and a patched owasp_log.
    act: when on_get_server_config discloses the server configuration.
    assert: an authz_admin security event is emitted, so the disclosure is audited.
    """
    monkeypatch.setattr(
        tmate,
        "generate_tmate_conf",
        MagicMock(spec=tmate.generate_tmate_conf, return_value="test_config_value"),
    )

    with patch("actions.owasp_log") as mock_log:
        charm.actions.on_get_server_config(MagicMock(spec=ops.ActionEvent))

    mock_log.authz_admin.assert_called_once_with(
        userid=charm.unit.name,
        admin_activity="get-server-config",
        description=(
            "tmate server configuration (host and SSH key fingerprints) "
            "disclosed via Juju action"
        ),
    )


def test_on_get_server_config_ingress(
    monkeypatch: pytest.MonkeyPatch,
    charm: TmateSSHServerOperatorCharm,
):
    """
    arrange: given a state with an endpoint exposed over haproxy-route-tcp.
    act: when on_get_server_config is called.
    assert: the tmate configuration points to the ingress endpoint.
    """
    monkeypatch.setattr(
        charm.actions,
        "get_state",
        MagicMock(return_value=StateFactory(ingress_endpoint=Endpoint("10.1.0.1", 2222))),
    )
    generate_tmate_conf_mock = MagicMock(spec=tmate.generate_tmate_conf, return_value="conf")
    monkeypatch.setattr(tmate, "generate_tmate_conf", generate_tmate_conf_mock)

    charm.actions.on_get_server_config(MagicMock(spec=ops.ActionEvent))

    generate_tmate_conf_mock.assert_called_once_with(host="10.1.0.1", port=2222)
