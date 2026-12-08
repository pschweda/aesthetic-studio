"""Sequential, resumable reverse-image research for local folder queues."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from aesthetic_studio.source_finder.folder_queue import (
    FolderQueueItem,
    FolderScanReport,
    save_folder_queue,
)
from aesthetic_studio.source_finder.models import AssetCandidate
from aesthetic_studio.source_finder.providers.serpapi import (
    ReverseSearchError,
    SerpApiLensProvider,
)
from aesthetic_studio.source_finder.quality import rank_candidates

FolderProgressCallback = Callable[[int, int, FolderQueueItem], None]


def research_folder_queue(
    report: FolderScanReport,
    *,
    serpapi_key: str,
    manifest_path: str | Path,
    retry_failed: bool = False,
    progress_callback: FolderProgressCallback | None = None,
) -> FolderScanReport:
    """Search pending images in order and checkpoint after every image.

    Completed images are skipped on resume. Failed images are retried only when
    retry_failed=True. A process interruption leaves the last completed item
    persisted; the in-flight item remains pending and can safely be retried.
    """
    provider = SerpApiLensProvider(serpapi_key)
    root = Path(report.root).resolve()
    selected = [
        item
        for item in report.items
        if item.status == "pending" or (retry_failed and item.status == "failed")
    ]
    total = len(selected)
    for index, item in enumerate(selected, start=1):
        image_path = (root / item.relative_path).resolve()
        try:
            if not image_path.is_relative_to(root) or not image_path.is_file():
                raise ReverseSearchError("Original image is missing or outside its source folder.")
            candidates = provider.search_file(image_path)
            ranked = rank_candidates(candidates)
            item.candidates = [_candidate_to_dict(candidate) for candidate in ranked]
            item.warnings = (
                [
                    "Google Lens found no exact image matches. Similar images are "
                    "intentionally excluded."
                ]
                if not item.candidates
                else []
            )
            item.error = ""
            item.status = "completed"
        except Exception as exc:
            item.status = "failed"
            item.error = f"{type(exc).__name__}: {exc}"
            item.candidates = []
            item.warnings = []
        # Persist every item before moving on: interruption never loses earlier work.
        save_folder_queue(report, manifest_path)
        if progress_callback is not None:
            progress_callback(index, total, item)
    return report


def _candidate_to_dict(candidate: AssetCandidate) -> dict[str, object]:
    return {
        "url": candidate.url,
        "page_url": candidate.page_url,
        "title": candidate.title,
        "source": candidate.source,
        "media_type": candidate.media_type.value,
        "width": candidate.width,
        "height": candidate.height,
        "score": candidate.score,
        "is_original": candidate.is_original,
        "is_exact_match": candidate.is_exact_match,
        "notes": candidate.notes,
    }
