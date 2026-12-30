# Desktop GUI

The desktop interface is an optional PySide6 application. Install it from the repository root:

```powershell
python -m pip install -e ".[gui]"
```

Launch it with:

```powershell
aesthetic-studio-gui
```

The application supports creating, opening and saving the existing versioned timeline JSON format. The sidebar follows the production workflow: **Music → Generate → Lyrics → Hooks → Text → Timeline → Render → Publishing**. **Media library** has its own button at the bottom of the sidebar, separate from the workflow. The media library browser:

- Without a saved startup choice it reads `.local/media-library.json` relative to the application's working directory. Use **Set as startup default** to remember the current media library.
- Use **Choose library…** to select another media-library JSON file.
- Use **Import folder…** to create or grow the selected library by recursively scanning a media folder. Imports are append-only: files already in the library are not rewritten, files absent from a later scan are not removed, and original media files are never moved or modified. Scanning runs in the background.
- Use **Refresh** after scanning or updating the library.
- Filter the view to all visual assets, images or videos, and narrow it by category or enabled/disabled status.
- The category choices are derived from the loaded library and refreshed when the library is reloaded; the selected category is retained when it remains available.
- Search across filenames, paths, categories, tags and stored technical metadata, including dimensions, duration, frame rate, codecs, format, audio properties and file size. Multiple search terms are combined with AND matching.
- Combine media type, one primary collection and any number of additional collection filters, category, availability and text search. Collection matching can require an asset to belong to any or all selected collections; the visible asset count reflects the combined result.
- Cached JPEG previews are read from `.local/thumbnails`. Missing image and video covers are generated automatically in the background when a library is opened, imported or refreshed. Existing covers are reused; failed covers can be retried with **Refresh**. Video covers require FFmpeg.
- Each tile shows the source filename, media type, dimensions, duration, file size and enabled state.

To populate the default library, run the existing CLI commands from the repository directory:

```powershell
aesthetic-studio scan "E:\Aesthetic\material"
aesthetic-studio thumbnails
```

PySide6 is an optional dependency; installing or using the CLI does not require the GUI extra. The Timeline tab provides a sequence-review and timing-editing workflow. Select a visual clip and use **Asset sizing** in the inspector to override the generation-wide fit mode for that clip only. The Text tab's editor is vertically scrollable so all text styling and animation controls remain accessible in shorter windows.


Mouse-wheel navigation follows the pointer, not keyboard focus. Scroll anywhere
in the active workspace (including its header) to move its main scroll area.
Hover a scrollable list, table, text field or timeline to scroll that area instead;
leaving it returns control to the workspace. A nested area without overflow does
not trap the wheel. Numeric inputs, sliders and closed dropdowns never change value
by scrolling. Open dropdown option lists and the timeline's Ctrl/Shift wheel
shortcuts retain their normal behavior.

## Generation settings

The **Generate** tab exposes the existing deterministic sequence generator:

