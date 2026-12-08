"""URL parsing and safe URL validation for source discovery."""

from __future__ import annotations

import ipaddress
import re
import socket

import urllib.parse


_PIN_ID = re.compile(r"/pin/(\d+)(?:/|$)", re.IGNORECASE)


class SourceUrlError(ValueError):
    """Raised when an input or download URL is not safe or supported."""


def parse_pinterest_pin_id(value: str) -> str | None:
    """Extract a numeric Pin ID from a canonical Pinterest URL."""
    parsed = urllib.parse.urllib.parse.urlparse(value.strip())
    host = (parsed.hostname or "").lower()
    if parsed.scheme not in {"http", "https"} or not (
        host == "pinterest.com" or host.endswith(".pinterest.com")
    ):
        return None
    match = _PIN_ID.search(parsed.path)
    return match.group(1) if match else None


def normalize_https_url(value: str) -> str:
    """Validate an absolute HTTP(S) URL before it is passed to a provider."""
    candidate = value.strip()
    parsed = urllib.parse.urlparse(candidate)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise SourceUrlError("Only absolute HTTP or HTTPS URLs are supported.")
    if parsed.username or parsed.password:
        raise SourceUrlError("URLs containing embedded credentials are not allowed.")
    return candidate


def assert_public_url(value: str) -> str:
    """Reject local/private network destinations to reduce SSRF risk."""
    candidate = normalize_https_url(value)
    parsed = urllib.parse.urlparse(candidate)
    host = parsed.hostname or ""
    if host.lower() == "localhost" or host.lower().endswith(".localhost"):
        raise SourceUrlError("Localhost URLs cannot be downloaded.")
    try:
        addresses = {ipaddress.ip_address(host)}
    except ValueError:
        try:
            addresses = {
                ipaddress.ip_address(item[4][0])
                for item in socket.getaddrinfo(host, parsed.port or 443, type=socket.SOCK_STREAM)
            }
        except OSError as exc:
            raise SourceUrlError(f"Could not resolve download host: {host}") from exc
    if not addresses or any(
        address.is_private or address.is_loopback or address.is_link_local
        or address.is_reserved or address.is_multicast or address.is_unspecified
        for address in addresses
    ):
        raise SourceUrlError("Private or non-public network destinations are not allowed.")
    return candidate


def pinterest_original_variant(value: str) -> str | None:
    """Try Pinterest's original-size CDN path without changing the image identity."""
    candidate = normalize_https_url(value)
    parsed = urllib.parse.urlparse(candidate)
    if (parsed.hostname or "").lower() != "i.pinimg.com":
        return None
    match = re.match(r"^/(?:\d+x|\d+x\d+|736x|474x|236x)/(.+)$", parsed.path)
    if not match:
        return None
    return parsed._replace(path=f"/originals/{match.group(1)}").geturl()


def media_type_from_url(value: str) -> str:
    suffix = urllib.parse.urlparse(value).path.rsplit(".", 1)[-1].lower() if "." in urllib.parse.urlparse(value).path else ""
    if suffix in {"jpg", "jpeg", "png", "webp", "bmp", "tif", "tiff"}:
        return "image"
    if suffix == "gif":
        return "gif"
    if suffix in {"mp4", "mov", "m4v", "webm", "mkv", "avi", "m3u8"}:
        return "video"
    return "unknown"
