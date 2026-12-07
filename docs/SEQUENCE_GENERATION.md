# Sequence generation

The sequence generator converts the local media library into a serializable visual timeline. It does not render media. The CLI can attach a probed soundtrack after generation; the soundtrack duration is used as the default target duration.

## Python API

```python
from aesthetic_studio.audio import analyze_audio_file
from aesthetic_studio.generation import SequenceSettings, generate_sequence
from aesthetic_studio.media.library import MediaLibrary

library = MediaLibrary.load(".local/media-library.json")
settings = SequenceSettings(
    video_ratio=0.8,
    visual_coherence_weight=0.5,
    video_min_seconds=0.5,
    video_max_seconds=1.8,
    image_min_seconds=2.0,
    image_max_seconds=4.0,
    no_repeat_window=2,
    seed=123,
)
timeline = generate_sequence(library.assets.values(), 180, settings)

# Optional: snap visual boundaries to detected beats and onsets.
analysis = analyze_audio_file(r"E:\Aesthetic\music\YOUR_TRACK.mp3")
sync_settings = SequenceSettings(
    video_ratio=0.8,
    sync_interval_seconds=1.5,
    sync_tolerance_seconds=0.18,
    sync_min_gap_seconds=0.5,
    seed=123,
)
synced_timeline = generate_sequence(
    library.assets.values(), 180, sync_settings, audio_analysis=analysis
)
synced_timeline.save(".local/projects/synced-sequence.json")
timeline.save(".local/projects/visual-sequence.json")
```

## CLI

```powershell
aesthetic-studio generate --duration 60 --video-ratio 0.5 --visual-coherence-weight 0.5 --seed 42

# Optional audio-driven synchronization (requires: python -m pip install -e ".[audio-analysis]")
aesthetic-studio generate --audio "E:\Aesthetic\music\YOUR_TRACK.mp3" --sync-to-audio --sync-interval 1.5 --sync-tolerance 0.18 --sync-min-gap 0.5 --seed 42
```

The command reads `.local/media-library.json` and writes `.local/generated-sequence.json` by default. Use `--library` and `--output` to override those paths.

Generation can also be restricted to a named collection and one or more asset tags. The collection can be identified by its name or ID. Repeated `--tag` arguments use AND matching by default; use `--tag-mode any` for OR matching. Collection and tag filters are intersected:

```powershell
aesthetic-studio generate --audio "E:\\Aesthetic\\music\\YOUR_TRACK.mp3" --collection "Dreamy Nature" --tag nature --tag atmospheric --tag-mode all --seed 42

# Category mix (targets are normalized automatically)
aesthetic-studio generate --audio "E:\\Aesthetic\\music\\YOUR_TRACK.mp3" --category-weight Nature=50 --category-weight Abstract=30 --category-weight Anime=20 --seed 42
```

The desktop generation panel and CLI share the same source-filtering implementation. These filters select the eligible asset pool; they do not automatically classify media. An optional category mix targets category shares by item count, independent of how many source files each category contains. In the desktop panel, enter comma-separated values such as `Nature=50, Abstract=30, Anime=20`. In the CLI, repeat `--category-weight CATEGORY=WEIGHT`. Values are normalized automatically, so they do not need to sum to 100. Only listed categories are selected when a mix is active. Without a category mix, the existing unrestricted weighted selection is unchanged.


## CLI synchronization options

- `--sync-to-audio` enables beat/onset analysis of the same file supplied to `--audio`.
- `--sync-interval` sets the requested regular cut interval (default 1.5 seconds).
- `--sync-tolerance` sets how close a detected event must be to a requested boundary to snap it (default 0.15 seconds).
- `--sync-min-gap` sets the minimum allowed distance between planned cuts (default 0.25 seconds).
- Synchronization is opt-in and requires `python -m pip install -e ".[audio-analysis]"`. If no event is within tolerance, the regular boundary is retained.

## Selection rules