- Select the soundtrack once in **Music** using **Browse…**, adjust the snippet and choose **Confirm music selection**; Generate uses the confirmed selection. The target length defaults to the full song; enter a shorter duration only when you want to trim the project.
- Choose a standard or custom output frame size: landscape 16:9 (1920×1080), portrait 9:16 (1080×1920), square 1:1 (1080×1080), classic 4:3 (1440×1080), classic portrait 3:4 (1080×1440), or custom dimensions. The selected width and height are stored in the generated timeline and generation profile and used for preview and export.\n- Set the target video share, separate video/image duration ranges, image motion and default asset fit mode (`cover`, `contain` or `stretch`).
- Configure the random seed, no-repeat window and optional per-asset reuse cap (zero means unlimited).
- Restrict generation to a primary collection plus additional selected collections, matching assets that belong to any or all selected collections. These source filters and their match mode are saved in generation profiles.
- Configure music volume and audio fades, plus visual fades applied to generated items.
- Set an optional crossfade duration between adjacent visuals. Crossfades are disabled by default; short segments automatically receive a shorter transition so the total project duration and soundtrack timing remain unchanged. The setting is stored in the timeline and generation profiles.
- Apply optional project-wide color brightness, contrast, saturation and gamma adjustments, Gaussian blur and temporal film grain. Neutral values disable each treatment. These settings are saved with the timeline and generation profile.
- Optionally enable **Align visual cuts to selected audio events**. No separate pre-generation sync run is required: Generate analyzes the selected soundtrack in the background and uses detected beats/onsets (or the chosen event types) to place cut boundaries near the requested intervals. This requires the optional `audio-analysis` dependency (`python -m pip install -e ".[audio-analysis]"`). Configure the requested cut interval, event snap tolerance and minimum cut spacing.
- Select the event source: beats and onsets (default), downbeats, lyric phrases, lyric words, beat-plus-lyric combinations or all event types. Cuts still follow the requested regular interval and snap only to nearby selected events within the configured tolerance; the application does not create a cut for every detected word.
- For lyric-aware generation, choose an optional UTF-8 `.lrc` or `.txt` file. Lyric phrase synchronization requires LRC line timestamps. Lyric word synchronization requires word-level timestamps, which can be created in the Lyrics tab using alignment and manual correction before generation; plain text and ordinary LRC imports do not invent word timings.
- When lyrics are supplied, the generated project stores the imported lyric document as well as using its known timestamps for synchronization. This lets you continue reviewing and correcting the lyrics in the Lyrics tab after generation.
- When audio synchronization is enabled, soundtrack analysis runs on a dedicated background thread. The Generate button is disabled and generation settings are temporarily locked while analysis runs; the interface remains responsive. The panel reports analysis failures and restores the controls when the task finishes. Closing the application waits for an active analysis to finish. The panel reports the estimated tempo and total event count after generation.
- Set the project name and output timeline JSON path.
- Mark a saved generation profile as the startup default to have it selected and applied automatically when the application opens. Soundtrack, lyric-file, target-length and output-path choices remain separate from the profile.

Generation reads the media library selected in the **Media library** tab and writes a normal versioned timeline project. The generated timeline becomes the active project in the main window. This step creates a timeline project; use the **Render** tab to export it to MP4.


## Visual effect layers

The Render tab includes a saved, ordered visual-effect stack. Add film grain, vignette, scanlines or chromatic aberration, set an intensity from 0 to 1, and choose the processing scope:

- **Footage only** applies the layer after clip assembly and existing project-wide image adjustments, but before text overlays.
- **Full composition (including text)** applies it after all text and lyric overlays have been drawn, so the treatment affects both the footage and typography.
- Layers are applied in their saved list order within each scope. Toggle, reorder or remove the selected layer; projects without effect layers render exactly as before.
- Film grain uses a per-layer seed, so a saved project produces repeatable grain patterns across renders. The existing project-wide color, blur and grain controls remain supported for backward compatibility.

These are non-destructive project settings. They are stored in the timeline JSON and included in both preview and final export. The current effect stack is global to the composition; it does not yet support independently keyframing effect intensity or masking an effect to a region.

## MP4 rendering

The **Render** tab renders the active project through the existing FFmpeg renderer:

- The output defaults to `.local/renders/<project-name>.mp4`; use **Browse…** to choose another destination.
- Existing output files are protected unless **Replace an existing output file** is enabled.
- The render timeout defaults to no time limit; enter a positive number of seconds to enforce one.
- Rendering runs on a background Qt thread so the interface remains responsive.
- An indeterminate activity bar is shown while rendering. It intentionally does not display a percentage because the current renderer does not expose frame-level progress.
- Choose **Cancel render** or **Cancel preview** to stop an active FFmpeg task. Cancellation terminates the encoder, removes its temporary output and preserves any previously completed export. Soundtrack analysis itself finishes before cancellation takes effect if it is already running.
- On success, the application reports the verified MP4 path, duration, resolution, file size and soundtrack presence. On failure, the renderer's diagnostic message is shown in the tab.

Enable **Use soundtrack energy to drive image zoom and pan** to make moving still-image clips respond to the selected soundtrack. This option requires exactly one soundtrack and the optional audio-analysis dependency (`python -m pip install -e ".[audio-analysis]"`). The renderer analyzes relative RMS energy in the background, then applies the resulting motion curves to zoom/pan clips fully covered by the soundtrack. Static images and video clips are not modified.

