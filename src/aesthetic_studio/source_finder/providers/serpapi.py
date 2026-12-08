"""Google Lens exact-image-match discovery through SerpApi, for URLs and local files."""

from __future__ import annotations

import json
import ssl
import uuid
from io import BytesIO
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

import certifi
from PIL import Image, ImageOps

from aesthetic_studio.source_finder.models import AssetCandidate, MediaType
from aesthetic_studio.source_finder.urls import media_type_from_url

SERPAPI_UPLOAD_LIMIT = 500 * 1024
SUPPORTED_UPLOAD_FORMATS = {"JPEG", "PNG", "WEBP"}
# These services commonly expose resized or upscaled catalogue artwork rather than
# independent, higher-quality copies of the original image.
EXCLUDED_SOURCE_DOMAINS = frozenset(
    {
        "spotify.com",
        "scdn.co",
        "shazam.com",
        "deezer.com",
        "dzcdn.net",
    }
)


class ReverseSearchError(RuntimeError):
    """Raised when the configured reverse-image provider fails."""


class SerpApiLensProvider:
    """Search Google Lens with a public image URL or a local image file."""

    def __init__(self, api_key: str, *, timeout: float = 45.0) -> None:
        self.api_key = api_key.strip()
        self.timeout = timeout
        self.ssl_context = ssl.create_default_context(cafile=certifi.where())
        if not self.api_key:
            raise ReverseSearchError("A SerpApi API key is required.")

    def search(self, image_url: str) -> list[AssetCandidate]:
        params = {
            "engine": "google_lens",
            "url": image_url,
            "type": "exact_matches",
            "api_key": self.api_key,
        }
        payload = self._get_json(f"https://serpapi.com/search.json?{urlencode(params)}")
        return self._candidates(payload)

    def search_file(self, image_path: str | Path) -> list[AssetCandidate]:
        """Upload one local image and search it; the original file is never modified."""
        path = Path(image_path)
        if not path.is_file():
            raise ReverseSearchError(f"Image file does not exist: {path}")
        image_bytes, image_format = _prepare_upload(path)
        boundary = f"----AestheticStudio{uuid.uuid4().hex}"
        body = _multipart_body(
            boundary,
            {
                "api_key": self.api_key,
            },
            "image",
            path.name,
            f"image/{image_format.lower()}",
            image_bytes,
        )
        request = Request(
            "https://serpapi.com/image",
            data=body,
            headers={
                "Accept": "application/json",
                "Content-Type": f"multipart/form-data; boundary={boundary}",
            },
            method="POST",
        )
        payload = self._request_json(request)
        image_id = payload.get("image_id")
        if not isinstance(image_id, str) or not image_id:
            raise ReverseSearchError("SerpApi image upload did not return an image_id.")
        # Search immediately: SerpApi image IDs expire after ten minutes.
        params = {
            "engine": "google_lens",
            "image_id": image_id,
            "type": "exact_matches",
            "api_key": self.api_key,
        }
        search_request = Request(
            f"https://serpapi.com/search.json?{urlencode(params)}",
            headers={"Accept": "application/json"},
        )
        return self._candidates(self._request_json(search_request))

    def _get_json(self, url: str) -> dict:
        return self._request_json(Request(url, headers={"Accept": "application/json"}))

    def _request_json(self, request: Request) -> dict:
        try:
            with urlopen(request, timeout=self.timeout, context=self.ssl_context) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:500]
            raise ReverseSearchError(f"SerpApi returned HTTP {exc.code}: {detail}") from exc
        except (URLError, TimeoutError, json.JSONDecodeError, OSError) as exc:
            raise ReverseSearchError(f"Google Lens request failed: {exc}") from exc
        if not isinstance(payload, dict):
            raise ReverseSearchError("SerpApi returned an invalid response.")
        if payload.get("error"):
            raise ReverseSearchError(str(payload["error"]))
        return payload

    @staticmethod
    def _candidates(payload: dict) -> list[AssetCandidate]:
        candidates: list[AssetCandidate] = []
        for item in payload.get("exact_matches", []):
            if not isinstance(item, dict):
                continue
            image_url = item.get("image") or item.get("original") or item.get("thumbnail")
            page_url = item.get("link")
            if _is_excluded_source(image_url, page_url, item.get("source")):
                continue
            if not isinstance(image_url, str) or not image_url.startswith("https://"):
                continue
            width = (
                item.get("actual_image_width")
                or item.get("image_width")
                or item.get("original_width")
            )
            height = (
                item.get("actual_image_height")
                or item.get("image_height")
                or item.get("original_height")
            )
            kind = media_type_from_url(image_url)
            candidates.append(
                AssetCandidate(
                    url=image_url,
                    page_url=page_url if isinstance(page_url, str) else None,
                    title=str(item.get("title") or ""),
                    source=str(item.get("source") or "Google Lens exact match"),
                    media_type=(
                        MediaType(kind)
                        if kind in MediaType._value2member_map_
                        else MediaType.UNKNOWN
                    ),
                    width=width if isinstance(width, int) else None,
                    height=height if isinstance(height, int) else None,
                    is_exact_match=True,
                    is_original=bool(item.get("image") or item.get("original")),
                    notes=(
                        []
                        if item.get("image") or item.get("original")
                        else [
                            "Google Lens supplied a preview only. Open the source page "
                            "to locate the full-resolution image."
                        ]
                    ),
                )
            )
        return candidates


