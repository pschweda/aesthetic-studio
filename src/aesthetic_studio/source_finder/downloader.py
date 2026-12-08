"""Non-destructive downloads of selected public media candidates."""

from __future__ import annotations

import re
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

from aesthetic_studio.source_finder.models import AssetCandidate
from aesthetic_studio.source_finder.urls import SourceUrlError, assert_public_url


class _SafeRedirectHandler(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        assert_public_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def download_candidate(
    candidate: AssetCandidate,
    output_dir: str | Path = ".local/source-finder/downloads",
    *,
    max_bytes: int = 500 * 1024 * 1024,
    timeout: float = 45.0,
) -> Path:
    """Download a candidate without overwriting existing files or trusting its filename."""
    url = assert_public_url(candidate.url)
    destination_dir = Path(output_dir).expanduser()
    destination_dir.mkdir(parents=True, exist_ok=True)
    suffix = Path(url.split("?", 1)[0]).suffix.lower()
    allowed_suffixes = {
        ".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp",
        ".mp4", ".mov", ".webm", ".m4v",
    }
    if suffix not in allowed_suffixes:
        suffix = ".bin"
    stem = re.sub(
        r"[^A-Za-z0-9._-]+", "_", candidate.title or "source"
    )[:60].strip("._") or "source"
    destination = destination_dir / f"{stem}{suffix}"
    counter = 2
    while destination.exists():
        destination = destination_dir / f"{stem}_{counter}{suffix}"
        counter += 1

    request = Request(url, headers={"User-Agent": "AestheticStudio-AssetSourceFinder/1.0"})
    opener = build_opener(_SafeRedirectHandler)
    temporary = destination.with_suffix(destination.suffix + ".part")
    total = 0
    try:
        with opener.open(request, timeout=timeout) as response, temporary.open("wb") as output:
            final_url = response.geturl()
            assert_public_url(final_url)
            while chunk := response.read(1024 * 1024):
                total += len(chunk)
                if total > max_bytes:
                    raise SourceUrlError(f"Download exceeded the {max_bytes} byte safety limit.")
                output.write(chunk)
        if total == 0:
            raise SourceUrlError("The source returned an empty file.")
        temporary.replace(destination)
        return destination
    except (HTTPError, URLError, TimeoutError, OSError, SourceUrlError) as exc:
        temporary.unlink(missing_ok=True)
        raise SourceUrlError(f"Could not download candidate: {exc}") from exc
