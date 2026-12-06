# Lyrics

Aesthetic Studio imports lyrics into a reusable document that is independent of
the visual timeline. This first slice supports plain text and LRC files/text.
It deliberately does not claim word-level alignment when the source contains
only line timestamps.

## Import

    from pathlib import Path
    from aesthetic_studio.text.lyrics import import_lyrics

    lyrics = import_lyrics(Path("lyrics.lrc").read_text(encoding="utf-8"))
    print(len(lyrics.lines))

Plain text creates ordered lyric lines and tokenized words without timestamps.
LRC input supports [mm:ss.xx] timestamps, metadata tags and multiple timestamps
on one line. Each timestamp becomes a separate lyric phrase event. An optional
offset_seconds shifts imported LRC timestamps; offsets that would move any
timestamp before zero are rejected.

## Timing semantics

- LRC timestamps apply to the lyric line/phrase, not to every word.
- Word tokens are retained in source order with stable IDs and optional start
  and end timestamps.
- No word timing is synthesized from line timing.
- LyricDocument.to_sync_events() exports only timestamps that actually exist.
- LyricDocument.add_to_analysis() returns a new AudioAnalysis containing
  imported phrase/word events while preserving the original musical events.

Word-level automatic alignment, editable GUI correction and timed lyric
rendering are subsequent implementation slices. Automatic alignment must
remain optional and should be treated as a draft, particularly for rap,
singing, backing vocals and heavily processed audio.