def _is_excluded_source(*urls: object) -> bool:
    """Return whether an image or its source page belongs to a blocked platform."""
    for value in urls:
        if not isinstance(value, str):
            continue
        normalized = value.strip().lower().rstrip(".")
        if normalized in {"spotify", "shazam", "deezer"}:
            return True
        try:
            parsed = urlsplit(value if "://" in value else f"//{value}")
            hostname = (parsed.hostname or "").lower().rstrip(".")
        except ValueError:
            continue
        if any(
            hostname == domain or hostname.endswith(f".{domain}")
            for domain in EXCLUDED_SOURCE_DOMAINS
        ):
            return True
    return False


def _prepare_upload(path: Path) -> tuple[bytes, str]:
    """Prepare a supported, <=500 KB upload in memory without touching the original."""
    try:
        with Image.open(path) as source:
            image = ImageOps.exif_transpose(source)
            image.load()
            image_format = (source.format or "").upper()
            if image_format in SUPPORTED_UPLOAD_FORMATS:
                output_format = image_format
                if image_format == "JPEG" and image.mode not in {"RGB", "L"}:
                    image = image.convert("RGB")
                elif image_format in {"PNG", "WEBP"} and image.mode not in {
                    "RGB", "RGBA", "L"
                }:
                    image = image.convert("RGBA" if "A" in image.getbands() else "RGB")
            else:
                output_format = "JPEG"
                image = image.convert("RGB")
            if output_format == "JPEG" and image.mode not in {"RGB", "L"}:
                image = image.convert("RGB")
            if output_format == "WEBP" and image.mode not in {"RGB", "RGBA"}:
                image = image.convert("RGB")
    except (OSError, ValueError) as exc:
        raise ReverseSearchError(f"Could not prepare image for SerpApi upload: {exc}") from exc

    quality = 88
    while True:
        buffer = BytesIO()
        save_options = {"quality": quality, "optimize": True}
        if output_format == "PNG":
            save_options = {"optimize": True}
        image.save(buffer, format=output_format, **save_options)
        data = buffer.getvalue()
        if len(data) <= SERPAPI_UPLOAD_LIMIT:
            return data, output_format
        if output_format in {"JPEG", "WEBP"} and quality > 42:
            quality -= 8
            continue
        width, height = image.size
        if max(width, height) <= 640:
            raise ReverseSearchError(
                "Image cannot be reduced below SerpApi's 500 KB upload limit."
            )
        scale = min(0.85, 1800 / max(width, height))
        image = image.resize(
            (max(1, int(width * scale)), max(1, int(height * scale))),
            Image.Resampling.LANCZOS,
        )
        quality = 82


def _multipart_body(
    boundary: str,
    fields: dict[str, str],
    file_field: str,
    filename: str,
    content_type: str,
    file_bytes: bytes,
) -> bytes:
    chunks: list[bytes] = []
    for name, value in fields.items():
        chunks.extend(
            [
                f"--{boundary}\r\n".encode(),
                f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode(),
                value.encode(),
                b"\r\n",
            ]
        )
    safe_name = Path(filename).name.replace('"', "").replace("\r", "").replace("\n", "")
    chunks.extend(
        [
            f"--{boundary}\r\n".encode(),
            (
                f'Content-Disposition: form-data; name="{file_field}"; '
                f'filename="{safe_name}"\r\n'
            ).encode(),
            f"Content-Type: {content_type}\r\n\r\n".encode(),
            file_bytes,
            b"\r\n",
            f"--{boundary}--\r\n".encode(),
        ]
    )
    return b"".join(chunks)