- **Motion strength** scales the resulting movement from 0% (no additional movement) to 200% (up to twice the analyzed intensity).
- **Motion sensitivity** controls how strongly quieter passages respond. Values above 1 increase the response to lower-energy passages; values below 1 emphasize only stronger passages.
- **Audio response** offers energy-only mode (the default), a weighted combination of energy and detected beats/transients, or beat/transient events only. Event modes use librosa's beat tracker and onset detector; downbeats are not inferred by the current detector.
- Combined and event-only modes compute RMS energy and beat/onset events from one decoded mono waveform, avoiding a second full soundtrack decode. Analysis and rendering run in the same background worker. Missing optional dependencies or invalid soundtrack coverage are reported as render errors; ordinary rendering remains available with the option disabled.

FFmpeg and FFprobe must both be installed and available on `PATH`. In-app playback preview and render cancellation are supported. Timed text overlays are supported by the renderer and can be authored in the Text tab.


## Text overlays

The **Text** tab manages timed text layers on the active project:

- Add, select, update and remove multiple text layers.
- Set text content, start time and duration in seconds.
- Set normalized horizontal/vertical position (0 is the left/top edge; 1 is the right/bottom edge).
- Choose from the installed font families in the font dropdown, or use **System default**. FFmpeg resolves the selected family to a concrete font file for export, including a deterministic system-font fallback when no family is selected. Configure font size, color, opacity and left/center/right alignment. Set independent fade-in and fade-out durations; their sum cannot exceed the text layer duration. The live preview reflects the selected timestamp within those fades. Use the native color picker instead of entering a hex value manually.
- Apply editable presets for centered titles, lower thirds, top-left labels, soft captions, brat-inspired lime cards, bold karaoke, TikTok captions, minimal subtitles, retro monospace, kinetic word slam, editorial collage, dreamy scroll and depth focus. Presets configure typography and optional animation without changing lyric timing. Use **Save as preset…** to name the current formatting and reuse it across projects and restarts. Saved presets include font, position, margins, colors, opacity, outline, box, fades, animations and the current group's ordered text effects (including enabled state, intensity and radius). Select the hook row to save or apply hook effects; otherwise the preset uses the animated text group. Applying a preset replaces only that group's effect stack immediately, even when the saved stack is empty. The layer text and start/duration remain unchanged; animations and fades are fitted to shorter target layers. Update the selected layer (or save hook style) to commit its formatting. Legacy presets without saved effects leave the current effects unchanged until you resave them. The preset file is `.local/text-style-presets.json`.
- The live preview follows a selectable timeline timestamp and updates as form values change, before committing the edit.
- Still-image clips are previewed from their source files. Video clips use cached thumbnails in `.local/thumbnails` when an asset ID is available; video playback is not part of this preview.
- Text layers must end within the visual clip duration; this is checked before an edit is applied.
- Changes update the active project, keep the Timeline and Render tabs synchronized, and mark the project as unsaved. Use **File → Save** to persist them.

The renderer draws layers in their project order. Optional text styling includes an outline width/color, a shadow with horizontal/vertical offsets and color, a rectangular background box with color, opacity and padding, and an independent full-frame background color/opacity for treatments such as brat-inspired lyric cards. These treatments are disabled by default. The live preview approximates these treatments; final font rasterization can differ slightly from FFmpeg. Fade-in and fade-out animations are supported by the renderer. Entrance and exit animations support directional slides, scale, pop, slam, bounce, drift and focus, with independent durations, configurable slide distance and adjustable intensity. The entrance-only typewriter mode progressively reveals characters over its configured duration and is limited to 200 characters per layer. The live preview approximates all these effects at the selected timestamp.


## Lyrics

The **Lyrics** tab imports a UTF-8 `.txt` lyric sheet or a timestamped `.lrc` file into the active project:

- Install the optional local transcription backend with `python -m pip install -e ".[transcription]"`.
- With exactly one soundtrack starting at zero, choose a Whisper model (tiny, base, small or medium) and select **Transcribe soundtrack**. Transcription runs in a background worker; the first run may download model weights.
- The resulting phrase text is placed in an editable transcript area. Correct misheard words, names, ad-libs and line breaks, then choose **Use corrected transcript** to apply it to the project. Existing lyrics are not replaced until you explicitly apply the reviewed draft.
- Transcription creates text only. Once the wording is corrected and applied, use **Align words to soundtrack** to estimate word-level timings.

