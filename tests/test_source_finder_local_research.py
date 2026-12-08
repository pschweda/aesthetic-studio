from __future__ import annotations

import ssl
from io import BytesIO
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from PIL import Image

from aesthetic_studio.source_finder.folder_queue import (
    load_folder_queue,
    save_folder_queue,
    scan_image_folder,
)
from aesthetic_studio.source_finder.folder_research import research_folder_queue
from aesthetic_studio.source_finder.models import AssetCandidate
from aesthetic_studio.source_finder.providers import serpapi


class _Response:
    def __init__(self, payload: dict) -> None:
        import json

        self.data = json.dumps(payload).encode()

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self) -> bytes:
        return self.data


def test_serpapi_local_upload_then_google_lens_search(monkeypatch, tmp_path: Path) -> None:
    image_path = tmp_path / "reference.png"
    Image.new("RGB", (40, 30), "navy").save(image_path)
    calls = []

    def fake_urlopen(request, timeout, context):
        calls.append((request, timeout, context))
        if request.full_url == "https://serpapi.com/image":
            return _Response({"image_id": "temporary-image-id"})
        return _Response(
            {
                "exact_matches": [
                    {
                        "thumbnail": "https://images.example/preview.jpg",
                        "link": "https://source.example/page",
                        "title": "Exact image",
                        "source": "Example",
                        "actual_image_width": 3840,
                        "actual_image_height": 2160,
                    }
                ]
            }
        )

    monkeypatch.setattr(serpapi, "urlopen", fake_urlopen)
    candidates = serpapi.SerpApiLensProvider("test-key").search_file(image_path)

    assert len(calls) == 2
    upload_request, _, ssl_context = calls[0]
    assert ssl_context.verify_mode == ssl.CERT_REQUIRED
    assert ssl_context.check_hostname is True
    assert upload_request.get_method() == "POST"
    assert "multipart/form-data" in upload_request.get_header("Content-type")
    assert b"test-key" in upload_request.data
    assert b"reference.png" in upload_request.data
    search_request, _, search_ssl_context = calls[1]
    assert search_ssl_context is ssl_context
    params = parse_qs(urlparse(search_request.full_url).query)
    assert params["engine"] == ["google_lens"]
    assert params["image_id"] == ["temporary-image-id"]
    assert params["type"] == ["exact_matches"]
    assert candidates[0].url == "https://images.example/preview.jpg"
    assert candidates[0].page_url == "https://source.example/page"
    assert candidates[0].width == 3840
    assert candidates[0].height == 2160
    assert candidates[0].is_exact_match is True
    assert candidates[0].is_original is False
    assert candidates[0].notes


def test_local_upload_converts_unsupported_format_in_memory(tmp_path: Path) -> None:
    image_path = tmp_path / "reference.bmp"
    Image.new("RGB", (32, 24), "navy").save(image_path)

    data, image_format = serpapi._prepare_upload(image_path)

    assert image_format == "JPEG"
    assert len(data) <= serpapi.SERPAPI_UPLOAD_LIMIT
    with Image.open(BytesIO(data)) as uploaded:
        assert uploaded.format == "JPEG"
        assert uploaded.size == (32, 24)
    assert image_path.read_bytes()[:2] == b"BM"


def test_local_upload_reduces_large_images_below_provider_limit(tmp_path: Path) -> None:
    image_path = tmp_path / "large.png"
    Image.effect_noise((2400, 1800), 100).convert("RGB").save(image_path)

    data, image_format = serpapi._prepare_upload(image_path)

    assert image_format == "PNG"
    assert len(data) <= serpapi.SERPAPI_UPLOAD_LIMIT
    assert Image.open(BytesIO(data)).size[0] < 2400


def test_folder_research_checkpoints_and_resumes_completed_items(
    monkeypatch, tmp_path: Path
) -> None:
    root = tmp_path / "images"
    root.mkdir()
    Image.new("RGB", (20, 20)).save(root / "one.png")
    Image.new("RGB", (20, 20)).save(root / "two.png")
    report = scan_image_folder(root)
    manifest = save_folder_queue(report, tmp_path / "queue.json")
    calls: list[str] = []

    def fake_search(self, path):
        calls.append(Path(path).name)
        return [
            AssetCandidate(
                url=f"https://images.example/{Path(path).stem}.jpg",
                title="match",
                source="Google Lens exact match",
                is_exact_match=True,
            )
        ]

    monkeypatch.setattr(serpapi.SerpApiLensProvider, "search_file", fake_search)
    first = research_folder_queue(
        report, serpapi_key="test-key", manifest_path=manifest
    )
    restored = load_folder_queue(manifest)
    second = research_folder_queue(
        restored, serpapi_key="test-key", manifest_path=manifest
    )

    assert calls == ["one.png", "two.png"]
    assert all(item.status == "completed" for item in second.items)
    assert all(len(item.candidates) == 1 for item in second.items)
    assert all(item.candidates[0]["is_exact_match"] for item in second.items)
    assert first.items[0].candidates[0]["url"] == "https://images.example/one.jpg"


