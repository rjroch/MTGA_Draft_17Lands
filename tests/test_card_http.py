from unittest.mock import MagicMock, patch

import pytest

from src.card_http import (
    CARD_IMAGE_HOSTS,
    LANDS_API_HOSTS,
    RedirectDisallowed,
    fetch_bytes,
    is_allowed_card_image_url,
    is_allowed_scryfall_sets_url,
    is_allowed_url,
    parse_17lands_tier_id,
)


def test_card_image_allowlist():
    assert is_allowed_card_image_url(
        "https://cards.scryfall.io/large/front/a/b/abc.jpg"
    )
    assert is_allowed_card_image_url(
        "https://www.17lands.com/static/images/cards/s_123.jpg"
    )
    assert is_allowed_card_image_url("https://c1.scryfall.com/file/card.jpg")
    assert not is_allowed_card_image_url("http://cards.scryfall.io/large/front/a.jpg")
    assert not is_allowed_card_image_url("https://evil.example/card.jpg")
    assert not is_allowed_card_image_url("https://127.0.0.1/card.jpg")
    assert not is_allowed_card_image_url(
        "https://www.17lands.com/not-images/cards/s_123.jpg"
    )


def test_scryfall_pagination_allowlist():
    assert is_allowed_scryfall_sets_url("https://api.scryfall.com/sets")
    assert is_allowed_scryfall_sets_url("https://api.scryfall.com/sets?page=2")
    assert not is_allowed_scryfall_sets_url("https://api.scryfall.com/cards")
    assert not is_allowed_scryfall_sets_url("https://evil.example/sets")


def test_tier_id_parser():
    code = parse_17lands_tier_id(
        "https://www.17lands.com/tier_list/58d9427911c74212841c04e223556395"
    )
    assert code == "58d9427911c74212841c04e223556395"
    with pytest.raises(ValueError):
        parse_17lands_tier_id("https://www.17lands.com/tier_list/../admin")
    with pytest.raises(ValueError):
        parse_17lands_tier_id("https://evil.example/tier_list/58d9427911c74212841c04e223556395")


def test_fetch_bytes_refuses_redirects():
    response = MagicMock()
    response.status_code = 302
    response.headers = {"Location": "http://127.0.0.1/secret"}
    response.iter_content.return_value = []
    with patch("src.card_http.requests.get", return_value=response):
        with pytest.raises(RedirectDisallowed):
            fetch_bytes(
                "https://www.17lands.com/api/card_data",
                allowed_hosts=LANDS_API_HOSTS,
            )


def test_fetch_bytes_refuses_non_allowlisted_url():
    with pytest.raises(ValueError, match="not allowlisted"):
        fetch_bytes("http://127.0.0.1/x", allowed_hosts=CARD_IMAGE_HOSTS)


def test_is_allowed_url_rejects_credentials_and_ports():
    assert not is_allowed_url(
        "https://user:pass@www.17lands.com/api/card_data", LANDS_API_HOSTS
    )
    assert not is_allowed_url("https://www.17lands.com:8443/api/card_data", LANDS_API_HOSTS)
    assert is_allowed_url("https://www.17lands.com/api/card_data", LANDS_API_HOSTS)
