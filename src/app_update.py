import hashlib
import json
import os
import re
import ssl
import urllib.error
import urllib.request
import zipfile
from typing import Optional, Tuple
from urllib.parse import urlparse

from src.constants import GITHUB_RELEASES_LATEST_API, GITHUB_REPO, GITHUB_USER
from src.logger import create_logger

logger = create_logger()

DOWNLOADS_FOLDER = os.path.join(os.getcwd(), "Downloads")

UPDATE_LATEST_URL = GITHUB_RELEASES_LATEST_API
UPDATE_FILENAME = "MTGA_Draft_Tool_Setup.exe"
REQUEST_TIMEOUT_SEC = 30
MAX_DOWNLOAD_BYTES = 200 * 1024 * 1024
INSTALLER_ASSET_RE = re.compile(
    r"^MTGA_Draft_Tool_V(\d+)\.(zip|exe)$",
    re.IGNORECASE,
)
ALLOWED_DOWNLOAD_HOSTS = {
    "github.com",
    "objects.githubusercontent.com",
    "release-assets.githubusercontent.com",
    "github-releases.githubusercontent.com",
}

if not os.path.exists(DOWNLOADS_FOLDER):
    os.makedirs(DOWNLOADS_FOLDER)


def _hostname(url: str) -> str:
    return (urlparse(url).hostname or "").lower()


def is_allowed_api_url(url: str) -> bool:
    parsed = urlparse(url)
    if parsed.scheme != "https":
        return False
    if _hostname(url) != "api.github.com":
        return False
    expected_prefix = f"/repos/{GITHUB_USER}/{GITHUB_REPO}/releases"
    return parsed.path.startswith(expected_prefix)


def is_allowed_download_url(url: str) -> bool:
    parsed = urlparse(url)
    if parsed.scheme != "https":
        return False
    host = _hostname(url)
    if host == "github.com":
        expected_prefix = f"/{GITHUB_USER}/{GITHUB_REPO}/releases/download/"
        return parsed.path.startswith(expected_prefix)
    if host in ALLOWED_DOWNLOAD_HOSTS or host.endswith(".githubusercontent.com"):
        return True
    return False


def parse_sha256_digest(digest: Optional[str]) -> str:
    if not digest:
        return ""
    value = digest.strip().lower()
    if value.startswith("sha256:"):
        value = value[7:]
    if re.fullmatch(r"[0-9a-f]{64}", value):
        return value
    return ""


