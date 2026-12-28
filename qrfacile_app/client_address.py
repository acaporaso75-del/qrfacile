"""Address of the visitor when the app is behind a reverse proxy.

``X-Forwarded-For`` is read only when the connection comes from a trusted proxy, and
only back to the first address that is not a trusted proxy. By default the proxies on
this machine and on the private network are trusted; QRFACILE_TRUSTED_PROXIES (IP
addresses or networks separated by commas) replaces that default. A proxy with a
public address must be declared there.
"""
from __future__ import annotations

import ipaddress
import os
from functools import lru_cache

from fastapi import Request

SETTING = "QRFACILE_TRUSTED_PROXIES"
LOCAL_NETWORKS = "127.0.0.0/8, ::1, 10.0.0.0/8, 172.16.0.0/12, 192.168.0.0/16, fc00::/7"


@lru_cache(maxsize=8)
def _networks(declared: str) -> tuple:
    try:
        return tuple(ipaddress.ip_network(item.strip(), strict=False)
                     for item in declared.split(",") if item.strip())
    except ValueError:
        raise RuntimeError(f"{SETTING}: usare indirizzi IP o reti separati da virgole") from None


def trusted_networks() -> tuple:
    return _networks((os.getenv(SETTING) or "").strip() or LOCAL_NETWORKS)


def _address(value: str):
    try:
        address = ipaddress.ip_address(value.strip())
    except ValueError:
        return None
    return getattr(address, "ipv4_mapped", None) or address


def client_address(request: Request) -> str | None:
    networks = trusted_networks()
    client = getattr(request, "client", None)
    peer = (client.host if client else "") or ""
    current = _address(peer)
    if peer and current is None:
        return peer[:80]
    # No peer address means a local socket, which only a proxy on this machine can use.
    # items() keeps repeated headers, which together form one list.
    hops = ",".join(v for name, v in request.headers.items() if name.lower() == "x-forwarded-for").split(",")
    while hops and (current is None or any(current in network for network in networks)):
        previous = _address(hops.pop())
        if previous is None:
            break
        current = previous
    return str(current) if current else None


# A mistake in the setting must stop the start, not the logins.
trusted_networks()
