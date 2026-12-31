# Audio synchronization cut planning

The audio synchronization planner converts an ideal, regular visual cut schedule
into cut positions that snap to nearby detected beat or onset events. It is a
pure planning step: it does not modify a timeline, choose media assets, or render
a video.

```python
from aesthetic_studio.audio import analyze_audio_file, plan_sync_cuts
from aesthetic_studio.audio.analysis import SyncEventType
from aesthetic_studio.generation import SequenceSettings, generate_sequence
from aesthetic_studio.text import import_lyrics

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

## Using lyric events for sequence cuts

Lyric phrase and word timestamps can also participate in the same cut planner.
The planner still uses a regular target interval and only snaps when a selected
event falls inside the configured tolerance window. This avoids creating a cut
for every word in a dense vocal passage.

```python
lyrics = import_lyrics("[00:02.08]First lyric line\n[00:04.06]Second lyric line")
analysis = lyrics.add_to_analysis(analysis)

settings = SequenceSettings(
    sync_interval_seconds=2.0,
    sync_tolerance_seconds=0.15,
    sync_min_gap_seconds=0.5,
    sync_event_types=(SyncEventType.LYRIC_PHRASE,),
)
timeline = generate_sequence(media_assets, 60, settings, audio_analysis=analysis)
```

Choose event types explicitly to control the visual cadence:

- Beats and onsets (the default): follow the musical rhythm.
- Lyric phrases: prefer lyric-line starts, producing less frequent vocal-aware changes.
- Lyric words: allow word starts to influence cuts when they are close to the target schedule.
- Combined types: pass any combination of beat, downbeat, onset, lyric phrase and lyric word events.

When combining event types, the planner selects the eligible event closest to each
requested cut; event strength breaks equal-distance ties. It never reuses an
event and continues to enforce the minimum cut gap. If no eligible event is
nearby, the requested cut time remains unchanged.

The lyric document must contain actual timestamps. Plain imported lyrics without
alignment do not produce timed sync events. Use the existing lyric alignment or
manual timing workflow before adding lyric events to the analysis.


## Beat-aware variable clip durations

This mode is separate from regular interval snapping. It searches for beat/onset
events inside the configured minimum and maximum duration window for each clip.
The closest eligible event to the midpoint target is selected; if none exists,
the midpoint is used. The final segment stays within bounds whenever the total
project duration permits.

## Multiple seeded renders

Use render with --variants N and --seed-start S to render N MP4 files from one
project. Each version preserves exact clip boundaries and durations, soundtrack,
text overlays, lyrics, transitions, output layout and project treatment. The
media library supplies replacement visuals; video source in-points and still
image motion are varied deterministically by seed. Output files use the suffix
-NNN-seed-S.mp4 (NNN is the one-based queue position). Existing files are not replaced unless --overwrite is supplied.


For CLI generation, pass --beat-aware-durations together with --audio. The
Generate tab exposes the same mode and analyzes the soundtrack asynchronously.
This mode is mutually exclusive with regular fixed-interval audio cut snapping.
