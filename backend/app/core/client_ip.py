"""
Trusted proxy-aware client IP extraction & IPv6 /64 normalization.

Security invariants:
- Never trust CF-Connecting-IP or X-Forwarded-For unless the immediate TCP peer
  (request.client.host) belongs to TRUSTED_PROXY_CIDRS.
- When parsing X-Forwarded-For, walk right-to-left and return the first address
  outside TRUSTED_PROXY_CIDRS (never trust the attacker-controllable leftmost hop).
- Validate every IP with ipaddress; on malformed/invalid header values, fall back
  immediately to the peer address.
- Normalize IPv6 addresses to their /64 prefix to prevent SLAAC /64 rotation bypasses.
"""
from __future__ import annotations

import ipaddress
from typing import Optional, Sequence, Tuple, Union

from fastapi import Request

from app.core import config as app_config

IPAddress = Union[ipaddress.IPv4Address, ipaddress.IPv6Address]
IPNetwork = Union[ipaddress.IPv4Network, ipaddress.IPv6Network]


def _parse_ip(raw: str) -> IPAddress:
    ip_obj = ipaddress.ip_address(raw.strip())
    if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped is not None:
        return ip_obj.ipv4_mapped
    return ip_obj


def normalize_ip(ip_obj: IPAddress) -> str:
    """Return canonical IPv4 string or IPv6 /64 prefix string."""
    if isinstance(ip_obj, ipaddress.IPv6Address):
        if ip_obj.ipv4_mapped is not None:
            return str(ip_obj.ipv4_mapped)
        return str(ipaddress.IPv6Network((ip_obj, 64), strict=False))
    return str(ip_obj)


def _compile_networks(cidrs: Sequence[str]) -> Tuple[IPNetwork, ...]:
    nets = []
    for raw_cidr in cidrs:
        cleaned = (raw_cidr or "").strip()
        if not cleaned:
            continue
        try:
            nets.append(ipaddress.ip_network(cleaned, strict=False))
        except ValueError:
            continue
    return tuple(nets)


def _is_trusted_ip(ip_obj: IPAddress, trusted_networks: Sequence[IPNetwork]) -> bool:
    return any(ip_obj in net for net in trusted_networks)


def _get_header(request: Request, name: str) -> Optional[str]:
    headers = getattr(request, "headers", None)
    if headers is None:
        return None
    val = headers.get(name)
    if val is not None:
        return val
    # Support plain dict mocks with mixed casing
    target = name.lower()
    for k, v in headers.items():
        if str(k).lower() == target:
            return v
    return None


def get_client_ip(
    request: Request,
    *,
    trusted_proxy_cidrs: Optional[Sequence[str]] = None,
    trust_cloudflare: Optional[bool] = None,
) -> str:
    """
    Extract and normalize the real client IP from `request`.

    Returns canonical IPv4 (e.g. '203.0.113.5'), IPv6 /64 prefix
    (e.g. '2001:db8:abcd:1::/64'), or 'unknown' if peer is absent/invalid.
    """
    raw_peer = request.client.host if getattr(request, "client", None) and request.client.host else ""
    try:
        peer_ip = _parse_ip(raw_peer)
    except ValueError:
        return "unknown"

    normalized_peer = normalize_ip(peer_ip)

    cidrs = app_config.TRUSTED_PROXY_CIDRS if trusted_proxy_cidrs is None else trusted_proxy_cidrs
    cf_enabled = app_config.TRUST_CLOUDFLARE if trust_cloudflare is None else trust_cloudflare

    trusted_networks = _compile_networks(cidrs)
    if not trusted_networks or not _is_trusted_ip(peer_ip, trusted_networks):
        return normalized_peer

    if cf_enabled:
        cf_header = _get_header(request, "cf-connecting-ip")
        if cf_header is not None and cf_header.strip():
            try:
                cf_ip = _parse_ip(cf_header)
                return normalize_ip(cf_ip)
            except ValueError:
                return normalized_peer

    xff_header = _get_header(request, "x-forwarded-for")
    if xff_header is not None and xff_header.strip():
        hops = [part.strip() for part in xff_header.split(",") if part.strip()]
        if not hops:
            return normalized_peer
        for raw_hop in reversed(hops):
            try:
                hop_ip = _parse_ip(raw_hop)
            except ValueError:
                return normalized_peer
            if not _is_trusted_ip(hop_ip, trusted_networks):
                return normalize_ip(hop_ip)
        return normalized_peer

    return normalized_peer