- Use **Import lyrics…** to choose a file. UTF-8 byte-order marks are accepted.
- Plain-text files create ordered lyric lines without timestamps. LRC files preserve their supplied line timestamps.
- Each line is tokenized into words for later alignment, but import does not invent word-level timestamps.
- The line table shows each line's start time, text, word count and any known word timing.
- The word table lists every token with its line number and optional start/end times. Select a word to inspect or edit its timing.
- **Remove lyrics** clears the lyric document from the project.
- Lyrics are stored inside the timeline project JSON. Importing, aligning, manually editing or removing lyrics marks the project as modified; use **File → Save** to persist the change.

### Word-level alignment

- Select a project with exactly one soundtrack, then choose a WhisperX language code (for example `en` or `de`) and device (`cpu` by default; `cuda` when a compatible PyTorch/CUDA setup is installed).
- Install the optional backend with `python -m pip install -e ".[lyric-alignment]"`. The first run may download a language alignment model.
- Choose **Align words to soundtrack**. Audio analysis and forced alignment run in a background thread so the interface remains responsive.
- The current workflow requires the soundtrack to start at project time zero with no source in-point.
- The original lyric document is replaced only after the alignment operation completes successfully. Dependency, decoding or alignment errors leave the existing lyrics unchanged.
- The table reports how many words have both start and end timestamps. Words the aligner cannot time remain untimed.

### Manual word timing correction

- Select a word in the word table. Its current start and end values are loaded into the timing fields; untimed values remain blank.
- Enter both timestamps in seconds and choose **Apply word timing**. The interval must be finite, non-negative and have an end later than its start. When the project has one soundtrack, the interval must also fit within its duration.
- Choose **Clear word timing** to remove both timestamps from the selected word without removing or changing the word itself.
- Corrections preserve the lyric document, line and word IDs, update the active project immediately and mark it as modified. Use **File → Save** to persist them.

### Generate word-synchronized overlays

- After alignment and manual review, choose **Create word-synchronized text overlays** in the Lyrics tab.
- The application creates one timed text layer for each word with both a start and end timestamp. Untimed or partially timed words are skipped.
- Word times are translated from source-audio time to project time using the soundtrack's timeline start and source in-point. Words outside the selected soundtrack segment or visual timeline are rejected rather than silently shifted or clipped.
- Generated layers use a centered, white, 48-pixel default style near the lower portion of the frame. Open the **Text** tab to review and adjust their typography, position, color, styling and animations.
- Generating again refreshes the generated lyric-word layers while preserving manually authored text overlays. Stable word IDs are used to keep generated layer identities consistent.
- The generated layers are normal project text overlays. They render through the existing FFmpeg text renderer and are saved with the timeline project. No additional transcription or alignment dependency is needed at render time.

Forced alignment estimates where the supplied words occur; it does not transcribe the recording or verify that the supplied lyrics are correct. Review the timestamps, especially for rap, singing, backing vocals and heavily processed recordings. Alignment is a draft, not a guarantee. Manual corrections are source-audio-relative and can be used to repair missed, shifted or partially aligned words.


## Timeline overview and editing

