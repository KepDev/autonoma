"""Navigation safety: the agent drives a real browser on user-supplied prompts, so
it must never be steerable into the host's internal network or cloud metadata.

Policy (env-configurable):
  * only http/https URLs
  * link-local / cloud-metadata addresses (169.254.0.0/16, fe80::/10) are ALWAYS blocked
  * private/loopback ranges are allowed unless ALLOW_PRIVATE_NETWORK=false
    (default true: self-hosted QA usually targets localhost/staging)
  * if ALLOWED_DOMAINS is set (comma list), only those hosts and their subdomains pass
"""
from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlparse

from autonoma.config import config


class BlockedURL(Exception):
    pass


def _host_allowed(host: str) -> bool:
    allowed = config.allowed_domains
    if not allowed:
        return True
    return any(host == d or host.endswith("." + d) for d in allowed)


def _addresses(host: str) -> list:
    try:
        return [ipaddress.ip_address(host)]
    except ValueError:
        pass
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror:
        return []  # unresolvable: let the browser report the navigation error
    return [ipaddress.ip_address(i[4][0].split("%")[0]) for i in infos]


def check_url(url: str) -> None:
    """Raise BlockedURL if the agent must not navigate to `url`."""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise BlockedURL(f"blocked scheme {parsed.scheme!r}: only http/https allowed")
    host = (parsed.hostname or "").lower()
    if not host:
        raise BlockedURL("blocked: URL has no host")
    if not _host_allowed(host):
        raise BlockedURL(f"blocked: {host} is not in ALLOWED_DOMAINS")
    for ip in _addresses(host):
        if ip.is_link_local:
            raise BlockedURL(f"blocked: {host} resolves to link-local/metadata address {ip}")
        if not config.allow_private_network and (ip.is_private or ip.is_loopback or ip.is_reserved):
            raise BlockedURL(f"blocked: {host} resolves to private address {ip}")
