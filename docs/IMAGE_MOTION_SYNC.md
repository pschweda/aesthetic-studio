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

timeline = Timeline.load(".local/projects/generated-sequence.json")
envelope = analyze_audio_energy(r"E:\\Aesthetic\\music\\YOUR_TRACK.mp3")
emphasis = plan_visual_emphasis(envelope)
curves = map_emphasis_to_image_motion(timeline, emphasis)
```

Each returned `ImageMotionCurve` identifies an image timeline item and contains
normalized 0–1 emphasis samples whose timestamps are relative to that image's
overlapping soundtrack interval. Values between audio samples are linearly
interpolated. The mapping accounts for the soundtrack's project start and source
in-point. Images outside the soundtrack interval and all video items are omitted.

The emphasis source path must match exactly one soundtrack path in the project.
The complete mapped interval must be covered by the analysis document. This
slice produces planning data only: existing static/zoom/pan behavior and FFmpeg
rendering are unchanged. The curves are not yet persisted in timeline JSON.
