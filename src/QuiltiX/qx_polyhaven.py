import hashlib
import json
import logging
import os
import re
import time
from pathlib import Path, PurePosixPath
from urllib.parse import unquote, urlparse
from urllib.request import Request, urlopen
from xml.etree import ElementTree as ET

logger = logging.getLogger(__name__)

API_ROOT = "https://api.polyhaven.com"
USER_AGENT = "QuiltiX/0.8 (https://github.com/PrismPipeline/QuiltiX)"
CACHE_AGE = 24 * 60 * 60
ALLOWED_HOSTS = {"api.polyhaven.com", "cdn.polyhaven.com", "dl.polyhaven.org"}
_IDENTIFIER = re.compile(r"^[A-Za-z0-9_-]+$")


class DownloadCancelled(Exception):
    pass


def _request(url):
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.hostname not in ALLOWED_HOSTS or parsed.username or parsed.password:
        raise ValueError(f"Unexpected Poly Haven URL: {url}")
    return Request(url, headers={"User-Agent": USER_AGENT})


def _check_response(response):
    final_url = urlparse(response.geturl())
    if final_url.scheme != "https" or final_url.hostname not in ALLOWED_HOSTS:
        raise ValueError(f"Unexpected Poly Haven redirect: {response.geturl()}")


def _read_url(url, cancelled=lambda: False):
    if cancelled():
        raise DownloadCancelled()
    try:
        with urlopen(_request(url), timeout=30) as response:
            _check_response(response)
            chunks = []
            while True:
                if cancelled():
                    raise DownloadCancelled()
                chunk = response.read(256 * 1024)
                if not chunk:
                    return b"".join(chunks)
                chunks.append(chunk)
    except OSError as error:
        raise OSError(f"Could not download {url}: {error}") from error


def _write_atomic(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".part")
    try:
        temporary.write_bytes(data)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _safe_path(base, value):
    path = PurePosixPath(value)
    if not value or path.is_absolute() or any(part in ("..", ".") for part in path.parts) or "\\" in value or ":" in value:
        raise ValueError(f"Invalid Poly Haven asset path: {value}")
    result = base.joinpath(*path.parts)
    if not result.resolve().is_relative_to(base.resolve()):
        raise ValueError(f"Invalid Poly Haven asset path: {value}")
    return result


def _valid_download(path, entry, cancelled=lambda: False):
    if "size" in entry and path.stat().st_size != entry["size"]:
        return False
    expected = entry.get("md5")
    if not expected:
        return True
    digest = hashlib.md5(usedforsecurity=False)
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(256 * 1024), b""):
            if cancelled():
                raise DownloadCancelled()
            digest.update(chunk)
    return digest.hexdigest() == expected


def _download_file(path, entry, cancelled):
    if cancelled():
        raise DownloadCancelled()
    url = entry["url"]
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".part")
    try:
        with urlopen(_request(url), timeout=30) as response, temporary.open("wb") as stream:
            _check_response(response)
            while True:
                if cancelled():
                    raise DownloadCancelled()
                chunk = response.read(256 * 1024)
                if not chunk:
                    break
                stream.write(chunk)
        if cancelled():
            raise DownloadCancelled()
        if not _valid_download(temporary, entry, cancelled):
            raise ValueError(f"Downloaded file failed its size or checksum check: {path.name}")
        os.replace(temporary, path)
    except OSError as error:
        raise OSError(f"Could not download {url}: {error}") from error
    finally:
        temporary.unlink(missing_ok=True)