- Only enabled image and video assets whose source files currently exist are eligible.
- Videos must have a finite, positive probed duration. Audio assets are ignored.
- Video and image duration ranges are independent.
- `video_ratio` is the target share of total timeline duration occupied by video, not the share of item count. It is a target, so the final realized share can differ slightly due to segment lengths and final-item trimming.
- Video source in-points are sampled so the selected segment remains within the source duration. Sources shorter than the configured minimum can still be used at their full available duration.
- The no-repeat window excludes recently used assets when alternatives exist. If the eligible pool is smaller than the window, reuse is allowed rather than failing generation.
- The last item is shortened to end exactly at the requested target duration.
- With a category mix configured, category selection follows the requested normalized shares by item count. Asset count within a category does not increase that category's probability. The realized mix varies stochastically; image/video duration differences can make duration-weighted shares differ from item-count shares. If a category is absent from the currently selected media-type pool, that media type falls back to its available categories.
- The seed determines the random choices and stable generated identifiers. The same ordered library, seed and settings produce the same serialized timeline.
- `visual_coherence_weight` (0-1, default 0) adjusts candidate probabilities to prefer brightness and hue distributions similar to the previously selected asset. The distance combines normalized luminance difference and the square root of Jensen-Shannon divergence between the nine-bucket color distributions; the selection multiplier is `exp(-4 × weight × distance)`. Existing per-asset selection weights are multiplied by this factor.
- Visual coherence only affects a candidate when both the previously selected asset and candidate have valid descriptors for the current descriptor version. Missing, stale or malformed descriptors leave the original selection probabilities unchanged. Dominant-color labels are retained as metadata but are not yet used in this first scoring model.
- The default weight of zero preserves existing selection behavior. The option is available in the Python API, CLI and desktop generation panel, and is stored in reusable generation profiles.
- When an `AudioAnalysis` is supplied to `generate_sequence`, each visual segment ends at a detected beat/onset when one falls within the configured tolerance. `sync_interval_seconds` defines the regular requested cut interval.
- In synchronized mode, planned sync intervals replace the independent image/video duration ranges. This makes the visual boundaries follow the selected musical events rather than the normal randomized duration ranges.
- A synchronized video segment is only assigned to a source video long enough to contain the full segment. If no eligible video is available, an image is used when possible; generation fails clearly if no image fallback exists.
- The synchronized target duration cannot exceed the analyzed audio duration. Audio analysis remains optional; ordinary generation does not import or require librosa.

## Evaluating visual continuity

Compare a baseline project with a candidate generated using visual-coherence weighting. For a useful comparison, use the same media library, duration, media filters, sequence settings and seed; change only `visual_coherence_weight`. The two selection paths may diverge after a different asset is chosen, which is expected.

```powershell
aesthetic-studio evaluate-visual-coherence .local/baseline.json .local/coherent.json --library .local/media-library.json --json
```

The report measures adjacent, contiguous clip boundaries using the same versioned brightness and nine-bucket color descriptors used by selection. It reports mean, median, 95th-percentile and maximum distance, plus descriptor coverage for each project. It also reports asset-selection diversity: unique asset count, unique-asset ratio, repeated item count, maximum uses of one asset, and normalized Shannon entropy of the asset-use distribution. A higher unique-asset ratio means more distinct assets were selected relative to timeline length; normalized entropy approaches 1 when uses are evenly distributed among the selected assets and approaches 0 when a small number of assets dominate. These metrics describe selection variety, not semantic or perceptual variety. Lower mean distance indicates smaller descriptor changes between neighboring clips. The percentage improvement is relative to the baseline mean; it is unavailable when either project has no measurable transitions or the baseline mean is zero. Coverage is the share of contiguous clip boundaries for which both descriptors are valid. Boundaries with missing, stale or invalid descriptors are excluded and reduce coverage. This is a lightweight proxy for visual continuity, not a perceptual-quality score; it does not inspect rendered frames, motion, composition or semantic scene content.

## Benchmarking coherence weights

Run a reproducible sweep against the current media library without manually saving multiple project files:

```powershell
aesthetic-studio benchmark-visual-coherence --duration 180 --library .local/media-library.json --weights 0,0.25,0.5,0.75,1 --seed 42 --json
```

The command generates an in-memory sequence for each weight, keeping the seed, duration, library and other generation settings fixed. Weight 0 is mandatory and serves as the baseline. The report includes each sequence's descriptor coverage, adjacent-distance statistics and asset-selection diversity metrics, plus mean-distance change and percentage improvement relative to weight 0. No project files are written. Use the same options when repeating a sweep; this isolates the effect of the coherence weight, although later selections can diverge because earlier choices change the candidate context. The result is a descriptor-based experiment, not a perceptual-quality judgment. Ensure the library has current visual descriptors first by running `aesthetic-studio analyze-visuals`.

For a more robust comparison, run the same weight sweep across multiple seeds:

```powershell
aesthetic-studio benchmark-visual-coherence --duration 180 --library .local/media-library.json --weights 0,0.25,0.5,0.75,1 --seeds 42,43,44,45,46 --json
```

When `--seeds` is supplied, the benchmark runs a complete weight sweep for each seed and reports the average metrics, mean and median improvement, and standard deviation of improvement across seeds. Per-seed results remain available in each weight's `seed_results` array. The existing `--seed` option remains supported for a single-seed run; do not pass both options. Reusing the same seed list makes the experiment reproducible.

Useful controls include `--video-ratio`, `--video-min`, `--video-max`, `--image-min`, `--image-max`, `--no-repeat-window` and `--max-asset-reuses`.

## Output

The generated `Timeline` contains visual `TimelineItem` records and output dimensions/frame rate. When `--audio` is supplied, the CLI probes the music file, uses its duration unless `--duration` is specified, and attaches an `AudioTrack` with the requested volume and fade settings. The current workflow can trim a soundtrack to a shorter target but does not loop it. Audio-driven beat/onset alignment is available through the Python API and the `generate --sync-to-audio` CLI option. The CLI analyzes the soundtrack supplied with `--audio`; install the optional `audio-analysis` extra first. The desktop controls will be connected in a subsequent step.
