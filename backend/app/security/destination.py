"""Which addresses and ports may be contacted."""

import ipaddress

ALLOWED_PORTS = {"http": 80, "https": 443}

# Globally routable, but answered by the cloud host itself.
_PLATFORM = {ipaddress.ip_address("168.63.129.16")}


def is_public_address(address: str) -> bool:
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    if ip in _PLATFORM:
        return False
    if isinstance(ip, ipaddress.IPv6Address):
        embedded = ip.ipv4_mapped or ip.sixtofour or (ip.teredo[1] if ip.teredo else None)
        if embedded is not None and not is_public_address(str(embedded)):
            return False
    return ip.is_global and not ip.is_multicast and not ip.is_reserved


def all_public(addresses: list[str]) -> bool:
    """One unsafe answer spoils the set: the next lookup could hand out that one."""
    return bool(addresses) and all(is_public_address(a) for a in addresses)


def is_allowed_port(scheme: str, port: int | None) -> bool:
    return scheme in ALLOWED_PORTS and port in (None, ALLOWED_PORTS[scheme])
