import hashlib
import io
import json
import os
import zipfile
from unittest.mock import patch

import pytest

from src.app_update import (
    AppUpdate,
    UPDATE_LATEST_URL,
    is_allowed_api_url,
    is_allowed_download_url,
)
from src.constants import (
    GITHUB_RELEASES_LATEST_API,
    GITHUB_REPO,
    GITHUB_USER,
    OLD_APPLICATION_VERSION,
)


@pytest.fixture
def app_update():
    return AppUpdate()


def _installer_url(version: str, filename: str = None) -> str:
    name = filename or f"MTGA_Draft_Tool_V{version}.zip"
    return (
        f"https://github.com/{GITHUB_USER}/{GITHUB_REPO}/releases/download/"
        f"MTGA_Draft_Tool_V{version}/{name}"
    )


def _release_json(version: str, extra_assets=None, digest=None) -> dict:
    filename = f"MTGA_Draft_Tool_V{version}.zip"
    asset = {
        "name": filename,
        "browser_download_url": _installer_url(version, filename),
        "size": 12,
    }
    if digest:
        asset["digest"] = digest
    assets = extra_assets + [asset] if extra_assets else [asset]
    return {"assets": assets}


class _UrlResponse:
    def __init__(self, body: bytes, headers=None):
        self._body = io.BytesIO(body)
        self.headers = headers or {}

    def read(self, *args, **kwargs):
        return self._body.read(*args, **kwargs)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def test_update_latest_url_points_to_repo():
    assert GITHUB_USER == "rjroch"
    assert GITHUB_REPO == "MTGA_Draft_17Lands"
    assert UPDATE_LATEST_URL == GITHUB_RELEASES_LATEST_API
    assert is_allowed_api_url(UPDATE_LATEST_URL)
    assert "unrealities" not in UPDATE_LATEST_URL.lower()


def test_download_url_rejects_other_github_repos():
    assert not is_allowed_download_url(
        "https://github.com/unrealities/MTGA_Draft_17Lands/releases/download/"
        "MTGA_Draft_Tool_V0340/MTGA_Draft_Tool_V0340.zip"
    )
    assert not is_allowed_download_url("http://github.com/rjroch/MTGA_Draft_17Lands/x")
    assert is_allowed_download_url(_installer_url("0340"))


def test_retrieve_file_version_skips_non_installer_first_asset(app_update):
    payload = _release_json(
        "0340",
        extra_assets=[
            {
                "name": "notes.txt",
                "browser_download_url": (
                    f"https://github.com/{GITHUB_USER}/{GITHUB_REPO}/releases/download/"
                    "MTGA_Draft_Tool_V0340/notes.txt"
                ),
            }
        ],
    )
    with patch.object(app_update, "_opener") as mock_opener:
        mock_opener.open.return_value = _UrlResponse(json.dumps(payload).encode())
        version, file_location = app_update.retrieve_file_version()

    assert version == "0340"
    assert file_location == payload["assets"][1]["browser_download_url"]
    assert "notes.txt" not in file_location


def test_retrieve_file_version_rejects_wrong_asset_name(app_update):
    payload = {
        "assets": [
            {
                "name": "evil.exe",
                "browser_download_url": _installer_url("9999", "evil.exe"),
            }
        ]
    }
    with patch.object(app_update, "_opener") as mock_opener:
        mock_opener.open.return_value = _UrlResponse(json.dumps(payload).encode())
        version, file_location = app_update.retrieve_file_version()

    assert version == ""
    assert file_location == ""


def test_retrieve_file_version_stores_digest(app_update):
    digest_hex = "a" * 64
    payload = _release_json("0340", digest=f"sha256:{digest_hex}")
    with patch.object(app_update, "_opener") as mock_opener:
        mock_opener.open.return_value = _UrlResponse(json.dumps(payload).encode())
        app_update.retrieve_file_version()

    assert app_update.expected_sha256 == digest_hex


def test_retrieve_file_version_latest_success(app_update):
    payload = _release_json("0340")
    with patch.object(app_update, "_opener") as mock_opener:
        mock_opener.open.return_value = _UrlResponse(json.dumps(payload).encode())
        version, file_location = app_update.retrieve_file_version()

    assert version == "0340"
    assert file_location == payload["assets"][0]["browser_download_url"]
    assert GITHUB_USER in file_location


def test_retrieve_file_version_old_success(app_update):
    payload = _release_json(OLD_APPLICATION_VERSION)
    with patch.object(app_update, "_opener") as mock_opener:
        mock_opener.open.return_value = _UrlResponse(json.dumps(payload).encode())
        version, _file_location = app_update.retrieve_file_version(UPDATE_LATEST_URL)

    assert version == OLD_APPLICATION_VERSION


def test_retrieve_file_version_failure(app_update):
    version, file_location = app_update.retrieve_file_version("http://invalid_location")
    assert version == ""
    assert file_location == ""


def _zip_bytes() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("MTGA_Draft_Tool_Setup.exe", b"placeholder")
    return buffer.getvalue()


def test_download_file_zip_success(app_update):
    payload = _zip_bytes()
    output_filename = "test_file.exe"
    with patch.object(app_update, "_opener") as mock_opener:
        mock_opener.open.return_value = _UrlResponse(payload)
        output_location = app_update.download_file(
            _installer_url("0337"),
            output_filename,
        )
    assert isinstance(output_location, str) and os.path.exists(output_location)
    os.remove(output_location)


def test_download_file_rejects_digest_mismatch(app_update):
    app_update.expected_sha256 = "0" * 64
    with patch.object(app_update, "_opener") as mock_opener:
        mock_opener.open.return_value = _UrlResponse(_zip_bytes())
        output_location = app_update.download_file(_installer_url("0340"), "test_file.exe")
    assert output_location == ""


def test_download_file_accepts_matching_digest(app_update):
    payload = _zip_bytes()
    app_update.expected_sha256 = hashlib.sha256(payload).hexdigest()
    output_filename = "test_digest.exe"
    with patch.object(app_update, "_opener") as mock_opener:
        mock_opener.open.return_value = _UrlResponse(payload)
        output_location = app_update.download_file(
            _installer_url("0340"),
            output_filename,
        )
    assert isinstance(output_location, str) and os.path.exists(output_location)
    os.remove(output_location)


def test_download_file_failure(app_update):
    output_location = app_update.download_file("http://invalid_url", "test_file.exe")
    assert output_location == ""
