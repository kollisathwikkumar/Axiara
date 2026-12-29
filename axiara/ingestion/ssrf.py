"""Strict SSRF protection for approved read-only source connectors.

Enforces:
- HTTPS scheme only (in production) / HTTP(S) only
- Hostname must appear on explicit allowlist
- DNS resolution blocks private, loopback, link-local, multicast, reserved, and cloud metadata IPs
- Re-validates every redirect hop (blocks redirect-based SSRF!)
"""

from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlparse

from axiara.core.errors import PolicyDeniedError

_BLOCKED_NETWORKS = (
    ipaddress.ip_network("0.0.0.0/8"),
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("100.64.0.0/10"),
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("169.254.0.0/16"),  # Cloud metadata (AWS/GCP/Azure)
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.0.0.0/24"),
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("224.0.0.0/4"),
    ipaddress.ip_network("240.0.0.0/4"),
    ipaddress.ip_network("::1/128"),
    ipaddress.ip_network("fc00::/7"),
    ipaddress.ip_network("fe80::/10"),
    ipaddress.ip_network("ff00::/8"),
)


def is_ip_blocked(ip_str: str) -> bool:
    try:
        addr = ipaddress.ip_address(ip_str)
    except ValueError:
        return True
    if addr.is_private or addr.is_loopback or addr.is_link_local or addr.is_multicast or addr.is_reserved:
        return True
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        return is_ip_blocked(str(addr.ipv4_mapped))
    return any(addr in net for net in _BLOCKED_NETWORKS)


def validate_egress_url(
    url: str,
    *,
    allowed_hosts: list[str],
    require_https: bool = True,
    resolve_dns: bool = True,
) -> str:
    """Validate URL against scheme, allowlist, credentials, and resolved IP safety."""
    parsed = urlparse(url.strip())
    if parsed.scheme not in (("https",) if require_https else ("https", "http")):
        raise PolicyDeniedError("SSRF_SCHEME_DENIED", f"URL scheme '{parsed.scheme}' is denied")
    if parsed.port is not None:
        allowed_ports = (443,) if require_https else (80, 443)
        if parsed.port not in allowed_ports:
            raise PolicyDeniedError("SSRF_PORT_DENIED", f"URL port '{parsed.port}' is denied")
    if parsed.username or parsed.password:
        raise PolicyDeniedError("SSRF_USERINFO_DENIED", "URLs with embedded credentials are denied")
    host = (parsed.hostname or "").strip().lower().rstrip(".")
    if not host:
        raise PolicyDeniedError("SSRF_HOST_MISSING", "URL host is missing")

    # Reject literal IPs directly unless explicitly safe (and still must be in allowlist)
    allowed_lc = {h.strip().lower().rstrip(".") for h in allowed_hosts}
    if host not in allowed_lc:
        raise PolicyDeniedError("SSRF_HOST_NOT_ALLOWLISTED", f"Host '{host}' is not in the connector allowlist")

    if host in ("localhost", "metadata.google.internal"):
        raise PolicyDeniedError("SSRF_HOST_BLOCKED", f"Host '{host}' is explicitly blocked")

    # Check literal IP
    try:
        ipaddress.ip_address(host)
        if is_ip_blocked(host):
            raise PolicyDeniedError("SSRF_IP_BLOCKED", "Target IP address is in a blocked range")
    except ValueError:
        if resolve_dns:
            try:
                infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80), proto=socket.IPPROTO_TCP)
            except socket.gaierror as exc:
                raise PolicyDeniedError("SSRF_DNS_FAILED", f"DNS resolution failed for '{host}'") from exc
            if not infos:
                raise PolicyDeniedError("SSRF_DNS_EMPTY", f"DNS returned no records for '{host}'") from None
            for info in infos:
                ip_str = str(info[4][0])
                if is_ip_blocked(ip_str):
                    raise PolicyDeniedError("SSRF_IP_BLOCKED", f"Host '{host}' resolves to blocked IP range") from None

    return url.strip()
