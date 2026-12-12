"""Reusable, validated generation profiles and local JSON persistence."""

from __future__ import annotations

import json
import os
import tempfile
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from aesthetic_studio.generation.sequence import SequenceSettings

GENERATION_PROFILE_SCHEMA_VERSION = 1


class GenerationProfileError(ValueError):
    """Raised when a generation profile is invalid or cannot be persisted."""


@dataclass(frozen=True, slots=True)
class GenerationProfile:
    """A reusable set of generation options, independent of any project or media files."""

    name: str
    settings: SequenceSettings = field(default_factory=SequenceSettings)
    profile_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    source_collection_id: str = "all"
    source_collection_ids: tuple[str, ...] = ()
    source_collection_mode: str = "any"
    source_tag: str = "all"
    source_tags: tuple[str, ...] = ()
    source_tag_mode: str = "all"
    sync_to_audio: bool = False
    audio_volume: float = 1.0
    audio_fade_in_seconds: float = 0.0
    audio_fade_out_seconds: float = 0.0
    visual_fade_in_seconds: float = 0.0
    visual_fade_out_seconds: float = 0.0
    fixed_seed: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) or not self.name.strip():
            raise GenerationProfileError("Profile name must be a non-empty string.")
        if not isinstance(self.profile_id, str) or not self.profile_id.strip():
            raise GenerationProfileError("Profile ID must be a non-empty string.")
        if not isinstance(self.settings, SequenceSettings):
            raise GenerationProfileError("settings must be a SequenceSettings instance.")
        for field_name in ("source_collection_id", "source_tag"):
            value = getattr(self, field_name)
            if not isinstance(value, str) or not value.strip():
                raise GenerationProfileError(f"{field_name} must be a non-empty string.")
        if not isinstance(self.source_collection_ids, tuple) or any(
            not isinstance(value, str) or not value.strip()
            for value in self.source_collection_ids
        ):
            raise GenerationProfileError(
                "source_collection_ids must be a tuple of non-empty strings."
            )
        normalized_collections = [
            value.strip().casefold() for value in self.source_collection_ids
        ]
        if len(normalized_collections) != len(set(normalized_collections)):
            raise GenerationProfileError("source_collection_ids must not contain duplicates.")
        if self.source_collection_mode not in ("all", "any"):
            raise GenerationProfileError(
                "source_collection_mode must be 'all' or 'any'."
            )
        if not isinstance(self.source_tags, tuple) or any(
            not isinstance(tag, str) or not tag.strip() for tag in self.source_tags
        ):
            raise GenerationProfileError("source_tags must be a tuple of non-empty strings.")
        normalized_tags = [tag.strip().casefold() for tag in self.source_tags]
        if len(normalized_tags) != len(set(normalized_tags)):
            raise GenerationProfileError("source_tags must not contain duplicates.")
        if self.source_tag_mode not in ("all", "any"):
            raise GenerationProfileError("source_tag_mode must be 'all' or 'any'.")
        if not isinstance(self.sync_to_audio, bool):
            raise GenerationProfileError("sync_to_audio must be a boolean.")
        if not isinstance(self.fixed_seed, bool):
            raise GenerationProfileError("fixed_seed must be a boolean.")
        for field_name, minimum, maximum in (
            ("audio_volume", 0.0, 1.0),
            ("audio_fade_in_seconds", 0.0, None),
            ("audio_fade_out_seconds", 0.0, None),
            ("visual_fade_in_seconds", 0.0, None),
            ("visual_fade_out_seconds", 0.0, None),
        ):
            value = getattr(self, field_name)
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or value != value
                or value in (float("inf"), float("-inf"))
                or value < minimum
                or (maximum is not None and value > maximum)
            ):
                bound = "between 0 and 1" if maximum is not None else "non-negative"
                raise GenerationProfileError(f"{field_name} must be {bound}.")

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-compatible representation of this profile."""
        from dataclasses import asdict

        settings = asdict(self.settings)
        settings["sync_event_types"] = [
            event_type.value for event_type in self.settings.sync_event_types
        ]
        return {
            "profile_id": self.profile_id,
            "name": self.name.strip(),
            "settings": settings,
            "source_collection_id": self.source_collection_id,
            "source_collection_ids": list(self.source_collection_ids),
            "source_collection_mode": self.source_collection_mode,
            "source_tag": self.source_tag,
            "source_tags": list(self.source_tags),
            "source_tag_mode": self.source_tag_mode,
            "sync_to_audio": self.sync_to_audio,
            "audio_volume": self.audio_volume,
            "audio_fade_in_seconds": self.audio_fade_in_seconds,
            "audio_fade_out_seconds": self.audio_fade_out_seconds,
            "visual_fade_in_seconds": self.visual_fade_in_seconds,
            "visual_fade_out_seconds": self.visual_fade_out_seconds,
            "fixed_seed": self.fixed_seed,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> GenerationProfile:
        """Restore and validate a profile from JSON-compatible data."""
        if not isinstance(data, dict):
            raise GenerationProfileError("Generation profile data must be a JSON object.")
        settings_data = data.get("settings", {})
        if not isinstance(settings_data, dict):
            raise GenerationProfileError("Profile settings must be a JSON object.")
        try:
            return cls(
                profile_id=data["profile_id"],
                name=data["name"],
                settings=SequenceSettings(**settings_data),
                source_collection_id=data.get("source_collection_id", "all"),
                source_collection_ids=tuple(data.get("source_collection_ids", ())),
                source_collection_mode=data.get("source_collection_mode", "any"),
                source_tag=data.get("source_tag", "all"),
                source_tags=tuple(data.get("source_tags", ())),
                source_tag_mode=data.get("source_tag_mode", "all"),
                sync_to_audio=data.get("sync_to_audio", False),
                audio_volume=data.get("audio_volume", 1.0),
                audio_fade_in_seconds=data.get("audio_fade_in_seconds", 0.0),
                audio_fade_out_seconds=data.get("audio_fade_out_seconds", 0.0),
                visual_fade_in_seconds=data.get("visual_fade_in_seconds", 0.0),
                visual_fade_out_seconds=data.get("visual_fade_out_seconds", 0.0),
                fixed_seed=data.get("fixed_seed", False),
            )
        except (KeyError, TypeError, ValueError) as exc:
            if isinstance(exc, GenerationProfileError):
                raise
            raise GenerationProfileError(f"Invalid generation profile data: {exc}") from exc


@dataclass(slots=True)
class GenerationProfileStore:
    """Manage named profiles in a separate, versioned local JSON file."""

    path: Path
    profiles: dict[str, GenerationProfile] = field(default_factory=dict)
    default_profile_id: str | None = None

    def __post_init__(self) -> None:
        self.path = Path(self.path).expanduser()
        if not isinstance(self.profiles, dict) or not all(
            isinstance(profile, GenerationProfile) for profile in self.profiles.values()
        ):
            raise GenerationProfileError("profiles must map IDs to GenerationProfile instances.")
        if any(key != profile.profile_id for key, profile in self.profiles.items()):
            raise GenerationProfileError("Profile store keys must match profile IDs.")
        self._validate_unique_names()
        if self.default_profile_id is not None and self.default_profile_id not in self.profiles:
            raise GenerationProfileError(
                "default_profile_id must reference a profile in the store."
            )

    def _validate_unique_names(self) -> None:
        names = [profile.name.strip().casefold() for profile in self.profiles.values()]
        if len(names) != len(set(names)):
            raise GenerationProfileError("Profile names must be unique, ignoring case.")

    def add(self, profile: GenerationProfile) -> None:
        """Add a profile, rejecting duplicate IDs or names."""
        if profile.profile_id in self.profiles:
            raise GenerationProfileError(f"Profile ID already exists: {profile.profile_id}")
        if any(
            existing.name.strip().casefold() == profile.name.strip().casefold()
            for existing in self.profiles.values()
        ):
            raise GenerationProfileError(f"A profile named '{profile.name}' already exists.")
        self.profiles[profile.profile_id] = profile

    def update(self, profile: GenerationProfile) -> None:
        """Replace an existing profile while preserving its stable ID."""
        if profile.profile_id not in self.profiles:
            raise GenerationProfileError(f"Unknown generation profile: {profile.profile_id}")
        if any(
            existing.profile_id != profile.profile_id
            and existing.name.strip().casefold() == profile.name.strip().casefold()
            for existing in self.profiles.values()
        ):
            raise GenerationProfileError(f"A profile named '{profile.name}' already exists.")
        self.profiles[profile.profile_id] = profile

    def set_default(self, profile_id: str | None) -> None:
        """Choose the profile that should be applied when the GUI starts."""
        if profile_id is not None and profile_id not in self.profiles:
            raise GenerationProfileError(f"Unknown default generation profile: {profile_id}")
        self.default_profile_id = profile_id

    def delete(self, profile_id: str) -> bool:
        """Delete a profile without affecting projects or media-library assets."""
        removed = self.profiles.pop(profile_id, None) is not None
        if self.default_profile_id == profile_id:
            self.default_profile_id = None
        return removed

    def save(self) -> None:
        """Atomically save all profiles as UTF-8 JSON."""
        temporary_path: str | None = None
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            payload = {
                "schema_version": GENERATION_PROFILE_SCHEMA_VERSION,
                "default_profile_id": self.default_profile_id,
                "profiles": [
                    profile.to_dict()
                    for profile in sorted(
                        self.profiles.values(), key=lambda item: item.name.casefold()
                    )
                ],
            }
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                newline="\n",
                dir=self.path.parent,
                prefix=f".{self.path.name}.",
                suffix=".tmp",
                delete=False,
            ) as temporary_file:
                temporary_path = temporary_file.name
                json.dump(payload, temporary_file, indent=2, ensure_ascii=False)
                temporary_file.write("\n")
                temporary_file.flush()
                os.fsync(temporary_file.fileno())
            os.replace(temporary_path, self.path)
        except (OSError, TypeError, ValueError) as exc:
            if temporary_path is not None:
                try:
                    Path(temporary_path).unlink(missing_ok=True)
                except OSError:
                    pass
            raise GenerationProfileError(
                f"Could not save generation profiles to {self.path}: {exc}"
            ) from exc

    @classmethod
    def load(cls, path: str | Path) -> GenerationProfileStore:
        """Load profiles, returning an empty store when the file does not exist."""
        source = Path(path).expanduser()
        if not source.exists():
            return cls(source)
        try:
            payload = json.loads(source.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise GenerationProfileError(
                f"Could not load generation profiles from {source}: {exc}"
            ) from exc
        if not isinstance(payload, dict):
            raise GenerationProfileError("Generation profile file must contain a JSON object.")
        version = payload.get("schema_version")
        if version != GENERATION_PROFILE_SCHEMA_VERSION:
            raise GenerationProfileError(
                f"Unsupported generation profile schema version: {version!r}."
            )
        records = payload.get("profiles")
        if not isinstance(records, list):
            raise GenerationProfileError("Generation profile field 'profiles' must be a list.")
        profiles = [GenerationProfile.from_dict(record) for record in records]
        if len({profile.profile_id for profile in profiles}) != len(profiles):
            raise GenerationProfileError("Generation profile file contains duplicate IDs.")
        default_profile_id = payload.get("default_profile_id")
        if default_profile_id is not None and not isinstance(default_profile_id, str):
            raise GenerationProfileError("default_profile_id must be a profile ID or null.")
        return cls(
            source,
            {profile.profile_id: profile for profile in profiles},
            default_profile_id,
        )