class _HostPinnedRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not (is_allowed_api_url(newurl) or is_allowed_download_url(newurl)):
            raise urllib.error.HTTPError(
                newurl, 403, "Refusing redirect off GitHub", headers, fp
            )
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class AppUpdate:
    def __init__(self):
        self.version: str = ""
        self.file_location: str = ""
        self.expected_sha256: str = ""
        self.context: ssl.SSLContext = ssl.SSLContext(protocol=ssl.PROTOCOL_TLS_CLIENT)
        self.context.load_default_certs()
        https_handler = urllib.request.HTTPSHandler(context=self.context)
        self._opener = urllib.request.build_opener(
            https_handler, _HostPinnedRedirectHandler()
        )

    def retrieve_file_version(
        self, search_location: str = UPDATE_LATEST_URL
    ) -> Tuple[str, str]:
        """Retrieve the file version"""
        self.version = ""
        self.file_location = ""
        self.expected_sha256 = ""
        try:
            if not is_allowed_api_url(search_location):
                raise ValueError(f"Update API URL is not allowed: {search_location}")
            url_data = self._opener.open(
                search_location, timeout=REQUEST_TIMEOUT_SEC
            ).read()
            url_json = json.loads(url_data)
            self.__process_file_version(url_json)
        except Exception as error:
            logger.error(error)
        return self.version, self.file_location

    def download_file(
        self, input_url: str, output_filename: str = UPDATE_FILENAME
    ) -> str:
        """Download a file from Github"""
        output_location: str = ""
        try:
            if not is_allowed_download_url(input_url):
                raise ValueError(f"Update download URL is not allowed: {input_url}")

            payload = self._download_bytes(input_url)
            self._verify_sha256(payload)

            input_filename = os.path.basename(urlparse(input_url).path)
            if not input_filename:
                input_filename = "update.bin"
            temp_input_location = os.path.join(DOWNLOADS_FOLDER, input_filename)
            temp_output_location = os.path.join(DOWNLOADS_FOLDER, output_filename)

            with open(temp_input_location, "wb") as file:
                file.write(payload)

            if zipfile.is_zipfile(temp_input_location):
                self._extract_installer_zip(temp_input_location, output_filename)
            else:
                os.replace(temp_input_location, temp_output_location)

            if os.path.exists(temp_output_location):
                output_location = temp_output_location
        except Exception as error:
            logger.error(error)

        return output_location

    def _download_bytes(self, url: str) -> bytes:
        with self._opener.open(url, timeout=REQUEST_TIMEOUT_SEC) as response:
            content_length = response.headers.get("Content-Length")
            if content_length:
                try:
                    length = int(content_length)
                except ValueError:
                    length = 0
                if length > MAX_DOWNLOAD_BYTES:
                    raise ValueError("Update file is larger than the allowed size")
            chunks = []
            total = 0
            while True:
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                total += len(chunk)
                if total > MAX_DOWNLOAD_BYTES:
                    raise ValueError("Update file is larger than the allowed size")
                chunks.append(chunk)
            return b"".join(chunks)

    def _verify_sha256(self, payload: bytes) -> None:
        if not self.expected_sha256:
            logger.warning("GitHub release asset did not include a SHA-256 digest")
            return
        actual = hashlib.sha256(payload).hexdigest()
        if actual != self.expected_sha256:
            raise ValueError("Update file SHA-256 does not match the GitHub digest")

    def _extract_installer_zip(self, zip_path: str, output_filename: str) -> None:
        with zipfile.ZipFile(zip_path, "r") as zip_ref:
            members = [
                info
                for info in zip_ref.infolist()
                if not info.is_dir() and info.filename.lower().endswith(".exe")
            ]
            if not members:
                raise ValueError("Update zip does not contain an installer executable")
            member = members[0]
            if member.file_size > MAX_DOWNLOAD_BYTES:
                raise ValueError("Update installer is larger than the allowed size")
            member.filename = os.path.basename(output_filename)
            zip_ref.extract(member, DOWNLOADS_FOLDER)

    def __process_file_version(self, release: dict) -> None:
        try:
            version, asset = self._select_installer_asset(release)
            download_url = asset.get("browser_download_url") or ""
            if not is_allowed_download_url(download_url):
                raise ValueError(f"Update download URL is not allowed: {download_url}")
            size = asset.get("size") or 0
            if size and int(size) > MAX_DOWNLOAD_BYTES:
                raise ValueError("Update file is larger than the allowed size")
            self.version = version
            self.file_location = download_url
            self.expected_sha256 = parse_sha256_digest(asset.get("digest"))
        except Exception as error:
            logger.error(error)
            self.version = ""
            self.file_location = ""
            self.expected_sha256 = ""

    def _select_installer_asset(self, release: dict) -> Tuple[str, dict]:
        assets = release.get("assets") or []
        matches = []
        for asset in assets:
            name = asset.get("name") or ""
            match = INSTALLER_ASSET_RE.match(name)
            if not match:
                continue
            matches.append((match.group(1), asset))
        if not matches:
            raise ValueError("GitHub release has no MTGA_Draft_Tool_V*.zip/exe asset")

        def rank(item: Tuple[str, dict]) -> Tuple[int, str]:
            name = (item[1].get("name") or "").lower()
            return (0 if name.endswith(".zip") else 1, name)

        matches.sort(key=rank)
        return matches[0]
