# Copyright 2025 Canonical Ltd.
# See LICENSE file for licensing details.

"""Integration tests for the tmate-ssh-server charm haproxy-route-tcp integration."""

import logging
import socket

from juju.action import Action
from juju.application import Application
from juju.model import Model
from juju.unit import Unit

from tmate import PORT

logger = logging.getLogger(__name__)


async def test_haproxy_route_tcp(model: Model, tmate_ssh_server: Application, unit: Unit):
    """
    arrange: given a tmate-ssh-server charm and a haproxy charm with a certificate provider.
    act: when the tmate-ssh-server charm is integrated with haproxy over haproxy-route-tcp.
    assert: the server config advertises the haproxy address, which forwards to the SSH server.
    """
    # python-libjuju does not support the 26.04 base the haproxy 3.2 track is published on.
    haproxy: Application = await model.deploy("haproxy", channel="2.8/edge", base="ubuntu@24.04")
    certificates: Application = await model.deploy(
        "self-signed-certificates", channel="1/edge", base="ubuntu@24.04"
    )
    await model.integrate(f"{haproxy.name}:certificates", f"{certificates.name}:certificates")
    await model.integrate(
        f"{tmate_ssh_server.name}:haproxy-route-tcp", f"{haproxy.name}:haproxy-route-tcp"
    )
    await model.wait_for_idle(
        apps=[tmate_ssh_server.name, haproxy.name, certificates.name],
        status="active",
        idle_period=30,
        timeout=30 * 60,
    )

    haproxy_address = await next(iter(haproxy.units)).get_public_address()
    action: Action = await unit.run_action("get-server-config")
    await action.wait()
    assert action.status == "completed", f"get-server-config action failed: {action.status}"
    tmate_config = action.results["tmate-config"]
    logger.info("tmate config: %s", tmate_config)
    assert f"set -g tmate-server-host {haproxy_address}" in tmate_config
    assert f"set -g tmate-server-port {PORT}" in tmate_config

    with socket.create_connection((haproxy_address, PORT), timeout=60) as sock:
        banner = sock.recv(256)
    assert banner.startswith(b"SSH-2.0"), f"Unexpected banner through haproxy: {banner!r}"


async def test_haproxy_route_tcp_config(model: Model, tmate_ssh_server: Application, unit: Unit):
    """
    arrange: given a tmate-ssh-server charm integrated with haproxy over haproxy-route-tcp.
    act: when the host and port configurations are changed.
    assert: the server config advertises the configured host and haproxy forwards the new port.
    """
    host = "tmate.example.com"
    port = 2222
    haproxy: Application = model.applications["haproxy"]

    await tmate_ssh_server.set_config({"advertised-host": host, "port": str(port)})
    await model.wait_for_idle(
        apps=[tmate_ssh_server.name, haproxy.name],
        status="active",
        idle_period=30,
        timeout=30 * 60,
    )

    action: Action = await unit.run_action("get-server-config")
    await action.wait()
    assert action.status == "completed", f"get-server-config action failed: {action.status}"
    tmate_config = action.results["tmate-config"]
    logger.info("tmate config: %s", tmate_config)
    assert f"set -g tmate-server-host {host}" in tmate_config
    assert f"set -g tmate-server-port {port}" in tmate_config

    haproxy_address = await next(iter(haproxy.units)).get_public_address()
    with socket.create_connection((haproxy_address, port), timeout=60) as sock:
        banner = sock.recv(256)
    assert banner.startswith(b"SSH-2.0"), f"Unexpected banner through haproxy: {banner!r}"
