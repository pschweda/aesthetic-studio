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
