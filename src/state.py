# Copyright 2025 Canonical Ltd.
# See LICENSE file for licensing details.

"""tmate-ssh-server states."""

import dataclasses
import ipaddress
import logging
import os
import re
import typing

import ops
from pydantic import BaseModel, HttpUrl, ValidationError

logger = logging.getLogger(__name__)

DEBUG_SSH_INTEGRATION_NAME = "debug-ssh"
HAPROXY_ROUTE_TCP_INTEGRATION_NAME = "haproxy-route-tcp"

TMATE_PORT = 10022
# The haproxy-route-tcp library limits the backend port to 65525.
HAPROXY_ROUTE_TCP_MAX_BACKEND_PORT = 65525

_HOSTNAME_LABEL_RE = re.compile(r"[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?")


class CharmStateBaseError(Exception):
    """Represents an error with charm state."""


class InvalidCharmStateError(CharmStateBaseError):
    """Represents an invalid charm state."""

    def __init__(self, reason: str):
        """Initialize the error.

        Args:
            reason: The reason why the state is invalid.
        """
        self.reason = reason


class StatusError(CharmStateBaseError):
    """Base error aborting the reconcile loop with a unit status.

    Attributes:
        msg: The unit status message.
    """

    def __init__(self, msg: str):
        """Initialize the error.

        Args:
            msg: The unit status message.
        """
        super().__init__(msg)
        self.msg = msg


class BlockedError(StatusError):
    """Error requiring operator action, converted into a blocked status."""


class WaitingError(StatusError):
    """Error expected to resolve on its own, converted into a waiting status."""


class ProxyConfig(BaseModel):
    """Configuration for accessing Jenkins through proxy.

    Attributes:
        http_proxy: The http proxy URL.
        https_proxy: The https proxy URL.
        no_proxy: Comma separated list of hostnames to bypass proxy.
    """

    http_proxy: typing.Optional[HttpUrl]
    https_proxy: typing.Optional[HttpUrl]
    no_proxy: typing.Optional[str]

    @classmethod
    def from_env(cls) -> typing.Optional["ProxyConfig"]:
        """Instantiate ProxyConfig from juju charm environment.

        Returns:
            ProxyConfig if proxy configuration is provided, None otherwise.
        """
        http_proxy = os.environ.get("JUJU_CHARM_HTTP_PROXY")
        https_proxy = os.environ.get("JUJU_CHARM_HTTPS_PROXY")
        no_proxy = os.environ.get("JUJU_CHARM_NO_PROXY")
        if not http_proxy and not https_proxy:
            return None
        # Mypy doesn't understand str is supposed to be converted to HttpUrl by Pydantic.
        return cls(
            http_proxy=http_proxy, https_proxy=https_proxy, no_proxy=no_proxy  # type: ignore
        )


def _is_valid_host(host: str) -> bool:
    """Check whether the host is an IP address or an RFC 1123 hostname.

    Args:
        host: The host to validate.

    Returns:
        True if the host is valid.
    """
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return len(host) <= 253 and all(
            _HOSTNAME_LABEL_RE.fullmatch(label) for label in host.split(".")
        )
    # IPv6 scope IDs accept arbitrary characters, including whitespace and newlines.
    return not (isinstance(address, ipaddress.IPv6Address) and address.scope_id)


@dataclasses.dataclass(frozen=True)
class CharmConfig:
    """The tmate-ssh-server charm configuration.

    Attributes:
        advertised_host: The host advertised to tmate clients, overriding any discovered address.
        port: The port tmate-ssh-server listens on.
    """

    advertised_host: typing.Optional[str] = None
    port: int = TMATE_PORT

    @classmethod
    def from_charm(cls, charm: ops.CharmBase) -> "CharmConfig":
        """Initialize the configuration from charm.

        Args:
            charm: The charm root TmateSSHServer charm.

        Returns:
            The tmate-ssh-server charm configuration.

        Raises:
            BlockedError: if a configuration value is invalid.
        """
        advertised_host = str(charm.config.get("advertised-host") or "").strip() or None
        if advertised_host is not None and not _is_valid_host(advertised_host):
            raise BlockedError(f"Invalid advertised-host configuration {advertised_host!r}.")
        port = charm.config.get("port", TMATE_PORT)
        if not isinstance(port, int) or isinstance(port, bool) or not 0 < port <= 65535:
            raise BlockedError(f"Invalid port configuration {port!r}.")
        return cls(advertised_host=advertised_host, port=port)


