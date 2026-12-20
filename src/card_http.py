"""HTTPS fetches for card data: allowlisted hosts, no redirects."""

from __future__ import annotations

import ipaddress
import json
import re
from typing import Any, FrozenSet, Optional
from urllib.parse import urlparse

import requests

from src.constants import APPLICATION_VERSION

REQUEST_TIMEOUT_SEC = 30
MAX_JSON_BYTES = 20 * 1024 * 1024
MAX_IMAGE_BYTES = 5 * 1024 * 1024
MAX_IMAGE_PIXELS = 20_000_000

LANDS_API_HOSTS = frozenset({"www.17lands.com", "17lands.com"})
SCRYFALL_API_HOSTS = frozenset({"api.scryfall.com"})
SCRYFALL_IMAGE_HOSTS = frozenset(
    {
        "cards.scryfall.io",
        "c1.scryfall.com",
        "c2.scryfall.com",
        "c3.scryfall.com",
        "c4.scryfall.com",
    }
)
CARD_IMAGE_HOSTS = LANDS_API_HOSTS | SCRYFALL_IMAGE_HOSTS
CARD_API_HOSTS = LANDS_API_HOSTS | SCRYFALL_API_HOSTS

SCRYFALL_SETS_URL = "https://api.scryfall.com/sets"
LANDS_FILTERS_URL = "https://www.17lands.com/data/filters"
LANDS_TIER_PAGE_PREFIX = "https://www.17lands.com/tier_list/"
TIER_ID_RE = re.compile(r"^[0-9a-fA-F]{32}$")

REQUEST_HEADERS = {
    "User-Agent": f"MTGA_Draft_17Lands/{APPLICATION_VERSION}",
    "Accept": "application/json",
}
IMAGE_REQUEST_HEADERS = {
    "User-Agent": f"MTGA_Draft_17Lands/{APPLICATION_VERSION}",
    "Accept": "image/*,*/*;q=0.8",
}


class RedirectDisallowed(ValueError):
    """Raised when a card-data fetch would follow a redirect."""


def is_allowed_url(url: str, allowed_hosts: FrozenSet[str]) -> bool:
    parsed = urlparse(url)
    if parsed.scheme != "https":
        return False
    if parsed.username or parsed.password:
        return False
    host = (parsed.hostname or "").lower()
    if not host or host not in allowed_hosts:
        return False
    try:
        ipaddress.ip_address(host)
        return False
    except ValueError:
        pass
    if parsed.port not in (None, 443):
        return False
    return True


def is_allowed_card_image_url(url: str) -> bool:
    if not is_allowed_url(url, CARD_IMAGE_HOSTS):
        return False
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    path = parsed.path or ""
    if host in LANDS_API_HOSTS:
        return path.startswith("/static/images/")
    return bool(path)


def is_allowed_scryfall_sets_url(url: str) -> bool:
    if not is_allowed_url(url, SCRYFALL_API_HOSTS):
        return False
    path = urlparse(url).path or ""
    return path == "/sets" or path.startswith("/sets/")


def parse_17lands_tier_id(url: str) -> str:
    if not url.startswith(LANDS_TIER_PAGE_PREFIX):
        raise ValueError("Tier list URL must be a 17Lands tier_list link")
    code = url.rstrip("/").split("/")[-1]
    if not TIER_ID_RE.fullmatch(code):
        raise ValueError("Tier list URL must end with a 32-character id")
    return code


def fetch_json(
    url: str,
    allowed_hosts: FrozenSet[str],
    timeout: int = REQUEST_TIMEOUT_SEC,
    max_bytes: int = MAX_JSON_BYTES,
) -> Any:
    payload = fetch_bytes(
        url,
        allowed_hosts=allowed_hosts,
        timeout=timeout,
        max_bytes=max_bytes,
        headers=REQUEST_HEADERS,
    )
    return json.loads(payload)


def fetch_image_bytes(
    url: str,
    timeout: int = 10,
    max_bytes: int = MAX_IMAGE_BYTES,
) -> bytes:
    if not is_allowed_card_image_url(url):
        raise ValueError(f"Card image URL is not allowlisted: {url}")
    return fetch_bytes(
        url,
        allowed_hosts=CARD_IMAGE_HOSTS,
        timeout=timeout,
        max_bytes=max_bytes,
        headers=IMAGE_REQUEST_HEADERS,
    )


def fetch_bytes(
    url: str,
    allowed_hosts: FrozenSet[str],
    timeout: int = REQUEST_TIMEOUT_SEC,
    max_bytes: int = MAX_JSON_BYTES,
    headers: Optional[dict] = None,
) -> bytes:
    if not is_allowed_url(url, allowed_hosts):
        raise ValueError(f"URL is not allowlisted: {url}")
    response = requests.get(
        url,
        timeout=timeout,
        headers=headers or REQUEST_HEADERS,
        allow_redirects=False,
        stream=True,
    )
    try:
        if 300 <= response.status_code < 400:
            raise RedirectDisallowed(f"Refusing HTTP redirect from {url}")
        response.raise_for_status()
        content_length = response.headers.get("Content-Length")
        if content_length:
            try:
                if int(content_length) > max_bytes:
                    raise ValueError("Response is larger than the allowed size")
            except ValueError as error:
                if "allowed size" in str(error):
                    raise
        chunks = []
        total = 0
        for chunk in response.iter_content(64 * 1024):
            if not chunk:
                continue
            total += len(chunk)
            if total > max_bytes:
                raise ValueError("Response is larger than the allowed size")
            chunks.append(chunk)
        return b"".join(chunks)
    finally:
        response.close()
