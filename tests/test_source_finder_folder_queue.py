from __future__ import annotations

import json
from pathlib import Path

from PIL import Image

from aesthetic_studio.source_finder.folder_queue import (
    FolderQueueError,
    load_folder_queue,
    save_folder_queue,
    scan_image_folder,
)


def test_scan_folder_recursively_finds_supported_images_and_ignores_other_files(
    tmp_path: Path,
) -> None:
    root = tmp_path / "references"
    nested = root / "subfolder"
    nested.mkdir(parents=True)
    Image.new("RGB", (640, 480)).save(root / "cover.JPG")
    Image.new("RGB", (320, 200)).save(nested / "detail.webp")
    (root / "notes.txt").write_text("not an image", encoding="utf-8")

    report = scan_image_folder(root)

    assert report.total_images == 2
    assert [item.relative_path for item in report.items] == ["cover.JPG", "subfolder/detail.webp"]
    assert report.items[0].width == 640
    assert len(report.items[0].sha256) == 64
    assert not report.skipped


def test_scan_folder_can_be_non_recursive(tmp_path: Path) -> None:
    root = tmp_path / "references"
    (root / "nested").mkdir(parents=True)
    Image.new("RGB", (10, 10)).save(root / "top.png")
    Image.new("RGB", (10, 10)).save(root / "nested" / "child.png")

    report = scan_image_folder(root, recursive=False)

    assert [item.relative_path for item in report.items] == ["top.png"]


def test_scan_folder_reports_corrupt_images_without_aborting(tmp_path: Path) -> None:
    root = tmp_path / "references"
    root.mkdir()
    (root / "broken.jpg").write_bytes(b"not an image")
    Image.new("RGB", (12, 8)).save(root / "valid.png")

    report = scan_image_folder(root)

    assert len(report.items) == 1
    assert report.items[0].relative_path == "valid.png"
    assert report.skipped[0]["relative_path"] == "broken.jpg"


def test_queue_manifest_round_trip_preserves_identity_and_status(tmp_path: Path) -> None:
    root = tmp_path / "references"
    root.mkdir()
    Image.new("RGB", (24, 16)).save(root / "source.png")
    report = scan_image_folder(root)
    report.items[0].status = "completed"

    manifest = save_folder_queue(report, tmp_path / "queue" / "batch.json")
    restored = load_folder_queue(manifest)

    assert restored.root == str(root.resolve())
    assert restored.items[0].relative_path == "source.png"
    assert restored.items[0].sha256 == report.items[0].sha256
    assert restored.items[0].status == "completed"
    assert (root / "source.png").exists()


def test_manifest_cannot_be_saved_inside_original_folder(tmp_path: Path) -> None:
    root = tmp_path / "references"
    root.mkdir()
    report = scan_image_folder(root)

    try:
        save_folder_queue(report, root / "queue.json")
    except FolderQueueError as exc:
        assert "outside" in str(exc)
    else:
        raise AssertionError("Manifest must not be written into the source folder")


def test_manifest_rejects_parent_traversal_paths(tmp_path: Path) -> None:
    root = tmp_path / "references"
    root.mkdir()
    manifest = tmp_path / "queue.json"
    manifest.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "source_root": str(root),
                "items": [
                    {
                        "relative_path": "../outside.png",
                        "sha256": "0" * 64,
                        "size_bytes": 1,
                        "modified_ns": 1,
                        "width": 1,
                        "height": 1,
                        "format": "PNG",
                    }
                ],
                "skipped": [],
            }
        ),
        encoding="utf-8",
    )

    try:
        load_folder_queue(manifest)
    except FolderQueueError as exc:
        assert "unsafe" in str(exc)
    else:
        raise AssertionError("Unsafe relative paths must be rejected")



def test_loading_queue_marks_changed_original_as_failed(tmp_path: Path) -> None:
    root = tmp_path / "references"
    root.mkdir()
    original = root / "source.png"
    Image.new("RGB", (24, 16)).save(original)
    report = scan_image_folder(root)
    manifest = save_folder_queue(report, tmp_path / "queue.json")

    Image.new("RGB", (30, 20)).save(original)
    restored = load_folder_queue(manifest)

    assert restored.items[0].status == "failed"
    assert "changed since scanning" in restored.items[0].error


def test_loading_queue_marks_missing_original_as_failed(tmp_path: Path) -> None:
    root = tmp_path / "references"
    root.mkdir()
    original = root / "source.png"
    Image.new("RGB", (24, 16)).save(original)
    report = scan_image_folder(root)
    manifest = save_folder_queue(report, tmp_path / "queue.json")
    original.unlink()

    restored = load_folder_queue(manifest)

    assert restored.items[0].status == "failed"
    assert "missing" in restored.items[0].error