The **Timeline** tab includes a horizontally and vertically scrollable graphical overview with a shared time ruler, time-scaled visual clip blocks, a dedicated **Text / Lyrics** track showing timed text overlays as purple blocks, and the soundtrack waveform on aligned tracks. Overlapping text layers are automatically packed into separate, numbered lanes; the vertical scrollbar becomes available when dense lyric tracks extend beyond the visible area, and selecting a layer reveals its lane while keeping already-visible layers in place. Click a text overlay block to open the Text tab and select that layer for editing; clicking also seeks the preview to that time. Overlay blocks remain read-only timeline indicators, and their content and timing are edited in the Text or Lyrics tabs. Hover over an overlay block to inspect its complete text and exact start, duration and end times, even when the block is too narrow to show its content. Use **+** and **−** to zoom around the current viewport center, hold **Ctrl** and use the mouse wheel to zoom around the pointer, or hold **Shift** and use the mouse wheel to scroll horizontally; choose **Fit** to show the full timeline or **Fit selection** to zoom to the selected clip or text overlay. **Follow playhead** keeps the playback position visible by scrolling only when it approaches a viewport edge; disable it when you prefer to navigate the timeline independently. At compact zoom, short clips use their sequence number instead of a truncated filename; hover over a clip to inspect its full filename, type, timing, lock state and video source in-point. Hover over the time ruler to inspect the exact timestamp under the pointer; click or drag along it to seek or scrub the playback preview; clicking a track lane or clip also seeks, and clicking a clip selects it in the inspector. A red playhead shows the current preview position and follows playback. Drag a clip body horizontally to reorder it; drag its left or right edge to adjust the adjacent timing boundary or duration. During edge dragging, a dashed preview shows the resulting clip geometry and a live label reports the exact start time or duration that will be applied; resize handles are disabled when the edit would ripple a locked clip, and hovering over an unavailable handle shows a forbidden cursor and explains the constraint; left-edge previews preserve the selected clip's duration while shifting its boundary and subsequent sequence. During clip-body dragging, a vertical insertion marker shows the proposed drop position; it turns red when the move would cross a locked clip boundary. Holding a clip drag within 36 pixels of either visible horizontal edge automatically scrolls the timeline in that direction; the drag preview tracks the scrolling content, and scrolling stops at the timeline boundary or when the pointer leaves the edge zone. The first soundtrack track is shown; its timeline start, source in-point and duration are respected. The clip table remains available for exact timing and lock-state inspection; selecting a clip in either the table or graphical timeline keeps its counterpart visible. Clip and text-overlay selection are synchronized, and focusing a text overlay reveals it without unnecessarily recentering an already visible region.
Tick spacing adapts to the current zoom level to keep time labels readable.

- Change the selected clip's duration and choose **Apply duration (ripple)**.
- Choose **Lock clip** or **Unlock clip** to protect or release the selected item during selected-range regeneration.
- The selected clip keeps its start position; every later visual clip shifts by the same duration difference.
- Fade settings are retained. A change that would make the combined fades longer than the clip is rejected.
- The soundtrack, text overlays, source in-points and other clip properties are preserved.
- Edits update the active project and mark it as unsaved. Use **File → Save** to persist them.

Lock state is saved with the project and is consumed by selected-range regeneration: locked items remain fixed while unlocked portions are regenerated. Graphical dragging respects the same lock boundaries as table-based reordering and ripple edits; an edit that would move or ripple a locked clip is rejected. This is an initial sequence editor, not a full nonlinear timeline. Playback preview is available in the Render tab; timeline seeking is enabled after a preview has been generated.


## Music trimming and audio synchronization

- In **Music**, browse for the original soundtrack. The full-song waveform loads
  in the background. Enter **Length** in seconds; drag the highlighted window
  across the song to reposition it while keeping its length, or adjust either
  edge to change the section and length. **Start** enables precise positioning.
- Use **Replay snippet** to hear the current selection and **Stop** to interrupt
  playback. **Full song** restores the entire recording.
- Use **Confirm music selection** before analyzing beats or generating a new
  timeline. A changed selection needs confirmation again. Confirming a shorter
  section saves a lossless WAV in `.local/music-trims`; the original is never
  modified. Keep the cached WAV if a saved project references it. A full-song
  confirmation uses the original file. Generate defaults to the full confirmed
  duration; beat analysis, lyrics transcription/alignment and exports use the
  same confirmed asset, with timestamps relative to its start. Existing projects
  are unchanged until regenerated; earlier corrected sync analyses are cleared
  when the selected asset changes.

### Audio synchronization event editing

The **Music** tab selects and analyzes a soundtrack in the background or opens an existing audio-analysis JSON document. Review the event table, select an event to edit its timestamp, type, strength, confidence or label, and use **Apply correction** to update it. Corrections retain the event ID and original provenance. **Add manual event** creates an event marked with manual provenance; **Delete selected** removes an event. Save the corrected analysis as a standalone JSON file.

