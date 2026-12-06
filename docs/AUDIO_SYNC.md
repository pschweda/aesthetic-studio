# Audio synchronization cut planning

The audio synchronization planner converts an ideal, regular visual cut schedule
into cut positions that snap to nearby detected beat or onset events. It is a
pure planning step: it does not modify a timeline, choose media assets, or render
a video.

```python
from aesthetic_studio.audio import analyze_audio_file, plan_sync_cuts

analysis = analyze_audio_file(r"E:\\Aesthetic\\music\\YOUR_TRACK.mp3")
cuts = plan_sync_cuts(
    analysis,
    target_duration_seconds=60,
    interval_seconds=1.5,
    tolerance_seconds=0.18,
    min_gap_seconds=0.5,
)

for cut in cuts:
    print(cut.cut_time_seconds, cut.event_type, cut.is_snapped)
```

Each planned cut includes its requested time and selected time. When no eligible
event falls within the tolerance window, the requested time is retained. The
planner can filter by event type (for example, beats only or onsets only), uses
event strength to break equal-distance ties, avoids reusing the same event, and
enforces a minimum gap between neighboring cuts.

The first version deliberately keeps the planner separate from sequence
generation. A subsequent integration step can consume these cut points while
preserving clip source bounds, locked items and the exact project duration.
