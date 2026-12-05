"""Lightweight validation of media-library records against source files."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from aesthetic_studio.media.models import MediaAsset, MediaKind


@dataclass(frozen=True, slots=True)
class ValidationIssue:
    """One actionable validation finding for a media asset."""

    asset_id: str
    path: str
    code: str
    severity: str
    message: str


def validate_asset(asset: MediaAsset) -> list[ValidationIssue]:
    """Check source availability and basic metadata consistency without decoding media."""
    issues: list[ValidationIssue] = []
    source = Path(asset.path).expanduser()

    if not source.exists():
        return [
            ValidationIssue(
                asset_id=asset.asset_id,
                path=asset.path,
                code="missing_file",
                severity="error",
                message="Source file no longer exists at the recorded path.",
            )
        ]

    if not source.is_file():
        return [
            ValidationIssue(
                asset_id=asset.asset_id,
                path=asset.path,
                code="not_a_file",
                severity="error",
                message="Recorded source path is not a file.",
            )
        ]

    try:
        current_size = source.stat().st_size
    except OSError as exc:
        return [
            ValidationIssue(
                asset_id=asset.asset_id,
                path=asset.path,
                code="unreadable_file",
                severity="error",
                message=f"Could not access source file: {exc}",
            )
        ]

    if current_size == 0:
        issues.append(
            ValidationIssue(
                asset_id=asset.asset_id,
                path=asset.path,
                code="empty_file",
                severity="error",
                message="Source file is empty.",
            )
        )
    elif current_size != asset.file_size_bytes:
        issues.append(
            ValidationIssue(
                asset_id=asset.asset_id,
                path=asset.path,
                code="file_size_changed",
                severity="warning",
                message=(
                    f"File size changed since import "
                    f"({asset.file_size_bytes} to {current_size} bytes)."
                ),
            )
        )

    if asset.kind in (MediaKind.IMAGE, MediaKind.VIDEO):
        if not asset.width or not asset.height:
            issues.append(
                ValidationIssue(
                    asset_id=asset.asset_id,
                    path=asset.path,
                    code="missing_dimensions",
                    severity="warning",
                    message="Visual dimensions are missing from the stored metadata.",
                )
            )

    if asset.kind in (MediaKind.VIDEO, MediaKind.AUDIO) and not asset.duration_seconds:
        issues.append(
            ValidationIssue(
                asset_id=asset.asset_id,
                path=asset.path,
                code="missing_duration",
                severity="warning",
                message="Media duration is missing from the stored metadata.",
            )
        )

    return issues


def validate_assets(assets: list[MediaAsset]) -> list[ValidationIssue]:
    """Validate a collection of assets and return all findings."""
    return [
        issue
        for asset in assets
        for issue in validate_asset(asset)
    ]