In the **Generate** tab, enable audio synchronization and select that corrected analysis under **Corrected sync analysis**. Generation verifies that the analysis belongs to the selected soundtrack and covers the requested duration, then uses its edited events instead of running analysis again. If no corrected analysis is selected, the existing automatic analysis workflow is unchanged. Imported lyric timestamps are still added from the selected lyric document.


## Audio-reactive render settings and reusable profiles

The Generate tab's generation profiles include audio-reactive motion and color options:
enable flags, response strength, sensitivity, analysis source (energy, combined energy/events, or events only), and maximum brightness/saturation response. Saving a generation profile stores these options alongside the visual treatment controls.

Generated timelines carry the same options into the project. The Render tab restores them when a project is opened and edits them in the project model. These edits mark the project as unsaved; use **File → Save** to retain them. Preview and final export use the same render controls and effect-curve settings, so a preview reflects the current export configuration.

Projects created before these fields existed remain compatible. Audio-reactive effects default to disabled, while response values use the established defaults.


### Hook library

The **Hooks** workspace manages the hook library, templates and variable selection separately from the Text and Lyrics editors. Create
hooks manually or import UTF-8 JSON, CSV (comma or semicolon-separated, with a
`template` column) or TXT files (one hook per non-empty line). JSON imports can
also merge confirmed variable values. Importing a complete saved JSON library
restores its checked hooks into the active selection without unchecking existing
hooks, even if a hook already exists or its ID must be remapped. TXT, CSV and
lightweight JSON imports without saved selections leave the current checks alone.
Use **Open library** to switch to a complete saved library and restore its exact
selection (including an empty selection), render toggle and variable choices.
Use **Set as startup default** in Hooks to remember the open library across
restarts. The fallback library is `.local/hook-library.json`; edits and selection
changes are saved automatically, even when hook rendering is disabled.
**Save library as** writes a portable copy including the checked hooks.
A missing default library is initialized with 48 editable starter hooks, none
selected or enabled; use **Add starter hooks** to merge them into an existing
library. See the [Hook variable reference and import formats](HOOK_VARIABLES.md)
for exact identifiers and copyable JSON/CSV examples.

- Add a category, mood, platform and tags to each hook. Browse using the combined
  filters and search, sort by any metadata field, and check as many hooks as needed.
  Selections stay checked when hidden by filters. Select/deselect visible affects
  only the currently filtered entries. Use **Ready to render only** to show hooks
  without unresolved variables (particularly useful for the starter pack).
- Open **Variables…** to maintain reusable pools such as similar artist, mood,
  vibe, activity, genre, subgenre, instrument, time of day, setting, season,
  occasion, listener type, song title or artist name. Create custom variables as
  needed. Type one complete value and click **Add value** (or press Enter); each
  confirmed value is a separate list entry. Commas, slashes, ampersands,
  apostrophes and other punctuation are never treated as delimiters. Select a
  confirmed entry to replace or remove it. Check only the values that should
  participate in randomization; **Only highlighted** fixes the pool to one value,
  while **Select all** and **Deselect all** work on the whole pool. Unchecked
  values stay saved. With one hook and one checked value per referenced variable,
  the rendered text stays identical across variants. Save your changes to persist
  both the values and the checkboxes.
- Write a hook such as `You might like my music if you like [similar artist]` or
  `Music for [activity] with a [vibe] vibe`. Use the hook editor's variable picker
  to insert references, or type the bracketed variable name directly. The same
  pool is reused by every hook that references it; repeated use of a variable
  within one hook always resolves to the same value. A new named reference
  creates an empty pool if necessary. Check at least one value per referenced pool before rendering selected
  hooks, or deselect those hooks. All variable values and selection restrictions are stored in the library JSON.
- Older v1 hook libraries retain their text, metadata, style and selection: their
  per-hook `{slot}` templates are converted to bracketed references and
  candidates for matching names are merged into shared pools (legacy
  `{artist}` becomes `[similar artist]`). Existing files are updated only when
  saved; libraries with different candidate lists for the same old slot now
  deliberately share the combined pool.
