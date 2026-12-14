"""
Static Asset Cache with mtime_ns/size invalidation, ETag/304, gzip level 6, and strict traversal guard.
"""

from __future__ import annotations

import gzip
import hashlib
import mimetypes
from dataclasses import dataclass
from pathlib import Path
from typing import Optional
from urllib.parse import unquote

from . import get_static_dir

COMPRESSIBLE_EXTS = {".html", ".js", ".css", ".svg", ".json"}


@dataclass(slots=True)
class CachedAsset:
    path: Path
    body: bytes
    gz_body: Optional[bytes]
    etag: str
    content_type: str
    extra_headers: dict[str, str]
    mtime_ns: int
    size: int


def _guess_content_type(target: Path) -> str:
    ext = target.suffix.lower()
    if ext == ".html":
        return "text/html; charset=utf-8"
    if ext == ".json":
        if target.name == "manifest.json":
            return "application/manifest+json; charset=utf-8"
        return "application/json; charset=utf-8"
    if ext == ".js":
        return "application/javascript; charset=utf-8"
    if ext == ".css":
        return "text/css; charset=utf-8"
    if ext == ".svg":
        return "image/svg+xml"
    ctype, _ = mimetypes.guess_type(str(target))
    return ctype or "application/octet-stream"


class StaticAssetCache:
    def __init__(self, static_dir: Optional[Path] = None) -> None:
        self._static_dir = static_dir
        self._cache: dict[Path, CachedAsset] = {}

    @property
    def static_root(self) -> Path:
        return (self._static_dir or get_static_dir()).resolve()

    def resolve_path(self, raw_path: str) -> Optional[Path]:
        if "\x00" in raw_path:
            return None
        decoded = unquote(raw_path)
        if "\x00" in decoded or "\\" in decoded:
            return None
        rel = "index.html" if decoded in ("/", "") else decoded.lstrip("/")
        if not rel:
            rel = "index.html"
        root = self.static_root
        try:
            target = (root / rel).resolve()
        except (OSError, ValueError):
            return None
        if not target.is_relative_to(root):
            return None
        if not target.is_file():
            return None
        return target

    def get_asset(self, target: Path) -> CachedAsset:
        st = target.stat()
        cached = self._cache.get(target)
        if cached and cached.mtime_ns == st.st_mtime_ns and cached.size == st.st_size:
            return cached

        body = target.read_bytes()
        digest = hashlib.sha256(body).hexdigest()[:12]
        etag = f'W/"{digest}"'
        ctype = _guess_content_type(target)

        gz_body: Optional[bytes] = None
        if target.suffix.lower() in COMPRESSIBLE_EXTS:
            gz_body = gzip.compress(body, compresslevel=6)

        root = self.static_root
        try:
            rel_posix = target.relative_to(root).as_posix()
        except ValueError:
            rel_posix = target.name

        extra: dict[str, str] = {"ETag": etag}
        if target.name == "sw.js":
            extra["Service-Worker-Allowed"] = "/"
        if rel_posix.startswith("vendor/"):
            extra["Cache-Control"] = "public, max-age=86400"
        else:
            extra["Cache-Control"] = "no-cache"
        if gz_body is not None:
            extra["Vary"] = "Accept-Encoding"

        asset = CachedAsset(
            path=target,
            body=body,
            gz_body=gz_body,
            etag=etag,
            content_type=ctype,
            extra_headers=extra,
            mtime_ns=st.st_mtime_ns,
            size=st.st_size,
        )
        self._cache[target] = asset
        return asset

    @staticmethod
    def _etag_matches(if_none_match: str, etag: str) -> bool:
        if not if_none_match:
            return False
        target_weak = etag.removeprefix("W/").strip()
        for raw_tag in if_none_match.split(","):
            candidate = raw_tag.strip()
            if not candidate:
                continue
            if candidate == "*" or candidate == etag or candidate.removeprefix("W/").strip() == target_weak:
                return True
        return False

    @staticmethod
    def _accepts_gzip(accept_encoding: str) -> bool:
        if not accept_encoding:
            return False
        for part in accept_encoding.split(","):
            enc = part.split(";", 1)[0].strip().lower()
            if enc == "gzip":
                if ";q=0" in part.replace(" ", "").lower():
                    return False
                return True
        return False

    def serve(
        self, raw_path: str, req_headers: Optional[dict[str, str]] = None
    ) -> Optional[tuple[int, str, bytes, str, dict[str, str]]]:
        """Return (status, reason, body, content_type, extra_headers) or None if not found."""
        target = self.resolve_path(raw_path)
        if target is None:
            return None

        asset = self.get_asset(target)
        hdrs = {k.lower(): v for k, v in (req_headers or {}).items()}
        headers_out = dict(asset.extra_headers)

        if self._etag_matches(hdrs.get("if-none-match", ""), asset.etag):
            return (304, "Not Modified", b"", asset.content_type, headers_out)

        if asset.gz_body is not None and self._accepts_gzip(hdrs.get("accept-encoding", "")):
            headers_out["Content-Encoding"] = "gzip"
            return (200, "OK", asset.gz_body, asset.content_type, headers_out)

        return (200, "OK", asset.body, asset.content_type, headers_out)


_default_cache = StaticAssetCache()


def get_default_cache() -> StaticAssetCache:
    return _default_cache


__all__ = [
    "COMPRESSIBLE_EXTS",
    "CachedAsset",
    "StaticAssetCache",
    "get_default_cache",
]
