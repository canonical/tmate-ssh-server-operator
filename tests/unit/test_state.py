# Copyright 2025 Canonical Ltd.
# See LICENSE file for licensing details.

"""tmate-ssh-server charm state unit tests."""

import ipaddress
import typing
from unittest.mock import MagicMock

import ops
import pytest

import state
from state import State


def _mock_charm(
    bind_address: typing.Any = ipaddress.IPv4Address("10.0.0.10"),
    config: dict | None = None,
    haproxy_related: bool = False,
    planned_units: int = 1,
) -> MagicMock:
    """Create a mock charm with the given inputs.

    Args:
        bind_address: The unit bind address, no binding if None.
        config: The charm configuration.
        haproxy_related: Whether the haproxy-route-tcp integration exists.
        planned_units: The number of planned units.

    Returns:
        The mock charm.
    """
    mock_charm = MagicMock(spec=ops.CharmBase)
    mock_charm.config = config or {}
    mock_charm.model.get_relation.return_value = MagicMock() if haproxy_related else None
    mock_charm.app.planned_units.return_value = planned_units
    if bind_address is None:
        mock_charm.model.get_binding.return_value = None
    else:
        mock_charm.model.get_binding.return_value.network.bind_address = bind_address
    return mock_charm


def test_proxyconfig_invalid(monkeypatch: pytest.MonkeyPatch):
    """
    arrange: given a monkeypatched os.environ mapping that contains invalid proxy values.
    act: when charm state is initialized.
    assert: BlockedError is raised.
    """
    monkeypatch.setattr(state.os, "environ", {"JUJU_CHARM_HTTP_PROXY": "INVALID_URL"})

    with pytest.raises(state.BlockedError):
        State.from_charm(_mock_charm(), [])


def test_invalid_bind_address():
    """
    arrange: given mocked juju network.bind_address.
    act: when the state is initialized.
    assert: InvalidCharmStateError is raised.
    """
    with pytest.raises(state.InvalidCharmStateError):
        State.from_charm(_mock_charm(bind_address="invalid_address"), [])


@pytest.mark.parametrize(
    "bind_address",
    [pytest.param(None, id="no binding"), pytest.param("", id="no bind address")],
)
def test_bind_address_not_ready(bind_address: str | None):
    """
    arrange: given mocked juju model get_binding that isn't ready.
    act: when the state is initialized.
    assert: WaitingError is raised.
    """
    with pytest.raises(state.WaitingError):
        State.from_charm(_mock_charm(bind_address=bind_address), [])


def test_invalid_config():
    """
    arrange: given an invalid charm configuration.
    act: when the state is initialized.
    assert: BlockedError is raised.
    """
    with pytest.raises(state.BlockedError):
        State.from_charm(_mock_charm(config={"port": 0}), [])


@pytest.mark.parametrize(
    "haproxy_related, planned_units, valid",
    [
        pytest.param(False, 3, True, id="multiple units without haproxy"),
        pytest.param(True, 1, True, id="single unit with haproxy"),
        pytest.param(True, 2, False, id="multiple units with haproxy"),
    ],
)
def test_haproxy_route_tcp_unit_count(haproxy_related: bool, planned_units: int, valid: bool):
    """
    arrange: given a number of units, with or without the haproxy-route-tcp integration.
    act: when the state is initialized.
    assert: BlockedError is raised for multiple units with haproxy-route-tcp.
    """
    mock_charm = _mock_charm(haproxy_related=haproxy_related, planned_units=planned_units)
    if valid:
        assert State.from_charm(mock_charm, [])
    else:
        with pytest.raises(state.BlockedError, match="single unit"):
            State.from_charm(mock_charm, [])


@pytest.mark.parametrize(
    "haproxy_related, port, valid",
    [
        pytest.param(False, 65535, True, id="high port without haproxy"),
        pytest.param(True, 65525, True, id="max backend port with haproxy"),
        pytest.param(True, 65526, False, id="port above max backend port with haproxy"),
    ],
)
def test_haproxy_route_tcp_port(haproxy_related: bool, port: int, valid: bool):
    """
    arrange: given a port configuration, with or without the haproxy-route-tcp integration.
    act: when the state is initialized.
    assert: BlockedError is raised for ports the haproxy-route-tcp library rejects.
    """
    mock_charm = _mock_charm(config={"port": port}, haproxy_related=haproxy_related)
    if valid:
        assert State.from_charm(mock_charm, [])
    else:
        with pytest.raises(state.BlockedError, match="65525"):
            State.from_charm(mock_charm, [])


