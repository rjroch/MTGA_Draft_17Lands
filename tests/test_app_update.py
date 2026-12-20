import io
import json
import os
import zipfile
from unittest.mock import patch

import pytest

from src.app_update import AppUpdate, UPDATE_LATEST_URL
from src.constants import (
    GITHUB_RELEASES_LATEST_API,
    GITHUB_REPO,
    GITHUB_USER,
    OLD_APPLICATION_VERSION,
)


@pytest.fixture
def app_update():
    return AppUpdate()


def _release_json(version: str) -> dict:
    filename = f"MTGA_Draft_Tool_V{version}.zip"
    return {
        "assets": [
            {
                "name": filename,
                "browser_download_url": (
                    f"https://github.com/{GITHUB_USER}/{GITHUB_REPO}/releases/download/"
                    f"MTGA_Draft_Tool_V{version}/{filename}"
                ),
            }
        ]
    }


class _UrlResponse:
    def __init__(self, body: bytes):
        self._body = io.BytesIO(body)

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
    assert GITHUB_USER in UPDATE_LATEST_URL
    assert "unrealities" not in UPDATE_LATEST_URL.lower()


@patch("src.app_update.urllib.request.urlopen")
def test_retrieve_file_version_latest_success(mock_urlopen, app_update):
    payload = _release_json("0338")
    mock_urlopen.return_value = _UrlResponse(json.dumps(payload).encode())

    version, file_location = app_update.retrieve_file_version()

    assert version == "0338"
    assert file_location == payload["assets"][0]["browser_download_url"]
    assert GITHUB_USER in file_location
    assert mock_urlopen.call_args[0][0] == UPDATE_LATEST_URL


@patch("src.app_update.urllib.request.urlopen")
def test_retrieve_file_version_old_success(mock_urlopen, app_update):
    payload = _release_json(OLD_APPLICATION_VERSION)
    mock_urlopen.return_value = _UrlResponse(json.dumps(payload).encode())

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


@patch("src.app_update.urllib.request.urlopen")
def test_download_file_zip_success(mock_urlopen, app_update):
    mock_urlopen.return_value = _UrlResponse(_zip_bytes())
    output_filename = "test_file.exe"
    output_location = app_update.download_file(
        (
            f"https://github.com/{GITHUB_USER}/{GITHUB_REPO}/releases/download/"
            "MTGA_Draft_Tool_V0337/MTGA_Draft_Tool_V0337.zip"
        ),
        output_filename,
    )
    assert isinstance(output_location, str) and os.path.exists(output_location)
    os.remove(output_location)


def test_download_file_failure(app_update):
    output_location = app_update.download_file("http://invalid_url", "test_file.exe")
    assert output_location == ""
