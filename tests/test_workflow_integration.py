"""Cross-component tests for the saved project workflow."""

from __future__ import annotations

from pathlib import Path

from PIL import Image

from aesthetic_studio.audio import create_soundtrack_track
from aesthetic_studio.generation import (
    SequenceSettings,
    generate_sequence,
    regenerate_selected_range,
)
from aesthetic_studio.media.library import MediaLibrary
from aesthetic_studio.media.models import MediaAsset, MediaKind
from aesthetic_studio.project.models import Timeline
from aesthetic_studio.rendering import build_ffmpeg_command


def test_generate_save_regenerate_and_build_render_command(tmp_path: Path) -> None:
    """Exercise media library, sequence, soundtrack, project and renderer boundaries."""
    image_paths = [tmp_path / f"visual-{index}.png" for index in range(4)]
    assets = []
    for index, image_path in enumerate(image_paths):
        Image.new("RGB", (320, 180), color=(index * 40, 80, 120)).save(image_path)
        assets.append(
            MediaAsset(
                asset_id=f"image-{index}",
                path=str(image_path.resolve()),
                kind=MediaKind.IMAGE,
                file_size_bytes=image_path.stat().st_size,
                width=320,
                height=180,
            )
        )

    library_path = tmp_path / "media-library.json"
    library = MediaLibrary()
    library.add_assets(assets)
    library.save(library_path)
    loaded_library = MediaLibrary.load(library_path)
    assert set(loaded_library.assets) == {asset.asset_id for asset in assets}

    soundtrack_path = tmp_path / "soundtrack.wav"
    soundtrack_path.write_bytes(b"test audio placeholder")
    audio_asset = MediaAsset(
        asset_id="soundtrack",
        path=str(soundtrack_path.resolve()),
        kind=MediaKind.AUDIO,
        file_size_bytes=soundtrack_path.stat().st_size,
        duration_seconds=8.0,
        audio_codec="pcm_s16le",
        audio_sample_rate=44100,
        audio_channels=2,
        has_audio=True,
    )
    soundtrack = create_soundtrack_track(audio_asset, volume=0.8, fade_in_seconds=0.25)

    settings = SequenceSettings(
        image_min_seconds=2.0,
        image_max_seconds=2.0,
        video_ratio=0.0,
        seed=17,
        width=320,
        height=180,
        frame_rate=10,
    )
    timeline = generate_sequence(loaded_library.assets.values(), 8.0, settings)
    timeline.audio_tracks.append(soundtrack)
    assert len(timeline.items) == 4
    assert timeline.duration_seconds == 8.0

    # Keep one selected clip fixed while regenerating the clips around it.
    timeline.items[1].locked = True
    locked_anchor = timeline.items[1]
    regenerated = regenerate_selected_range(
        timeline,
        loaded_library.assets.values(),
        1,
        3,
        settings,
    )

    assert regenerated.items[1] == locked_anchor
    assert regenerated.audio_tracks == timeline.audio_tracks
    assert regenerated.duration_seconds == timeline.duration_seconds
    assert all(
        current.start_seconds == previous.end_seconds
        for previous, current in zip(regenerated.items, regenerated.items[1:], strict=False)
    )

    project_path = tmp_path / "workflow-project.json"
    regenerated.save(project_path)
    restored = Timeline.load(project_path)
    assert restored.to_dict() == regenerated.to_dict()

    command = build_ffmpeg_command(
        restored,
        tmp_path / "workflow-render.mp4",
        ffmpeg_path="ffmpeg",
    )
    assert command.duration_seconds == 8.0
    assert "[aout]" in command.filter_complex
    input_paths = [
        command.arguments[index + 1]
        for index, argument in enumerate(command.arguments[:-1])
        if argument == "-i"
    ]
    assert str(soundtrack_path.resolve()) in input_paths
    assert input_paths[-1] == str(soundtrack_path.resolve())
    assert "[4:a]atrim=duration=8" in command.filter_complex
    assert len(input_paths) == len(restored.items) + 1
    assert "-an" not in command.arguments
    assert len([item for item in restored.items if item.locked]) == 1