class PolyHaven:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.cache = self.directory / "cache"

    def _json(self, url, cancelled=lambda: False):
        return json.loads(_read_url(url, cancelled))

    def catalog_is_fresh(self):
        try:
            return time.time() - (self.cache / "catalog.json").stat().st_mtime < CACHE_AGE
        except FileNotFoundError:
            return False
        except OSError:
            logger.warning("Could not check the Poly Haven catalog cache", exc_info=True)
            return False

    def cached_catalog(self):
        path = self.cache / "catalog.json"
        if not path.exists():
            return None, False
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return data, self.catalog_is_fresh()
        except (OSError, ValueError):
            logger.warning("Could not read the Poly Haven catalog cache", exc_info=True)
            return None, False

    def refresh_catalog(self, cancelled=lambda: False):
        assets = self._json(f"{API_ROOT}/assets?type=textures", cancelled)
        taxonomy = self._json(f"{API_ROOT}/taxonomy/textures", cancelled)
        if not isinstance(assets, dict) or not isinstance(taxonomy, dict):
            raise TypeError("Poly Haven returned an invalid texture catalog.")
        if not isinstance(taxonomy.get("categories"), list):
            raise TypeError("Poly Haven returned an invalid texture catalog.")
        data = {"assets": assets, "categories": taxonomy["categories"]}
        _write_atomic(self.cache / "catalog.json", json.dumps(data).encode("utf-8"))
        return data

    def thumbnail(self, asset_id, asset, cancelled=lambda: False):
        if not _IDENTIFIER.fullmatch(asset_id):
            raise ValueError(f"Invalid Poly Haven asset ID: {asset_id}")
        version = str(asset.get("img_version", ""))
        if version and not _IDENTIFIER.fullmatch(version):
            raise ValueError(f"Invalid Poly Haven thumbnail version: {version}")
        path = self.cache / "thumbs" / f"{asset_id}_{version}.webp"
        if path.is_file():
            return path.read_bytes()
        data = _read_url(asset["thumbnail_url"], cancelled)
        _write_atomic(path, data)
        return data

    @staticmethod
    def _choose_resolution(files, requested):
        variants = files.get("mtlx", {})
        target = int(requested[:-1])
        available = sorted(
            (int(name[:-1]), name)
            for name, value in variants.items()
            if re.fullmatch(r"\d+k", name) and isinstance(value, dict) and "mtlx" in value
        )
        candidates = [item for item in available if item[0] <= target]
        if not candidates:
            raise ValueError(f"No MaterialX version is available at {requested} or lower.")
        return candidates[-1][1]

    def download(self, asset_id, requested, cancelled=lambda: False, progress=lambda _message: None, files_hash=""):
        if not _IDENTIFIER.fullmatch(asset_id) or not re.fullmatch(r"\d+k", requested):
            raise ValueError("Invalid Poly Haven asset or resolution.")
        if files_hash and not _IDENTIFIER.fullmatch(files_hash):
            raise ValueError("Invalid Poly Haven file version.")
        files_cache = self.cache / "files" / f"{asset_id}_{files_hash}.json" if files_hash else None
        files = None
        if files_cache and files_cache.is_file():
            try:
                files = json.loads(files_cache.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                logger.warning("Could not read the Poly Haven file cache", exc_info=True)
        if files is None:
            files = self._json(f"{API_ROOT}/files/{asset_id}", cancelled)
            if files_cache:
                _write_atomic(files_cache, json.dumps(files).encode("utf-8"))
        resolution = self._choose_resolution(files, requested)
        entry = files["mtlx"][resolution]["mtlx"]
        base = self.directory / "textures" / asset_id / resolution
        source = base / "source.mtlx"

        def fetch(path, info):
            if cancelled():
                raise DownloadCancelled()
            if path.is_file() and _valid_download(path, info, cancelled):
                return
            progress(f"Downloading {path.name}...")
            _download_file(path, info, cancelled)

        fetch(source, entry)
        root = ET.fromstring(source.read_bytes(), parser=ET.XMLParser(target=ET.TreeBuilder(insert_comments=True)))
        if root.tag != "materialx":
            raise ValueError("Poly Haven returned an invalid MaterialX document.")
        includes = entry.get("include", {})

        def find_file(path):
            if path in includes:
                return includes[path]
            name = PurePosixPath(path).name
            matches = []
            for variant in files.values():
                for info in variant.get(resolution, {}).values():
                    url = info.get("url", "")
                    if PurePosixPath(unquote(urlparse(url).path)).name == name:
                        matches.append(info)
            if len(matches) != 1:
                raise ValueError(f"Texture referenced by MaterialX is missing or ambiguous: {path}")
            return matches[0]

        def localize(element, prefix=""):
            if element.tag == "{http://www.w3.org/2001/XInclude}include":
                raise ValueError("Poly Haven MaterialX includes are not supported.")
            prefix = element.get("fileprefix", prefix)
            if element.get("type") == "filename" and element.get("value"):
                name = prefix + element.get("value")
                path = _safe_path(base, name)
                fetch(path, find_file(name))
                element.set("value", path.resolve().as_posix())
                element.set("fileprefix", "")
            for child in element:
                localize(child, prefix)

        localize(root)
        if cancelled():
            raise DownloadCancelled()
        output = base / f"{asset_id}_{resolution}.mtlx"
        _write_atomic(output, ET.tostring(root, encoding="utf-8", xml_declaration=True))
        return output, resolution