@pytest.mark.parametrize(
    "proxied_endpoints, expected",
    [
        pytest.param([], None, id="no endpoints"),
        pytest.param(["10.1.0.1:10022"], state.Endpoint("10.1.0.1", 10022), id="single"),
        pytest.param(
            ["10.1.0.2:10022", "10.1.0.1:10022"],
            state.Endpoint("10.1.0.1", 10022),
            id="multiple endpoints picks the lowest",
        ),
        pytest.param(["fd00::1:10022"], state.Endpoint("fd00::1", 10022), id="ipv6"),
        pytest.param(["[fd00::1]:10022"], state.Endpoint("fd00::1", 10022), id="bracketed ipv6"),
        pytest.param(
            ["no-port", ":10022", "host:port", "host:0", "host:65536"], None, id="invalid"
        ),
        pytest.param(
            [
                "tmate.example.com\nExecStartPost=/bin/true:10022",
                "tmate example.com:10022",
                "[fe80::1%eth0\nExecStartPre=+/bin/true\n#]:10022",
            ],
            None,
            id="invalid hosts",
        ),
        pytest.param(
            ["invalid", "tmate.example.com:2222"],
            state.Endpoint("tmate.example.com", 2222),
            id="invalid endpoints are skipped",
        ),
    ],
)
def test_endpoint_from_proxied_endpoints(
    proxied_endpoints: list[str], expected: state.Endpoint | None
):
    """
    arrange: given endpoints published by the haproxy charm.
    act: when the endpoint is parsed.
    assert: the expected endpoint is selected.
    """
    assert state.Endpoint.from_proxied_endpoints(proxied_endpoints) == expected


@pytest.mark.parametrize(
    "proxied_endpoints, config, expected",
    [
        pytest.param([], {}, state.Endpoint("10.0.0.10", state.TMATE_PORT), id="unit address"),
        pytest.param(
            ["10.1.0.1:2222"], {}, state.Endpoint("10.1.0.1", 2222), id="ingress takes precedence"
        ),
        pytest.param([], {"port": 2222}, state.Endpoint("10.0.0.10", 2222), id="configured port"),
        pytest.param(
            ["10.1.0.1:10022"],
            {"advertised-host": "tmate.example.com", "port": 2222},
            state.Endpoint("tmate.example.com", 10022),
            id="configured host overrides ingress host",
        ),
    ],
)
def test_advertised_endpoint(
    monkeypatch: pytest.MonkeyPatch,
    proxied_endpoints: list[str],
    config: dict,
    expected: state.Endpoint,
):
    """
    arrange: given the charm configuration and endpoints published over haproxy-route-tcp.
    act: when the state is initialized.
    assert: the ingress endpoint is advertised if available, otherwise the unit address, with
        the configured host overriding the host.
    """
    monkeypatch.setattr(state.os, "environ", {})

    charm_state = State.from_charm(_mock_charm(config=config), proxied_endpoints)

    assert charm_state.advertised_endpoint == expected


@pytest.mark.parametrize(
    "config, expected",
    [
        pytest.param(
            {}, state.CharmConfig(advertised_host=None, port=state.TMATE_PORT), id="defaults"
        ),
        pytest.param(
            {"advertised-host": "", "port": 10022}, state.CharmConfig(None, 10022), id="empty host"
        ),
        pytest.param(
            {"advertised-host": " tmate.example.com ", "port": 2222},
            state.CharmConfig("tmate.example.com", 2222),
            id="hostname",
        ),
        pytest.param(
            {"advertised-host": "localhost"}, state.CharmConfig("localhost"), id="single label"
        ),
        pytest.param(
            {"advertised-host": "203.0.113.1"}, state.CharmConfig("203.0.113.1"), id="ipv4"
        ),
        pytest.param(
            {"advertised-host": "2001:db8::1"}, state.CharmConfig("2001:db8::1"), id="ipv6"
        ),
    ],
)
def test_charm_config(config: dict, expected: state.CharmConfig):
    """
    arrange: given valid charm configuration values.
    act: when the charm configuration is parsed.
    assert: the expected configuration is returned.
    """
    mock_charm = MagicMock(spec=ops.CharmBase)
    mock_charm.config = config

    assert state.CharmConfig.from_charm(mock_charm) == expected


@pytest.mark.parametrize(
    "config",
    [
        pytest.param({"advertised-host": "tmate example.com"}, id="host with space"),
        pytest.param({"advertised-host": "tmate.example.com -x"}, id="host with argument"),
        pytest.param(
            {"advertised-host": "-tmate.example.com"}, id="host label starts with hyphen"
        ),
        pytest.param({"advertised-host": "tmate..example.com"}, id="host with empty label"),
        pytest.param({"advertised-host": "tmate.example.com:2222"}, id="host with port"),
        pytest.param({"advertised-host": "a" * 64}, id="host label too long"),
        pytest.param({"advertised-host": "tmate.example.com\n-x"}, id="host with newline"),
        pytest.param(
            {"advertised-host": "tmate\n.example.com"}, id="host label with trailing newline"
        ),
        pytest.param({"advertised-host": "fe80::1%eth0"}, id="ipv6 with scope id"),
        pytest.param(
            {"advertised-host": "fe80::1%i\nExecStartPre=+touch marker\n#"},
            id="ipv6 scope id injection",
        ),
        pytest.param({"port": 0}, id="port too low"),
        pytest.param({"port": 65536}, id="port too high"),
        pytest.param({"port": True}, id="port not an integer"),
    ],
)
def test_charm_config_invalid(config: dict):
    """
    arrange: given invalid charm configuration values.
    act: when the charm configuration is parsed.
    assert: BlockedError is raised.
    """
    mock_charm = MagicMock(spec=ops.CharmBase)
    mock_charm.config = config

    with pytest.raises(state.BlockedError):
        state.CharmConfig.from_charm(mock_charm)