- Set **Appearance & timing** once for the hook layer (font, size, color, position,
  start, duration, opacity, outline and background box). The default is a static
  full-video hook near the top of the frame. **Full video** starts the hook at 0
  seconds and extends it to the end of each generated video, regardless of the
  previously saved custom duration. Uncheck it to use custom start and duration.
  Hooks are composed above the normal
  animated text and are unaffected by its text-only effects. Whole-composition
  visual effects still apply. The selected style is stored in the hook library.
- In **Text**, a bold **Hook (shared style)** row appears below the Animated text
  rows when hooks are selected. It shows a representative sample, not a fixed
  render choice. Select it, change formatting or timing, and choose **Save hook style**;
  edit the actual templates in **Hooks**. The shared hook style applies to all
  randomly selected hooks. **Apply current style to all** only modifies animated
  text by default; check **Include hook in Apply current style to all** to explicitly
  include the shared hook style without changing its text or timing.
  **Save hook style** saves the current hook form immediately; leaving the Text
  workspace while the hook row is selected also saves valid changes so the render
  uses the displayed alignment.
  Hooks wrap at the left/right margins, keeping manual line breaks and splitting
  a single word if it cannot fit. Dynamic hook font size prefers the configured
  size with wrapping and only reduces it if the wrapped text cannot fit the margin
  box. Fixed font size remains fixed. This wrapping does not change lyric layers.
- **Animated text effects…** and **Hook text effects…** open independent ordered
  effect stacks. Hook effects are saved in the hook library; animated text effects
  stay with the project. Both stacks are applied to their own text in preview and
  renders. Typewriter animation is limited to 200 characters per resolved text layer.
- Enable **Include selected hooks in previews and renders** in Hooks (or
  **Include selected hooks** in Render) to use the pool. Preview
  and a single render each sample one hook. Bulk renders shuffle the selected hooks
  without replacement until each has been used, then reshuffle; variable values are
  sampled separately for each output. A preview is a random sample, not a guarantee
  of the next render's hook. Hooks never modify the saved timeline or its lyrics.
  In custom timing mode the chosen hook is clipped to the visual duration and
  omitted if its start is outside the video. Disable the checkbox to render exactly as before.

### Investigating unusually slow hook renders

The Render tab now reports the FFmpeg frame count, encoded video time, speed
and elapsed wall time while rendering. It distinguishes filter-graph preparation,
waiting for the first frame, active encoding and final FFprobe validation. If a
render is cancelled, the last status stays visible and can be copied.

On Windows, hook exports start with at most four filter/encoder workers and
two decoder workers per input. If FFmpeg has not produced a first frame after
35 seconds, the renderer terminates that attempt and retries once using a single
worker and uncached hook masks. The same text, timing, effects, dimensions and
encoding quality settings are retained. The retry has a 60-second first-frame
watchdog; an explicit shorter Render timeout still takes precedence. Once
encoding is underway, the startup watchdog no longer applies.

Use **Hook compatibility mode** in Render to start with the one-worker path
directly (also available on other OSes). It is selected automatically for the
rest of the session if a startup retry succeeds, including subsequent bulk
variants. The latest FFmpeg diagnostic line is shown while waiting for the first
frame. Cancellation, timeout and failed startup attempts preserve a local
diagnostic text file under `.local/render-diagnostics/` with the command,
filter graph, progress and last stderr lines. Review the file before sharing:
it contains local paths and filter settings. Existing exports are not replaced
unless the new render succeeds.

To compare the same local saved project without changing source files or exporting
permanent videos, run this from the repository root:

```powershell
python scripts/benchmark_hook_render.py "E:\Aesthetic\project.json" --timeout 120
```

It renders no hook, a static hook with no group effects, and the configured hook
at the project's actual dimensions and frame rate. It uses the startup-default
hook library unless you provide `--hook-library "path-to-library.json"`. A
selected hook is chosen with a fixed seed; supply `--hook-text "exact hook text"`
to repeat a particular hook. This isolates text-rendering overhead, not extra
GUI-only audio-reactive analysis or seeded visual-variant generation. Each case
has its own timeout. Use `--compatibility` to benchmark the one-worker path
directly for hook cases. The temporary MP4 exports are removed afterward.

