# Lyrics

Aesthetic Studio imports lyrics into a reusable document that is independent of
the visual timeline. Plain text and LRC lyric content are supported.

## Import

    from pathlib import Path
    from aesthetic_studio.text.lyrics import import_lyrics

    lyrics = import_lyrics(Path("lyrics.lrc").read_text(encoding="utf-8"))
    print(len(lyrics.lines))

Plain text creates ordered lyric lines and tokenized words without timestamps.
LRC input supports [mm:ss.xx] timestamps, metadata tags and multiple
timestamps on one line. Each timestamp becomes a separate lyric phrase event.
An optional offset_seconds shifts imported LRC timestamps; offsets that would
move any timestamp before zero are rejected.

## Automatic transcription

Install the optional local speech-to-text backend:

    python -m pip install -e ".[transcription]"

In the Lyrics tab, choose a Whisper model and select **Transcribe soundtrack**.
The transcription runs in a background worker and uses the project's single
soundtrack, which must start at zero with no source in-point. The first run may
download model weights. Available models are tiny, base, small, medium, large-v1, large-v2, large-v3
and large-v3-turbo. The existing base selection remains the default; choosing
an advanced model is entirely optional. Larger models can require substantially
more memory and may take longer, particularly on CPU. Large-v3-turbo is an
optimized large model designed to run considerably faster than full large while
retaining similar recognition quality. Each selected model is downloaded only
when first used and then cached locally.

Whisper returns phrase segments as editable plain text. Review and correct
names, slang, ad-libs, repeated words and line breaks in the transcript editor,
then explicitly apply the corrected transcript to the project. Transcription
does not overwrite existing lyrics automatically and does not create word
timestamps. After applying the corrected text, use word-level forced alignment
below to estimate word timings.

Automatic speech recognition is a draft, not an authoritative lyric source.
Singing, rap, backing vocals, overlapping voices, vocal effects and instrumental
bleed can produce omissions or substitutions. Always check the words against
the recording before alignment and rendering.

## Word-level forced alignment

Install the optional backend:

    python -m pip install -e ".[lyric-alignment]"

Then align user-supplied lyrics against the matching soundtrack:

    from aesthetic_studio.audio import analyze_audio_file
    from aesthetic_studio.text.alignment import align_lyrics_to_audio

    analysis = analyze_audio_file("track.wav")
    aligned_lyrics = align_lyrics_to_audio(
        lyrics,
        analysis,
        language_code="en",
        device="cpu",
    )

WhisperX performs forced alignment: it estimates where the supplied words occur
in the audio. It does not transcribe the track or verify that the supplied
lyrics are correct. Choose a language code supported by an installed
WhisperX alignment model. The first use may download model weights; CPU works
but can be substantially slower than a compatible GPU.

The operation returns a new lyric document and preserves line/word IDs. It
does not mutate the source lyrics or audio analysis. Words the aligner cannot
time remain untimed. The adapter disables interpolation so missing word
timestamps are not fabricated. If the aligner's token sequence differs from
the supplied lyric tokens, the operation fails without applying partial
results.

Treat all automatic timestamps as a draft. Rap, singing, backing vocals,
overlapping voices, heavy effects and instrumental interference can reduce
alignment quality. Listen and correct the result before rendering.

## Project persistence

Lyric documents can be stored directly in a timeline project. The project JSON
preserves the lyric document ID, source format, import offset, line/word IDs,
text and any available timestamps:

    from aesthetic_studio.project import Timeline
    from aesthetic_studio.text.lyrics import import_lyrics

    timeline = Timeline(lyrics=import_lyrics("First line\nSecond line"))
    timeline.save(".local/projects/song.json")
    reopened = Timeline.load(".local/projects/song.json")
    lyrics = reopened.lyrics

Timeline schema version 2 adds the optional `lyrics` field. Existing version 1
projects continue to load and are upgraded in memory; saving writes version 2.
Projects without lyrics store `null` and remain valid.

## Timing semantics

- LRC timestamps apply to the lyric line/phrase, not to every word.
- Word tokens are retained in source order with stable IDs and optional start
  and end timestamps.
- No word timing is synthesized from line timing.
- LyricDocument.to_sync_events() exports only timestamps that actually exist.
- LyricDocument.add_to_analysis() returns a new AudioAnalysis containing
  imported phrase/word events while preserving the original musical events.
