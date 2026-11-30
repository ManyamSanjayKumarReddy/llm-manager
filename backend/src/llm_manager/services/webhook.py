"""Posting an alert to the admins' webhook, and only to public addresses.

The address is typed in by an admin, but the router sends the request from inside the company
network. Left unchecked, it could be made to call the cloud's metadata service
(``169.254.169.254``), a database admin page on ``localhost`` or any internal service. So:

* the address is checked when it is saved (``check_url``: no credentials, no ``localhost`` or
  ``*.internal`` names, no private IP numbers), and again when an alert goes out, because a name
  can be pointed somewhere else later;
* when an alert goes out the name is resolved here, every answer must be a public address, and the
  request is sent to that very address (with the original name as ``Host`` and for the TLS check),
  so the name cannot change its mind between the check and the connection;
* redirects are never followed.

Setting ``ALERT_WEBHOOK_ALLOW_PRIVATE=true`` skips the address rules, for a chat server that only
lives inside the network. Credentials in the address and the other format rules still apply.
"""

import asyncio
import ipaddress
import socket
from collections.abc import Awaitable, Callable
from typing import Any
from urllib.parse import urlsplit

import httpx

_DEFAULT_PORTS = {"http": 80, "https": 443}
_INTERNAL_SUFFIXES = (".localhost", ".local", ".internal", ".lan", ".localdomain", ".home.arpa")

Resolver = Callable[[str, int], Awaitable[list[str]]]


class DestinationRefusedError(ValueError):
    """The webhook address is not one alerts may be sent to (the message says why)."""


def is_public(address: str) -> bool:
    """True for an address on the public internet (not private, loopback, link-local, ...)."""
    ip = ipaddress.ip_address(address.split("%", 1)[0])
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped  # ::ffff:127.0.0.1 is 127.0.0.1
    return ip.is_global and not ip.is_multicast


def _literal(host: str) -> str | None:
    try:
        return str(ipaddress.ip_address(host))
    except ValueError:
        return None


def check_url(url: str, *, allow_private: bool = False) -> tuple[str, int]:
    """Check an address without any network access. Returns its host name and port."""
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError as error:
        raise DestinationRefusedError("the webhook address is not a valid URL") from error
    host = parts.hostname
    if parts.scheme not in _DEFAULT_PORTS or not host:
        raise DestinationRefusedError(
            "the webhook address must look like https://hooks.example.com/x"
        )
    if parts.username or parts.password:
        raise DestinationRefusedError(
            "the webhook address must not contain a user name or password"
        )
    if not allow_private:
        literal = _literal(host)
        if literal is not None and not is_public(literal):
            raise DestinationRefusedError(
                f"{host} is a private or internal address; alerts are only sent to public ones"
            )
        if host == "localhost" or host.endswith(_INTERNAL_SUFFIXES):
            raise DestinationRefusedError(
                f"{host} is an internal name; alerts are only sent to public addresses"
            )
    return host, port or _DEFAULT_PORTS[parts.scheme]


async def _system_resolver(host: str, port: int) -> list[str]:
    try:
        found = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError as error:
        raise DestinationRefusedError(f"{host} could not be resolved: {error}") from error
    return list(dict.fromkeys(str(info[4][0]) for info in found))


async def addresses_for(
    url: str, *, allow_private: bool = False, resolver: Resolver | None = None
) -> list[str]:
    """The addresses ``url`` may be sent to: every one the name points to must be public."""
    host, port = check_url(url, allow_private=allow_private)
    literal = _literal(host)
    found = [literal] if literal else await (resolver or _system_resolver)(host, port)
    if not found:
        raise DestinationRefusedError(f"{host} has no address")
    if not allow_private:
        bad = next((a for a in found if not is_public(a)), None)
        if bad is not None:
            raise DestinationRefusedError(
                f"{host} points to a private or internal address ({bad}); "
                "alerts are only sent to public ones"
            )
    return found


async def post_json(
    url: str,
    payload: dict[str, Any],
    *,
    allow_private: bool = False,
    timeout_s: float = 10.0,
    resolver: Resolver | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> None:
    """POST ``payload`` to ``url`` at the address that was checked. Raises on any failure."""
    addresses = await addresses_for(url, allow_private=allow_private, resolver=resolver)
    parts = urlsplit(url)
    host, port = check_url(url, allow_private=allow_private)
    named = _literal(host) is None
    last: httpx.HTTPError | None = None
    async with httpx.AsyncClient(
        timeout=timeout_s, follow_redirects=False, transport=transport
    ) as client:
        for address in addresses:
            ip = f"[{address}]" if ":" in address else address
            target = parts._replace(netloc=f"{ip}:{port}").geturl()
            try:
                response = await client.post(
                    target,
                    json=payload,
                    headers={"Host": parts.netloc},
                    extensions={"sni_hostname": host} if named and parts.scheme == "https" else {},
                )
            except (httpx.ConnectError, httpx.ConnectTimeout) as error:
                last = error  # this address did not answer: try the next one the name has
                continue
            response.raise_for_status()
            return
    raise last or DestinationRefusedError(f"{host} has no address")
