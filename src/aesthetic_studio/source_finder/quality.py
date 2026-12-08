"""Transparent candidate scoring based on measurable media quality."""

from __future__ import annotations

from aesthetic_studio.source_finder.models import AssetCandidate


def score_candidate(candidate: AssetCandidate) -> float:
    """Score a candidate; dimensions dominate, with modest source/original bonuses."""
    pixels = candidate.pixels
    score = min(pixels / 2_000_000, 10.0) if pixels else 0.0
    if candidate.is_original:
        score += 1.5
    if candidate.file_size_bytes:
        score += min(candidate.file_size_bytes / 20_000_000, 1.0)
    if candidate.page_url and candidate.page_url.rstrip("/") != candidate.url.rstrip("/"):
        score += 0.1
    candidate.score = round(score, 4)
    return candidate.score


def rank_candidates(candidates: list[AssetCandidate]) -> list[AssetCandidate]:
    for candidate in candidates:
        score_candidate(candidate)
    return sorted(candidates, key=lambda item: (item.score, item.pixels), reverse=True)