@dataclasses.dataclass(frozen=True)
class Endpoint:
    """An address that tmate clients use to reach the tmate-ssh-server.

    Attributes:
        host: The hostname or IP address.
        port: The TCP port.
    """

    host: str
    port: int

    @classmethod
    def from_proxied_endpoints(
        cls, proxied_endpoints: typing.Sequence[str]
    ) -> typing.Optional["Endpoint"]:
        """Select the endpoint to advertise from the haproxy-route-tcp proxied endpoints.

        Args:
            proxied_endpoints: The "<host>:<port>" endpoints published by the haproxy charm.

        Returns:
            The endpoint to advertise, None if no valid endpoint is available.
        """
        endpoints = []
        for proxied_endpoint in proxied_endpoints:
            host, _, port = proxied_endpoint.rpartition(":")
            host = host.removeprefix("[").removesuffix("]")
            if not _is_valid_host(host) or not port.isdigit() or not 0 < int(port) <= 65535:
                logger.warning("Ignoring invalid proxied endpoint %s.", proxied_endpoint)
                continue
            endpoints.append(cls(host=host, port=int(port)))
        return min(endpoints, key=lambda endpoint: (endpoint.host, endpoint.port), default=None)


@dataclasses.dataclass(frozen=True)
class State:
    """The tmate-ssh-server operator charm state.

    Attributes:
        ip_addr: The host IP address of the given tmate-ssh-server unit.
        proxy_config: The proxy configuration to apply to services used by tmate.
        config: The charm configuration.
        ingress_endpoint: The endpoint exposed by the haproxy-route-tcp integration, if any.
        advertised_endpoint: The endpoint tmate clients should connect to.
    """

    ip_addr: typing.Union[ipaddress.IPv4Address, ipaddress.IPv6Address, str]
    proxy_config: typing.Optional[ProxyConfig]
    config: CharmConfig = CharmConfig()
    ingress_endpoint: typing.Optional[Endpoint] = None

    @property
    def advertised_endpoint(self) -> Endpoint:
        """The endpoint tmate clients should connect to.

        Returns:
            The ingress endpoint if available, otherwise the unit address and the listen port.
            The configured host, if any, replaces the host of either.
        """
        if self.ingress_endpoint:
            host, port = self.ingress_endpoint.host, self.ingress_endpoint.port
        else:
            host, port = str(self.ip_addr), self.config.port
        return Endpoint(host=self.config.advertised_host or host, port=port)

    @classmethod
    def from_charm(cls, charm: ops.CharmBase, proxied_endpoints: typing.Sequence[str]) -> "State":
        """Gather the charm inputs: configuration, integrations, units and network.

        Args:
            charm: The charm root TmateSSHServer charm.
            proxied_endpoints: The endpoints published over the haproxy-route-tcp integration.

        Returns:
            The current state of tmate-ssh-server charm.

        Raises:
            InvalidCharmStateError: if the network bind address was not of IPv4/IPv6.
            BlockedError: if the charm configuration or deployment is invalid.
            WaitingError: if the unit has no address yet.
        """
        config = CharmConfig.from_charm(charm)
        try:
            proxy_config = ProxyConfig.from_env()
        except ValidationError as exc:
            logger.error("Invalid juju model proxy configuration, %s", exc)
            raise BlockedError("Invalid model proxy configuration.") from exc

        if charm.model.get_relation(HAPROXY_ROUTE_TCP_INTEGRATION_NAME):
            if charm.app.planned_units() > 1:
                raise BlockedError(
                    f"{HAPROXY_ROUTE_TCP_INTEGRATION_NAME} integration requires a single unit."
                )
            if config.port > HAPROXY_ROUTE_TCP_MAX_BACKEND_PORT:
                raise BlockedError(
                    f"{HAPROXY_ROUTE_TCP_INTEGRATION_NAME} integration requires port <= "
                    f"{HAPROXY_ROUTE_TCP_MAX_BACKEND_PORT}."
                )

        binding = charm.model.get_binding("juju-info")
        if not binding or not binding.network.bind_address:
            raise WaitingError("Waiting for unit address.")
        # If unable to get a casted IPvX address, it is not useful.
        # https://github.com/canonical/operator/blob/8a08e8e1b389fce4e7b54663863c4b2d06e72224/ops/model.py#L939-L947
        if isinstance(binding.network.bind_address, str):
            raise InvalidCharmStateError(
                f"Invalid network bind address {binding.network.bind_address}."
            )

        return cls(
            ip_addr=binding.network.bind_address,
            proxy_config=proxy_config,
            config=config,
            ingress_endpoint=Endpoint.from_proxied_endpoints(proxied_endpoints),
        )
