# Audio analysis

## Beat and onset detection

Beat and onset detection is an optional analysis step. Install the extra in the
project environment:

```powershell
python -m pip install -e ".[audio-analysis]"
```

The Python API returns a standalone `AudioAnalysis` document. It does not
modify the visual timeline or render a video:

```python
from aesthetic_studio.audio import analyze_audio_file

analysis = analyze_audio_file(r"E:\\Aesthetic\\music\\YOUR_TRACK.mp3")
analysis.save(".local/analysis/track-sync.json")

print(f"Tempo: {analysis.tempo_bpm or 'not estimated'} BPM")
print(f"Detected events: {len(analysis.events)}")
```

The detector currently emits:

- `beat`: beat-grid positions estimated by librosa's beat tracker.
- `onset`: detected local energy increases, which can include percussive hits
  between regular beats.

Timestamps are seconds from the start of the source file. Event IDs are stable
for the same source path, event type and timestamp, making repeated analysis
results straightforward to compare. Event strength is normalized against the
strongest onset-envelope value in the analyzed track; it is a relative measure,
not a perceptual loudness or calibrated confidence score.

This first slice deliberately does not infer downbeats, classify kick/snare
types, or align lyric words. Beat tracking can be ambiguous for syncopated,
ambient or rhythmically sparse music. Review and correction remain necessary.
The optional dependency is loaded only when detection is requested; importing
Aesthetic Studio and using its normal generation/rendering workflow does not
require librosa.


## Relative RMS energy envelope

The optional energy analyzer computes short-time root-mean-square (RMS)
amplitude samples from the same decoded mono waveform. Install the existing
`audio-analysis` extra; no additional dependency is introduced:

```python
from aesthetic_studio.audio import analyze_audio_energy

envelope = analyze_audio_energy(
    r"E:\\Aesthetic\\music\\YOUR_TRACK.mp3",
    hop_length=512,
)
for point in envelope.points[:5]:
    print(point.time_seconds, point.energy)
```

Each point contains a timestamp in source-audio seconds and an energy value
normalized from 0 to 1 against the strongest RMS frame in that track. A silent
track produces zero-valued samples. This is a relative within-track measure,
not LUFS, calibrated loudness, or a valid basis for comparing different tracks.
The immutable envelope is deliberately separate from `AudioAnalysis` event
timestamps and from the visual timeline; a later generation step can combine
energy with beat/onset and lyric events without conflating their meanings.

The analyzer validates its frame and hop lengths, source duration, sample
values and timestamp ordering. It loads librosa lazily, so core generation and
rendering remain usable without the optional dependency.
