# Audio-driven image motion planning

The generation layer can map a source-audio `VisualEmphasisPlan` onto still-image
items in a project without changing the timeline or invoking the renderer.

```python
from aesthetic_studio.audio import analyze_audio_energy
from aesthetic_studio.generation import (
    map_emphasis_to_image_motion,
    plan_visual_emphasis,
)
from aesthetic_studio.project import Timeline
from aesthetic_studio.rendering import render_timeline

timeline = Timeline.load(".local/projects/generated-sequence.json")
envelope = analyze_audio_energy(r"E:\\Aesthetic\\music\\YOUR_TRACK.mp3")
emphasis = plan_visual_emphasis(envelope)
curves = map_emphasis_to_image_motion(timeline, emphasis)
render_timeline(
    timeline,
    r".local/renders/audio-reactive.mp4",
    image_motion_curves={curve.item_id: curve for curve in curves},
)
```

Each returned `ImageMotionCurve` identifies an image timeline item and contains
normalized 0–1 emphasis samples whose timestamps are relative to that image's
overlapping soundtrack interval. Values between audio samples are linearly
interpolated. The mapping accounts for the soundtrack's project start and source
in-point. Images outside the soundtrack interval and all video items are omitted.

The emphasis source path must match exactly one soundtrack path in the project.
The complete mapped interval must be covered by the analysis document. This
Each curve can be passed to `build_ffmpeg_command` or `render_timeline` through
`image_motion_curves`, keyed by timeline item ID. For image items with an enabled
zoom or pan mode, FFmpeg scales the motion progress by the interpolated emphasis
intensity. The curve is sampled at output-frame resolution with a bounded filter
expression size. An image without a supplied curve retains its existing motion;
static images and video items are never changed. Curves must cover the complete
image duration and match the corresponding item ID. They remain transient render
inputs and are not persisted in timeline JSON.
