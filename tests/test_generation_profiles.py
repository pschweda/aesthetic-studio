"""Tests for reusable generation profile validation and persistence."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest

from aesthetic_studio.audio.analysis import SyncEventType
from aesthetic_studio.generation import SequenceSettings
from aesthetic_studio.generation.profiles import (
    GENERATION_PROFILE_SCHEMA_VERSION,
    GenerationProfile,
    GenerationProfileError,
    GenerationProfileStore,
)


def make_profile(**overrides) -> GenerationProfile:
    values = {
        "name": "Dreamy lofi",
        "settings": SequenceSettings(
            seed=42,
            video_ratio=0.25,
            visual_coherence_weight=0.65,
            image_motion="zoom-in",
            sync_event_types=(SyncEventType.BEAT, SyncEventType.LYRIC_PHRASE),
            color_brightness=0.1,
            color_contrast=1.2,
            color_saturation=0.8,
            color_gamma=1.1,
            blur_sigma=2.5,
            grain_strength=24,
            audio_reactive_motion=True,
            audio_reactive_color=True,
            audio_reactive_strength=1.4,
            audio_reactive_sensitivity=1.5,
            audio_reactive_sync_mode="combined",
            audio_reactive_brightness=0.12,
            audio_reactive_saturation=0.45,
        ),
        "source_collection_id": "collection-1",
        "source_tag": "night",
        "source_tags": ("night", "dreamy"),
        "source_tag_mode": "any",
        "sync_to_audio": True,
        "audio_volume": 0.8,
        "audio_fade_in_seconds": 2.0,
        "audio_fade_out_seconds": 3.0,
        "visual_fade_in_seconds": 0.5,
        "visual_fade_out_seconds": 0.75,
    }
    values.update(overrides)
    return GenerationProfile(**values)


def test_profile_round_trip_preserves_generation_settings() -> None:
    profile = make_profile()

    restored = GenerationProfile.from_dict(profile.to_dict())

    assert restored == profile
    assert restored.settings.seed == 42
    assert restored.settings.visual_coherence_weight == pytest.approx(0.65)
    assert restored.settings.color_brightness == pytest.approx(0.1)
    assert restored.settings.color_contrast == pytest.approx(1.2)
    assert restored.settings.color_saturation == pytest.approx(0.8)
    assert restored.settings.color_gamma == pytest.approx(1.1)
    assert restored.settings.blur_sigma == pytest.approx(2.5)
    assert restored.settings.grain_strength == pytest.approx(24)
    assert restored.settings.audio_reactive_motion is True
    assert restored.settings.audio_reactive_color is True
    assert restored.settings.audio_reactive_strength == pytest.approx(1.4)
    assert restored.settings.audio_reactive_sensitivity == pytest.approx(1.5)
    assert restored.settings.audio_reactive_sync_mode == "combined"
    assert restored.settings.audio_reactive_brightness == pytest.approx(0.12)
    assert restored.settings.audio_reactive_saturation == pytest.approx(0.45)
    assert restored.settings.sync_event_types == (
        SyncEventType.BEAT,
        SyncEventType.LYRIC_PHRASE,
    )
    assert restored.source_collection_id == "collection-1"
    assert restored.source_collection_ids == ()
    assert restored.source_collection_mode == "any"
    assert restored.source_tag == "night"
    assert restored.source_tags == ("night", "dreamy")
    assert restored.source_tag_mode == "any"


def test_profile_rejects_invalid_name_and_filter_values() -> None:
    with pytest.raises(GenerationProfileError, match="name"):
        make_profile(name="  ")
    with pytest.raises(GenerationProfileError, match="source_tag"):
        make_profile(source_tag="")


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("sync_to_audio", 1),
        ("audio_volume", 1.1),
        ("audio_volume", float("nan")),
        ("audio_fade_in_seconds", -0.1),
        ("visual_fade_out_seconds", float("inf")),
    ],
)
def test_profile_rejects_invalid_control_values(field: str, value) -> None:
    with pytest.raises(GenerationProfileError, match=field):
        make_profile(**{field: value})


def test_profile_store_saves_and_loads_profiles(tmp_path: Path) -> None:
    path = tmp_path / "settings" / "generation-profiles.json"
    store = GenerationProfileStore.load(path)
    profile = make_profile()

    store.add(profile)
    store.save()
    restored = GenerationProfileStore.load(path)

    assert path.is_file()
    assert restored.profiles == {profile.profile_id: profile}
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["schema_version"] == GENERATION_PROFILE_SCHEMA_VERSION


def test_profile_store_rejects_duplicate_names_case_insensitively() -> None:
    store = GenerationProfileStore(Path("profiles.json"))
    store.add(make_profile(name="Dreamy lofi"))

    with pytest.raises(GenerationProfileError, match="already exists"):
        store.add(make_profile(name="DREAMY LOFI"))


def test_profile_store_updates_and_deletes_by_stable_id() -> None:
    store = GenerationProfileStore(Path("profiles.json"))
    profile = make_profile()
    store.add(profile)
    updated = replace(profile, name="Night drive")

    store.update(updated)

    assert store.profiles[profile.profile_id].name == "Night drive"
    assert store.delete(profile.profile_id)
    assert not store.delete(profile.profile_id)


def test_profile_store_persists_and_clears_startup_default(tmp_path: Path) -> None:
    path = tmp_path / "profiles.json"
    store = GenerationProfileStore.load(path)
    profile = make_profile()
    store.add(profile)
    store.set_default(profile.profile_id)
    store.save()

    restored = GenerationProfileStore.load(path)
    assert restored.default_profile_id == profile.profile_id
    assert restored.delete(profile.profile_id)
    assert restored.default_profile_id is None
    restored.save()
    assert GenerationProfileStore.load(path).default_profile_id is None


def test_profile_store_rejects_unsupported_schema(tmp_path: Path) -> None:
    path = tmp_path / "profiles.json"
    path.write_text('{"schema_version": 99, "profiles": []}', encoding="utf-8")

    with pytest.raises(GenerationProfileError, match="schema version"):
        GenerationProfileStore.load(path)


def test_profile_store_rejects_duplicate_ids_in_file(tmp_path: Path) -> None:
    path = tmp_path / "profiles.json"
    record = make_profile().to_dict()
    path.write_text(
        json.dumps(
            {
                "schema_version": GENERATION_PROFILE_SCHEMA_VERSION,
                "profiles": [record, record],
            }
        ),
        encoding="utf-8",
    )

    with pytest.raises(GenerationProfileError, match="duplicate IDs"):
        GenerationProfileStore.load(path)


def test_legacy_profile_without_multi_tag_fields_remains_compatible() -> None:
    profile = make_profile().to_dict()
    profile.pop("source_tags")
    profile.pop("source_tag_mode")

    restored = GenerationProfile.from_dict(profile)

    assert restored.source_tag == "night"
    assert restored.source_tags == ()
    assert restored.source_tag_mode == "all"


def test_profile_round_trip_preserves_multiple_collection_filters() -> None:
    profile = make_profile(
        source_collection_ids=("collection-2", "collection-3"),
        source_collection_mode="all",
    )

    restored = GenerationProfile.from_dict(profile.to_dict())

    assert restored.source_collection_ids == ("collection-2", "collection-3")
    assert restored.source_collection_mode == "all"


def test_profile_rejects_duplicate_collection_ids_and_unknown_mode() -> None:
    with pytest.raises(GenerationProfileError, match="source_collection_ids"):
        make_profile(source_collection_ids=("Night", "night"))
    with pytest.raises(GenerationProfileError, match="source_collection_mode"):
        make_profile(source_collection_mode="xor")


def test_profile_rejects_duplicate_tags_and_unknown_match_mode() -> None:
    with pytest.raises(GenerationProfileError, match="duplicates"):
        make_profile(source_tags=("Night", "night"))
    with pytest.raises(GenerationProfileError, match="source_tag_mode"):
        make_profile(source_tag_mode="xor")


def test_profile_round_trip_preserves_category_mix_settings() -> None:
    profile = make_profile(
        settings=SequenceSettings(category_weights=(("Nature", 70), ("Abstract", 30)))
    )

    restored = GenerationProfile.from_dict(profile.to_dict())

    assert restored.settings.category_weights == (("Nature", 0.7), ("Abstract", 0.3))

def test_profile_round_trip_preserves_custom_output_resolution() -> None:
    profile = make_profile(settings=SequenceSettings(width=1080, height=1920))
    restored = GenerationProfile.from_dict(profile.to_dict())
    assert restored.settings.width == 1080
    assert restored.settings.height == 1920


def test_profile_round_trips_fixed_seed_preference() -> None:
    profile = GenerationProfile(name="Reproducible", fixed_seed=True)

    restored = GenerationProfile.from_dict(profile.to_dict())

    assert restored.fixed_seed is True