## Publishing a weekly campaign without a server

The **Publishing** workspace uses platform-hosted release schedules rather than a local
timer. The computer must be online while uploading and scheduling, not at release time.
Native platform eligibility, account limits and processing still apply.

1. Import the rendered MP4/MOV files. Choose a unique campaign name (for example
   `nuv.paul — release week 01`), start date, days, weekdays, posting times and caption
   variations. The time zone defaults to Europe/Berlin; planned times are stored in UTC.
2. **Preview campaign**, then **Save preview to queue**. Two posts daily for seven days
   require 14 distinct videos and create 42 rows for three platforms.
3. Choose that campaign and the **YouTube** platform filter, then **Select all visible rows**.
   Connect the channel (see below), select **Schedule selected YouTube…**, review the actual
   titles, target channel, audience and other disclosure settings, and approve the upload.
   Aesthetic Studio uploads privately, receives a video ID, then sets the scheduled UTC
   publication time. It reads the schedule back from YouTube before marking the record complete.
   The title uses the first caption line (up to 100 characters), optionally prefixed by your
   artist name. Category is Music. Only approve a batch with shared audience/disclosure settings;
   split into smaller selections if the settings differ.
4. Choose **Native (IG/TikTok)**, select the visible rows, then **Native scheduling guide…**.
   The guide provides each file path, caption, exact time/time zone, and the platform scheduler
   link. It groups posts by platform. Use the site to upload, paste the caption, choose the
   account, set the date/time and confirm **Schedule**. Inspect the native calendar, then
   confirm the row and proceed to the next. Copy controls reduce repetitive entry.
   This is assisted scheduling, not automatic browser clicking or unofficial APIs. TikTok's
   documented native scheduling window is 15 minutes to 10 days ahead; availability can vary.
   Instagram uses Meta Business Suite. YouTube Studio can also be used manually via the guide.
5. The campaign summary counts hand-offs across all platforms. Only when every desired row
   is **Scheduled — API verified** or **Scheduled — user confirmed** is the hand-off complete.
   Verify each platform's calendar and processing before switching off. A hand-off is not a
   guarantee of eventual publication; claims, processing failures, or platform changes may
   prevent it. The app does not poll after shutdown.

### One-time YouTube setup

Use your own Google Cloud project, enable **YouTube Data API v3**, configure the OAuth consent
screen and create an OAuth client ID of type **Desktop app**. When using an external app in
testing mode, add your own Google account as an allowed test user. Download the credentials JSON
to a private location outside the repository. Never commit or share it.

After a normal Aesthetic Studio launch has created the Windows virtual environment, install
the optional dependencies once from the repository directory:

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[publishing]"
```

Open Publishing → **Connect YouTube…**, choose the JSON, and authorize the intended channel
in the browser. The connector uses the YouTube permission needed for uploads, schedule edits,
and channel verification. Access/refresh tokens stay in memory only; reconnect after an app
restart or when switching brands. The OAuth flow starts a temporary loopback listener for login
only; no hosting or persistent server is needed.

Official documentation:
- https://developers.google.com/youtube/data/guides/uploading_a_video
- https://developers.google.com/youtube/data/reference/rest/v3/videos
- https://developers.google.com/identity/protocols/oauth2/native-app
- https://ads.tiktok.com/business/de/blog/introducing-video-scheduler-now-you-can-plan-tiktoks-in-advance

### Resuming interrupted sessions

The existing local SQLite queue migrates automatically. **Local only** means nothing was sent.
**Upload outcome unknown** means an upload may exist in YouTube Studio: inspect the correct
channel, never blindly re-upload. **Private — not scheduled** retains its remote video ID;
select that row and retry scheduling the existing upload, not a new upload. **Verify in platform**
means a manual scheduling step was opened but not confirmed. Inspect the calendar before
continuing. The reset action requires explicit confirmation that no remote upload or schedule
exists and is unavailable for rows with known remote IDs. Only local unsent rows can be removed;
manage/cancel scheduled publications directly in the platform. API batches stop after the first
failure or on request after the current video. No past YouTube date is sent to the scheduling API,
which could otherwise publish immediately.