def test_folder_research_isolates_failures_and_retries_only_when_requested(
    monkeypatch, tmp_path: Path
) -> None:
    root = tmp_path / "images"
    root.mkdir()
    Image.new("RGB", (20, 20)).save(root / "one.png")
    Image.new("RGB", (20, 20)).save(root / "two.png")
    report = scan_image_folder(root)
    manifest = save_folder_queue(report, tmp_path / "queue.json")
    calls: list[str] = []

    def flaky_search(self, path):
        name = Path(path).name
        calls.append(name)
        if name == "one.png" and calls.count(name) == 1:
            raise serpapi.ReverseSearchError("temporary provider failure")
        return []

    monkeypatch.setattr(serpapi.SerpApiLensProvider, "search_file", flaky_search)
    first = research_folder_queue(
        report, serpapi_key="test-key", manifest_path=manifest
    )
    assert [item.status for item in first.items] == ["failed", "completed"]
    assert calls == ["one.png", "two.png"]

    restored = load_folder_queue(manifest)
    research_folder_queue(
        restored,
        serpapi_key="test-key",
        manifest_path=manifest,
        retry_failed=True,
    )
    assert calls == ["one.png", "two.png", "one.png"]
    assert all(item.status == "completed" for item in restored.items)

 
def test_provider_ignores_visual_matches_and_accepts_only_exact_matches() -> None:
    candidates = serpapi.SerpApiLensProvider._candidates(
        {
            "visual_matches": [
                {
                    "original": "https://images.example/similar.jpg",
                    "link": "https://source.example/similar",
                }
            ],
            "exact_matches": [
                {
                    "thumbnail": "https://images.example/exact-preview.jpg",
                    "link": "https://source.example/exact",
                    "actual_image_width": 2400,
                    "actual_image_height": 1600,
                }
            ],
        }
    )

    assert len(candidates) == 1
    assert candidates[0].url == "https://images.example/exact-preview.jpg"
    assert candidates[0].page_url == "https://source.example/exact"
    assert candidates[0].is_exact_match is True


def test_results_overview_renders_clickable_external_links(monkeypatch) -> None:
    import os

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication, QLabel, QTableWidget

    from aesthetic_studio.source_finder.window import _set_link_cell

    app = QApplication.instance() or QApplication([])
    table = QTableWidget(1, 1)
    url = "https://source.example/original-image"
    _set_link_cell(table, 0, 0, "Open source", url)

    cell = table.cellWidget(0, 0)
    assert isinstance(cell, QLabel)
    assert cell.openExternalLinks() is True
    assert cell.toolTip() == url
    assert url in cell.text()
    assert table.item(0, 0).text() == url
    app.processEvents()



def test_url_search_requests_exact_matches_only(monkeypatch) -> None:
    calls = []

    def fake_urlopen(request, timeout, context):
        calls.append(request)
        return _Response({"exact_matches": []})

    monkeypatch.setattr(serpapi, "urlopen", fake_urlopen)
    candidates = serpapi.SerpApiLensProvider("test-key").search(
        "https://images.example/reference.jpg"
    )

    assert candidates == []
    params = parse_qs(urlparse(calls[0].full_url).query)
    assert params["type"] == ["exact_matches"]


def test_provider_excludes_streaming_platforms_and_their_subdomains() -> None:
    candidates = serpapi.SerpApiLensProvider._candidates(
        {
            "exact_matches": [
                {
                    "original": "https://i.scdn.co/image/cover.jpg",
                    "link": "https://open.spotify.com/album/example",
                },
                {
                    "original": "https://images.example/shazam-cover.jpg",
                    "link": "https://www.shazam.com/track/example",
                },
                {
                    "original": "https://images.example/deezer-cover.jpg",
                    "link": "https://www.deezer.com/album/example",
                },
                {
                    "original": "https://images.example/catalogue-art.jpg",
                    "source": "Spotify",
                },
                {
                    "original": "https://images.example/deezer-cdn-cover.jpg",
                    "link": "https://cdn.dzcdn.net/cover.jpg",
                },
                {
                    "original": "https://images.example/independent.jpg",
                    "link": "https://spotify.com.example.org/independent-page",
                },
            ]
        }
    )

    assert len(candidates) == 1
    assert candidates[0].url == "https://images.example/independent.jpg"
