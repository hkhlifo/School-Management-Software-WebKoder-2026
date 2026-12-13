from types import SimpleNamespace

from app.core import config as app_config
from app.core.client_ip import get_client_ip


def _make_request(peer_host: str | None, headers: dict[str, str] | None = None):
    client = SimpleNamespace(host=peer_host) if peer_host is not None else None
    return SimpleNamespace(client=client, headers=headers or {})


def test_default_settings_include_cloudflare_cidrs():
    assert isinstance(app_config.TRUST_CLOUDFLARE, bool)
    assert isinstance(app_config.TRUSTED_PROXY_CIDRS, list)
    assert "173.245.48.0/20" in app_config.CLOUDFLARE_IP_CIDRS
    assert "2400:cb00::/32" in app_config.CLOUDFLARE_IP_CIDRS


def test_spoofed_headers_from_untrusted_peer_are_ignored():
    req = _make_request(
        "198.51.100.77",
        {
            "CF-Connecting-IP": "203.0.113.10",
            "X-Forwarded-For": "203.0.113.10, 198.51.100.1",
        },
    )
    assert get_client_ip(req) == "198.51.100.77"


def test_valid_cloudflare_header_from_trusted_peer_is_honored():
    # Immediate peer is within Cloudflare's published range 173.245.48.0/20
    req = _make_request(
        "173.245.48.10",
        {
            "CF-Connecting-IP": "203.0.113.45",
            "X-Forwarded-For": "198.51.100.99, 203.0.113.45",
        },
    )
    assert get_client_ip(req) == "203.0.113.45"

    # Trusted Cloudflare IPv6 edge peer
    req_v6_peer = _make_request(
        "2400:cb00::1234",
        {"CF-Connecting-IP": "198.51.100.88"},
    )
    assert get_client_ip(req_v6_peer) == "198.51.100.88"


def test_trust_cloudflare_false_ignores_cf_header_and_uses_xff():
    req = _make_request(
        "10.0.0.1",
        {
            "CF-Connecting-IP": "203.0.113.99",
            "X-Forwarded-For": "198.51.100.12, 10.0.0.2",
        },
    )
    assert (
        get_client_ip(
            req,
            trusted_proxy_cidrs=["10.0.0.0/8"],
            trust_cloudflare=False,
        )
        == "198.51.100.12"
    )


def test_chained_xff_walks_right_to_left_and_ignores_spoofed_leftmost():
    req = _make_request(
        "10.0.0.1",
        {
            # Client spoofed 1.1.1.1 on the left; real client is 198.51.100.22;
            # 10.0.0.5 and 173.245.48.5 are trusted proxy hops on the right.
            "X-Forwarded-For": "1.1.1.1, 198.51.100.22, 10.0.0.5, 173.245.48.5",
        },
    )
    ip = get_client_ip(
        req,
        trusted_proxy_cidrs=["10.0.0.0/8", "173.245.48.0/20"],
        trust_cloudflare=True,
    )
    assert ip == "198.51.100.22"


def test_chained_xff_with_garbage_leftmost_still_picks_valid_rightmost_untrusted_hop():
    req = _make_request(
        "10.0.0.1",
        {
            "X-Forwarded-For": "spoofed-junk, 203.0.113.9, 10.0.0.2",
        },
    )
    assert (
        get_client_ip(req, trusted_proxy_cidrs=["10.0.0.0/8"], trust_cloudflare=False)
        == "203.0.113.9"
    )


def test_malformed_headers_fall_back_to_peer_address():
    # Malformed CF-Connecting-IP from a trusted peer
    req_bad_cf = _make_request(
        "173.245.48.10",
        {"CF-Connecting-IP": "not-an-ip"},
    )
    assert get_client_ip(req_bad_cf) == "173.245.48.10"

    # Malformed rightmost XFF entry must not trust attacker-supplied leftmost IP
    req_bad_xff = _make_request(
        "173.245.48.10",
        {"X-Forwarded-For": "203.0.113.5, 999.999.999.999"},
    )
    assert get_client_ip(req_bad_xff) == "173.245.48.10"

    # Port-suffixed IP is invalid for ipaddress and falls back to peer
    req_port = _make_request(
        "173.245.48.10",
        {"CF-Connecting-IP": "203.0.113.5:443"},
    )
    assert get_client_ip(req_port) == "173.245.48.10"

    # Missing or malformed peer
    assert get_client_ip(_make_request(None)) == "unknown"
    assert get_client_ip(_make_request("invalid-peer")) == "unknown"


def test_ipv6_normalized_to_64_prefix():
    # Direct IPv6 peer (untrusted)
    req_direct = _make_request("2001:0db8:85a3:0042:1000:8a2e:0370:7334")
    assert get_client_ip(req_direct) == "2001:db8:85a3:42::/64"

    # Different host bits in same /64 from CF-Connecting-IP produce identical normalized key
    req_cf_1 = _make_request(
        "173.245.48.10",
        {"CF-Connecting-IP": "2001:db8:85a3:42::1"},
    )
    req_cf_2 = _make_request(
        "173.245.48.10",
        {"CF-Connecting-IP": "2001:db8:85a3:42:ffff:ffff:ffff:ffff"},
    )
    assert get_client_ip(req_cf_1) == "2001:db8:85a3:42::/64"
    assert get_client_ip(req_cf_2) == "2001:db8:85a3:42::/64"

    # IPv4-mapped IPv6 peer unwraps cleanly to IPv4 instead of collapsing into ::/64
    req_mapped = _make_request("::ffff:203.0.113.5")
    assert get_client_ip(req_mapped) == "203.0.113.5"
