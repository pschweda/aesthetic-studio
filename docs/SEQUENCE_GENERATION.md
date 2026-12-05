# Sequence generation

The sequence generator converts the local media library into a serializable visual timeline. It does not render media or add a soundtrack.

## Python API

```python
from aesthetic_studio.generation import SequenceSettings, generate_sequence
from aesthetic_studio.media.library import MediaLibrary

library = MediaLibrary.load(".local/media-library.json")
settings = SequenceSettings(
    video_ratio=0.8,
    video_min_seconds=0.5,
    video_max_seconds=1.8,
    image_min_seconds=2.0,
    image_max_seconds=4.0,
    no_repeat_window=2,
    seed=123,
)
timeline = generate_sequence(library.assets.values(), 180, settings)
timeline.save(".local/projects/visual-sequence.json")
```

## CLI

```powershell
aesthetic-studio generate --duration 60 --video-ratio 0.5 --seed 42
```

The command reads `.local/media-library.json` and writes `.local/generated-sequence.json` by default. Use `--library` and `--output` to override those paths.

## Selection rules

- Only enabled image and video assets whose source files currently exist are eligible.
- Videos must have a finite, positive probed duration. Audio assets are ignored.
- Video and image duration ranges are independent.
- `video_ratio` is the target share of total timeline duration occupied by video, not the share of item count. It is a target, so the final realized share can differ slightly due to segment lengths and final-item trimming.
- Video source in-points are sampled so the selected segment remains within the source duration. Sources shorter than the configured minimum can still be used at their full available duration.
- The no-repeat window excludes recently used assets when alternatives exist. If the eligible pool is smaller than the window, reuse is allowed rather than failing generation.
- The last item is shortened to end exactly at the requested target duration.
- The seed determines the random choices and stable generated identifiers. The same ordered library, seed and settings produce the same serialized timeline.

## Output

The generated `Timeline` contains visual `TimelineItem` records and output dimensions/frame rate. It does not include an `AudioTrack`; audio-duration matching will be introduced in the audio integration milestone.
