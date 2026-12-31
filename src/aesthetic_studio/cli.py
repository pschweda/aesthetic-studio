"""Command-line entry point for Aesthetic Studio."""

from __future__ import annotations

import argparse
import json
import math
from collections.abc import Sequence
from dataclasses import asdict, replace
from pathlib import Path
from statistics import mean, median, pstdev

from aesthetic_studio.audio import (
    AudioAnalysisDependencyError,
    AudioDetectionError,
    MusicIntegrationError,
    analyze_audio_file,
    create_soundtrack_track,
    load_music_asset,
)
from aesthetic_studio.generation import (
    RangeRegenerationError,
    SequenceGenerationError,
    SequenceSettings,
    compare_visual_coherence,
    evaluate_visual_sequence,
    generate_sequence,
    generate_visual_variants,
    regenerate_selected_range,
)
from aesthetic_studio.generation.source_filter import filter_source_assets
from aesthetic_studio.generation.visual_evaluation import VisualCoherenceEvaluationError
from aesthetic_studio.media.library import MediaLibrary, MediaLibraryError
from aesthetic_studio.media.models import MediaKind
from aesthetic_studio.media.scanner import scan_media
from aesthetic_studio.media.thumbnails import ThumbnailError, create_thumbnail
from aesthetic_studio.media.validation import validate_assets
from aesthetic_studio.media.visual_analysis import (
    VISUAL_ANALYSIS_VERSION,
    VisualAnalysisError,
    analyze_visual_asset,
)
from aesthetic_studio.project.models import (
    Timeline,
    TimelineFileError,
    TimelineValidationError,
)
from aesthetic_studio.rendering import FFmpegRenderError, render_timeline


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="aesthetic-studio",
        description="Inspect, manage and generate sequences from media assets.",
    )
    commands = parser.add_subparsers(dest="command", required=True)

    scan_parser = commands.add_parser("scan", help="Scan a file or directory for media assets.")
    scan_parser.add_argument("path", help="File or directory to scan.")
    scan_parser.add_argument(
        "--no-recursive", action="store_true", help="Only inspect direct children."
    )
    scan_parser.add_argument("--library", default=".local/media-library.json")
    scan_parser.add_argument("--json", action="store_true", help="Print the result as JSON.")

    thumbnail_parser = commands.add_parser(
        "thumbnails", help="Generate preview thumbnails for image and video assets."
    )
    thumbnail_parser.add_argument("--library", default=".local/media-library.json")
    thumbnail_parser.add_argument("--output-dir", default=".local/thumbnails")
    thumbnail_parser.add_argument("--size", default="320x320")
    thumbnail_parser.add_argument("--force", action="store_true")
    thumbnail_parser.add_argument("--json", action="store_true")

    visual_parser = commands.add_parser(
        "analyze-visuals", help="Analyze brightness and color descriptors for visual assets."
    )
    visual_parser.add_argument("--library", default=".local/media-library.json")
    visual_parser.add_argument(
        "--ffmpeg", help="Explicit FFmpeg executable path for video sampling."
    )
    visual_parser.add_argument(
        "--force", action="store_true", help="Re-analyze assets with current descriptors."
    )
    visual_parser.add_argument("--json", action="store_true")

    evaluation_parser = commands.add_parser(
        "evaluate-visual-coherence",
        help="Compare adjacent visual continuity in two generated timeline projects.",
    )
    evaluation_parser.add_argument("baseline", help="Baseline timeline project JSON.")
    evaluation_parser.add_argument("candidate", help="Candidate timeline project JSON.")
    evaluation_parser.add_argument("--library", default=".local/media-library.json")
    evaluation_parser.add_argument("--json", action="store_true")

    benchmark_parser = commands.add_parser(
        "benchmark-visual-coherence",
        help="Generate and compare sequences across visual-coherence weights.",
    )
    benchmark_parser.add_argument("--duration", type=float, required=True)
    benchmark_parser.add_argument(
        "--weights",
        default="0,0.25,0.5,0.75,1",
        help="Comma-separated weights in [0, 1]; must include 0 as the baseline.",
    )
    benchmark_parser.add_argument("--library", default=".local/media-library.json")
    benchmark_parser.add_argument("--seed", type=int, default=0)
    benchmark_parser.add_argument(
        "--seeds",
        help="Optional comma-separated list of random seeds for an aggregated benchmark.",
    )
    benchmark_parser.add_argument("--video-ratio", type=float, default=0.5)
    benchmark_parser.add_argument("--video-min", type=float, default=0.5)
    benchmark_parser.add_argument("--video-max", type=float, default=2.0)
    benchmark_parser.add_argument("--image-min", type=float, default=2.0)
    benchmark_parser.add_argument("--image-max", type=float, default=5.0)
    benchmark_parser.add_argument("--no-repeat-window", type=int, default=1)
    benchmark_parser.add_argument("--max-asset-reuses", type=int)
    benchmark_parser.add_argument("--json", action="store_true")

    validate_parser = commands.add_parser(
        "validate", help="Check library records against source files."
    )
    validate_parser.add_argument("--library", default=".local/media-library.json")
    validate_parser.add_argument("--json", action="store_true")

    generate_parser = commands.add_parser(
        "generate", help="Generate a mixed image/video timeline from the media library."
    )
    generate_parser.add_argument(
        "--duration",
        type=float,
        help="Target duration in seconds; defaults to the soundtrack duration.",
    )
    generate_parser.add_argument(
        "--audio", help="Music file to attach as the soundtrack and use for target duration."
    )
    generate_parser.add_argument("--audio-volume", type=float, default=1.0)
    generate_parser.add_argument("--audio-fade-in", type=float, default=0.0)
    generate_parser.add_argument("--audio-fade-out", type=float, default=0.0)
    generate_parser.add_argument(
        "--sync-to-audio", action="store_true",
        help="Analyze the soundtrack and align visual cuts to detected beats and onsets.",
    )
    generate_parser.add_argument("--sync-interval", type=float, default=1.5)
    generate_parser.add_argument("--sync-tolerance", type=float, default=0.15)
    generate_parser.add_argument("--sync-min-gap", type=float, default=0.25)
    generate_parser.add_argument(
        "--beat-aware-durations", action="store_true",
        help=(
            "Choose variable clip durations near musical events within the "
            "image/video duration ranges."
        ),
    )
    generate_parser.add_argument(
        "--visual-fade-in", type=float, default=0.0,
        help="Fade each visual item in from black, in seconds.",
    )
    generate_parser.add_argument(
        "--visual-fade-out", type=float, default=0.0,
        help="Fade each visual item out to black, in seconds.",
    )
    generate_parser.add_argument(
        "--transition-duration", type=float, default=0.0,
        help="Crossfade adjacent visual items over this many seconds; zero keeps hard cuts.",
    )
    generate_parser.add_argument(
        "--color-brightness", type=float, default=0.0,
        help="Color brightness adjustment (-1 to 1; zero is neutral).",
    )
    generate_parser.add_argument(
        "--color-contrast", type=float, default=1.0,
        help="Color contrast multiplier (0 to 2; one is neutral).",
    )
    generate_parser.add_argument(
        "--color-saturation", type=float, default=1.0,
        help="Color saturation multiplier (0 to 3; one is neutral).",
    )
    generate_parser.add_argument(
        "--color-gamma", type=float, default=1.0,
        help="Color gamma adjustment (0.1 to 10; one is neutral).",
    )
    generate_parser.add_argument(
        "--blur", dest="blur_sigma", type=float, default=0.0,
        help="Gaussian blur sigma (0 disables blur; maximum 10).",
    )
    generate_parser.add_argument(
        "--grain", dest="grain_strength", type=float, default=0.0,
        help="Temporal film grain strength (0 disables grain; maximum 100).",
    )
    generate_parser.add_argument("--library", default=".local/media-library.json")
    generate_parser.add_argument(
        "--collection", help="Restrict sources to a collection name or ID."
    )
    generate_parser.add_argument(
        "--tag", action="append", default=[],
        help="Require a source tag; repeat to select multiple tags.",
    )
    generate_parser.add_argument(
        "--tag-mode", choices=("all", "any"), default="all",
        help="Match all selected tags (default) or any selected tag."
    )
    generate_parser.add_argument("--output", default=".local/generated-sequence.json")
    generate_parser.add_argument(
        "--video-ratio",
        type=float,
        default=0.5,
        help="Target video share by duration (0-1).",
    )
    generate_parser.add_argument("--video-min", type=float, default=0.5)
    generate_parser.add_argument("--video-max", type=float, default=2.0)
    generate_parser.add_argument("--image-min", type=float, default=2.0)
    generate_parser.add_argument("--image-max", type=float, default=5.0)
    generate_parser.add_argument("--no-repeat-window", type=int, default=1)
    generate_parser.add_argument(
        "--category-weight",
        action="append",
        default=[],
        metavar="CATEGORY=WEIGHT",
        help="Target category share by item count; repeat for each category.",
    )
    generate_parser.add_argument(
        "--visual-coherence-weight",
        type=float,
        default=0.0,
        help="Prefer assets visually similar to the previous clip (0 disables; 1 is strongest).",
    )
    generate_parser.add_argument(
        "--max-asset-reuses",
        type=int,
        help="Maximum number of times one source asset may appear; unlimited by default.",
    )
    generate_parser.add_argument("--seed", type=int, default=0)
    generate_parser.add_argument("--width", type=int, default=1920)
    generate_parser.add_argument("--height", type=int, default=1080)
    generate_parser.add_argument("--frame-rate", type=float, default=30.0)
    generate_parser.add_argument(
        "--fit-mode", choices=("cover", "contain", "stretch"), default="cover"
    )
    generate_parser.add_argument(
        "--image-motion",
        choices=(
            "static", "random", "zoom-in", "zoom-out",
            "pan-left", "pan-right", "pan-up", "pan-down",
        ),
        default="static",
        help="Apply static, random, zoom or directional pan motion to still images.",
    )
    generate_parser.add_argument("--name", default="Generated sequence")
    generate_parser.add_argument(
        "--json", action="store_true", help="Print the generated timeline summary as JSON."
    )
    regenerate_parser = commands.add_parser(
        "regenerate",
        help="Regenerate an inclusive range of timeline items while retaining locked clips.",
    )
    regenerate_parser.add_argument("project", help="Timeline project JSON file.")
    regenerate_parser.add_argument(
        "--from-item", type=int, required=True, help="First selected item (one-based, inclusive)."
    )
    regenerate_parser.add_argument(
        "--to-item", type=int, required=True, help="Last selected item (one-based, inclusive)."
    )
    regenerate_parser.add_argument("--library", default=".local/media-library.json")
    regenerate_parser.add_argument(
        "--output", help="Destination project JSON; defaults to a separate -regenerated file."
    )
    regenerate_parser.add_argument(
        "--overwrite", action="store_true", help="Allow replacing an existing destination file."
    )
    regenerate_parser.add_argument("--video-ratio", type=float, default=0.5)
    regenerate_parser.add_argument("--video-min", type=float, default=0.5)
    regenerate_parser.add_argument("--video-max", type=float, default=2.0)
    regenerate_parser.add_argument("--image-min", type=float, default=2.0)
    regenerate_parser.add_argument("--image-max", type=float, default=5.0)
    regenerate_parser.add_argument("--no-repeat-window", type=int, default=1)
    regenerate_parser.add_argument("--max-asset-reuses", type=int)
    regenerate_parser.add_argument("--seed", type=int, default=0)
    regenerate_parser.add_argument(
        "--fit-mode", choices=("cover", "contain", "stretch"), default="cover"
    )
    regenerate_parser.add_argument(
        "--image-motion",
        choices=(
            "static", "random", "zoom-in", "zoom-out",
            "pan-left", "pan-right", "pan-up", "pan-down",
        ),
        default="static",
    )
    regenerate_parser.add_argument("--visual-fade-in", type=float, default=0.0)
    regenerate_parser.add_argument("--visual-fade-out", type=float, default=0.0)
    regenerate_parser.add_argument("--json", action="store_true")

    replace_parser = commands.add_parser(
        "replace", help="Replace one visual timeline item with an asset from the media library."
    )
    replace_parser.add_argument("project", help="Timeline project JSON file.")
    replace_parser.add_argument(
        "--item", type=int, required=True, help="One-based timeline item number."
    )
    replace_parser.add_argument(
        "--asset-id", required=True, help="Replacement media library asset ID."
    )
    replace_parser.add_argument("--library", default=".local/media-library.json")
    replace_parser.add_argument(
        "--source-in",
        type=float,
        help="Video source in-point in seconds (defaults to 0).",
    )
    replace_parser.add_argument(
        "--output",
        help="Destination project JSON; defaults to a separate -replaced file.",
    )
    replace_parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Allow replacing an existing destination file.",
    )
    replace_parser.add_argument("--json", action="store_true")

    for command_name, action in (("lock", "Lock"), ("unlock", "Unlock")):
        lock_parser = commands.add_parser(
            command_name,
            help=f"{action} one visual item in the saved timeline project.",
        )
        lock_parser.add_argument("project", help="Timeline project JSON file.")
        lock_parser.add_argument(
            "--item", type=int, required=True, help="One-based timeline item number."
        )
        lock_parser.add_argument(
            "--output",
            help="Destination project JSON; defaults to a separate -lock-updated file.",
        )
        lock_parser.add_argument(
            "--overwrite",
            action="store_true",
            help="Allow replacing an existing destination file.",
        )
        lock_parser.add_argument("--json", action="store_true")

    inspect_parser = commands.add_parser(
        "inspect", help="Inspect the contents and timing of a saved timeline project."
    )
    inspect_parser.add_argument("project", help="Timeline project JSON file.")
    inspect_parser.add_argument("--json", action="store_true")

    render_parser = commands.add_parser(
        "render", help="Render a saved timeline project to an MP4 video."
    )
    render_parser.add_argument("project", help="Timeline project JSON file.")
    render_parser.add_argument(
        "--output",
        help="MP4 destination; defaults to .local/renders/<project-name>.mp4.",
    )
    render_parser.add_argument(
        "--overwrite", action="store_true", help="Replace an existing output file."
    )
    render_parser.add_argument(
        "--timeout",
        type=float,
        help="Optional maximum render time in seconds; no timeout by default.",
    )
    render_parser.add_argument("--ffmpeg", help="Explicit FFmpeg executable path.")
    render_parser.add_argument("--ffprobe", help="Explicit FFprobe executable path.")
    render_parser.add_argument(
        "--variants", type=int, default=1,
        help="Render multiple seeded visual variants with identical timing and overlays.",
    )
    render_parser.add_argument(
        "--seed-start", type=int, default=0,
        help="First seed used by --variants.",
    )
    render_parser.add_argument(
        "--library", default=".local/media-library.json",
        help="Media library for selecting variant visuals.",
    )
    render_parser.add_argument("--json", action="store_true")

    return parser


def _load_library(path: str) -> MediaLibrary:
    return MediaLibrary.load(path)


def _run_evaluate_visual_coherence(args: argparse.Namespace) -> int:
    try:
        baseline = Timeline.load(args.baseline)
        candidate = Timeline.load(args.candidate)
        library = _load_library(args.library)
        report = compare_visual_coherence(
            baseline, candidate, library.assets.values()
        ).to_dict()
    except (
        MediaLibraryError,
        TimelineFileError,
        TimelineValidationError,
        VisualCoherenceEvaluationError,
        OSError,
    ) as exc:
        print(f"ERROR: {exc}")
        return 1

    if args.json:
        print(json.dumps(report, indent=2))
    else:
        for label in ("baseline", "candidate"):
            metrics = report[label]
            mean = (
                f"{metrics['mean_distance']:.4f}"
                if metrics["mean_distance"] is not None else "unavailable"
            )
            print(
                f"{label.title()}: mean distance {mean}; "
                f"coverage {metrics['measured_transition_count']}/"
                f"{metrics['possible_transition_count']} "
                f"({metrics['descriptor_coverage']:.1%})"
            )
        improvement = report["improvement_percent"]
        if improvement is None:
            print("Improvement: unavailable (insufficient measurable baseline data).")
        else:
            print(f"Mean-distance improvement: {improvement:.2f}%")
    return 0



def _parse_visual_coherence_weights(value: str) -> list[float]:
    try:
        weights = [float(part.strip()) for part in value.split(",")]
    except ValueError as exc:
        raise VisualCoherenceEvaluationError(
            "--weights must be a comma-separated list of numbers."
        ) from exc
    if not weights or any(
        not math.isfinite(weight) or not 0 <= weight <= 1 for weight in weights
    ):
        raise VisualCoherenceEvaluationError(
            "Every visual-coherence weight must be between 0 and 1."
        )
    if len(weights) != len(set(weights)):
        raise VisualCoherenceEvaluationError("--weights cannot contain duplicate values.")
    if 0.0 not in weights:
        raise VisualCoherenceEvaluationError("--weights must include 0 as the baseline.")
    return weights


def _parse_visual_coherence_seeds(value: str) -> list[int]:
    try:
        seeds = [int(part.strip()) for part in value.split(",")]
    except ValueError as exc:
        raise VisualCoherenceEvaluationError(
            "--seeds must be a comma-separated list of integers."
        ) from exc
    if not seeds:
        raise VisualCoherenceEvaluationError("--seeds must contain at least one seed.")
    if len(seeds) != len(set(seeds)):
        raise VisualCoherenceEvaluationError("--seeds cannot contain duplicate values.")
    return seeds


def _average_visual_metrics(reports: list[dict]) -> dict:
    averaged = {}
    for key in reports[0]:
        values = [
            report[key]
            for report in reports
            if isinstance(report[key], (int, float)) and not isinstance(report[key], bool)
        ]
        averaged[key] = mean(values) if values else None
    return averaged


def _run_benchmark_visual_coherence(args: argparse.Namespace) -> int:
    try:
        weights = _parse_visual_coherence_weights(args.weights)
        seeds = (
            _parse_visual_coherence_seeds(args.seeds)
            if args.seeds is not None
            else [args.seed]
        )
        library = _load_library(args.library)
        assets = list(library.assets.values())
        settings = SequenceSettings(
            video_min_seconds=args.video_min,
            video_max_seconds=args.video_max,
            image_min_seconds=args.image_min,
            image_max_seconds=args.image_max,
            video_ratio=args.video_ratio,
            no_repeat_window=args.no_repeat_window,
            max_asset_reuses=args.max_asset_reuses,
            seed=args.seed,
        )
        runs = []
        for seed in seeds:
            seeded_settings = replace(settings, seed=seed)
            timelines = {}
            for weight in weights:
                weighted_settings = replace(
                    seeded_settings, visual_coherence_weight=weight
                )
                timelines[weight] = generate_sequence(
                    assets, args.duration, weighted_settings
                )
            baseline = timelines[0.0]
            baseline_metrics = evaluate_visual_sequence(baseline, assets)
            seed_results = []
            for weight in weights:
                metrics = evaluate_visual_sequence(timelines[weight], assets)
                comparison = compare_visual_coherence(
                    baseline, timelines[weight], assets
                )
                seed_results.append({
                    "weight": weight,
                    "metrics": metrics.to_dict(),
                    "improvement_percent": comparison.improvement_percent,
                    "mean_distance_change": comparison.mean_distance_change,
                })
            runs.append({
                "seed": seed,
                "baseline_metrics": baseline_metrics.to_dict(),
                "results": seed_results,
            })

        baseline_metrics = _average_visual_metrics(
            [run["baseline_metrics"] for run in runs]
        )
        results = []
        for weight in weights:
            seed_results = [
                next(row for row in run["results"] if row["weight"] == weight)
                for run in runs
            ]
            improvements = [
                row["improvement_percent"]
                for row in seed_results
                if row["improvement_percent"] is not None
            ]
            distance_changes = [
                row["mean_distance_change"]
                for row in seed_results
                if row["mean_distance_change"] is not None
            ]
            results.append({
                "weight": weight,
                "metrics": _average_visual_metrics(
                    [row["metrics"] for row in seed_results]
                ),
                "improvement_percent": mean(improvements) if improvements else None,
                "improvement_median_percent": (
                    median(improvements) if improvements else None
                ),
                "improvement_stddev_percent": (
                    pstdev(improvements) if len(improvements) > 1 else 0.0
                ),
                "mean_distance_change": (
                    mean(distance_changes) if distance_changes else None
                ),
                "seed_results": [
                    {"seed": run["seed"], **row}
                    for run, row in zip(runs, seed_results, strict=True)
                ],
            })
        report = {
            "duration_seconds": args.duration,
            "seed": seeds[0] if len(seeds) == 1 else None,
            "seeds": seeds,
            "baseline_weight": 0.0,
            "baseline_metrics": baseline_metrics,
            "results": results,
            "interpretation": (
                "Positive improvement means lower mean adjacent visual distance "
                "than the weight-0 baseline. Aggregate improvements are averaged "
                "across seeds; standard deviation describes variation between seeds."
            ),
        }
    except (
        MediaLibraryError,
        SequenceGenerationError,
        VisualCoherenceEvaluationError,
    ) as exc:
        print(f"ERROR: {exc}")
        return 1

    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(
            f"Visual-coherence benchmark: {args.duration:.2f}s, "
            f"{len(seeds)} seed(s) {seeds}; baseline weight 0"
        )
        for result in results:
            distance = result["metrics"]["mean_distance"]
            distance_text = (
                f"{distance:.4f}" if distance is not None else "unavailable"
            )
            improvement = result["improvement_percent"]
            improvement_text = (
                f"{improvement:+.2f}% ± "
                f"{result['improvement_stddev_percent']:.2f}%"
                if improvement is not None else "unavailable"
            )
            coverage = result["metrics"]["descriptor_coverage"]
            print(
                f"Weight {result['weight']:.2f}: mean distance {distance_text}; "
                f"mean improvement {improvement_text}; coverage {coverage:.1%}"
            )
    return 0


def _run_scan(args: argparse.Namespace) -> int:
    result = scan_media(args.path, recursive=not args.no_recursive)
    try:
        library = _load_library(args.library)
        newly_added = library.add_assets(result.assets)
        library.save(args.library)
    except MediaLibraryError as exc:
        print(f"ERROR: {exc}")
        return 1

    if args.json:
        payload = {
            "summary": {
                "scanned_count": result.scanned_count,
                "newly_added_count": newly_added,
                "library_asset_count": len(library.assets),
                "error_count": len(result.errors),
            },
            "assets": [asset.to_dict() for asset in result.assets],
            "errors": [{"path": error.path, "message": error.message} for error in result.errors],
        }
        print(json.dumps(payload, indent=2))
    else:
        print(f"Scanned {result.scanned_count} media asset(s); added {newly_added} new record(s).")
        print(f"Library contains {len(library.assets)} asset(s): {args.library}")
        for asset in result.assets:
            dimensions = (
                f", {asset.width}x{asset.height}" if asset.width and asset.height else ""
            )
            duration = (
                f", {asset.duration_seconds:.2f}s"
                if asset.duration_seconds is not None
                else ""
            )
            print(f"- [{asset.kind.value}] {asset.filename}{dimensions}{duration}")
        for error in result.errors:
            print(f"ERROR: {error.path}: {error.message}")
        if result.errors:
            print(f"Completed with {len(result.errors)} error(s).")
    return 1 if result.errors else 0


def _run_thumbnails(args: argparse.Namespace) -> int:
    try:
        library = _load_library(args.library)
    except MediaLibraryError as exc:
        print(f"ERROR: {exc}")
        return 1
    try:
        dimensions = tuple(int(value) for value in args.size.lower().split("x"))
        if len(dimensions) != 2 or any(value <= 0 for value in dimensions):
            raise ValueError
    except ValueError:
        print("ERROR: --size must be two positive integers in WIDTHxHEIGHT format.")
        return 2

    generated: list[dict[str, str]] = []
    errors: list[dict[str, str]] = []
    for asset in library.assets.values():
        if asset.kind not in (MediaKind.IMAGE, MediaKind.VIDEO):
            continue
        try:
            thumbnail = create_thumbnail(asset, args.output_dir, size=dimensions, force=args.force)
        except (ThumbnailError, OSError, ValueError) as exc:
            errors.append({"asset_id": asset.asset_id, "path": asset.path, "message": str(exc)})
        else:
            generated.append(
                {"asset_id": asset.asset_id, "path": asset.path, "thumbnail": str(thumbnail)}
            )

    if args.json:
        print(json.dumps({
            "summary": {
                "eligible_count": len(generated) + len(errors),
                "generated_count": len(generated),
                "error_count": len(errors),
            },
            "thumbnails": generated,
            "errors": errors,
        }, indent=2))
    else:
        print(
            f"Processed {len(generated) + len(errors)} visual asset(s): "
            f"{len(generated)} thumbnail(s) available, {len(errors)} error(s)."
        )
        print(f"Thumbnail directory: {args.output_dir}")
        for error in errors:
            print(f"ERROR: {error['path']}: {error['message']}")
    return 1 if errors else 0



def _run_analyze_visuals(args: argparse.Namespace) -> int:
    """Analyze and persist lightweight visual descriptors for the media library."""
    try:
        library = _load_library(args.library)
    except MediaLibraryError as exc:
        print(f"ERROR: {exc}")
        return 1

    analyzed: list[dict[str, object]] = []
    skipped: list[dict[str, str]] = []
    errors: list[dict[str, str]] = []
    for asset in library.assets.values():
        if asset.kind not in (MediaKind.IMAGE, MediaKind.VIDEO):
            skipped.append({"asset_id": asset.asset_id, "path": asset.path, "reason": "not_visual"})
            continue
        if not args.force and asset.visual_analysis_version == VISUAL_ANALYSIS_VERSION:
            skipped.append(
                {"asset_id": asset.asset_id, "path": asset.path, "reason": "already_analyzed"}
            )
            continue
        try:
            descriptor = analyze_visual_asset(asset, ffmpeg_path=args.ffmpeg)
        except (VisualAnalysisError, OSError, ValueError) as exc:
            errors.append({"asset_id": asset.asset_id, "path": asset.path, "message": str(exc)})
            continue
        asset.visual_analysis_version = VISUAL_ANALYSIS_VERSION
        asset.visual_brightness = descriptor.brightness
        asset.visual_dominant_colors = list(descriptor.dominant_colors)
        asset.visual_color_distribution = list(descriptor.color_distribution)
        analyzed.append({
            "asset_id": asset.asset_id,
            "path": asset.path,
            "brightness": descriptor.brightness,
            "dominant_colors": list(descriptor.dominant_colors),
            "color_distribution": list(descriptor.color_distribution),
        })

    try:
        library.save(args.library)
    except MediaLibraryError as exc:
        print(f"ERROR: {exc}")
        return 1

    payload = {
        "summary": {
            "analyzed_count": len(analyzed),
            "skipped_count": len(skipped),
            "error_count": len(errors),
            "analysis_version": VISUAL_ANALYSIS_VERSION,
        },
        "analyzed": analyzed,
        "skipped": skipped,
        "errors": errors,
    }
    if args.json:
        print(json.dumps(payload, indent=2))
    else:
        print(
            f"Analyzed {len(analyzed)} visual asset(s); "
            f"skipped {len(skipped)}, errors {len(errors)}."
        )
        for error in errors:
            print(f"ERROR: {error['path']}: {error['message']}")
    return 1 if errors else 0


def _run_validate(args: argparse.Namespace) -> int:
    try:
        library = _load_library(args.library)
    except MediaLibraryError as exc:
        print(f"ERROR: {exc}")
        return 1
    issues = validate_assets(list(library.assets.values()))
    error_count = sum(issue.severity == "error" for issue in issues)
    warning_count = sum(issue.severity == "warning" for issue in issues)
    if args.json:
        print(json.dumps({
            "summary": {
                "asset_count": len(library.assets),
                "issue_count": len(issues),
                "error_count": error_count,
                "warning_count": warning_count,
            },
            "issues": [asdict(issue) for issue in issues],
        }, indent=2))
    else:
        print(
            f"Validated {len(library.assets)} asset(s): {error_count} error(s), "
            f"{warning_count} warning(s)."
        )
        for issue in issues:
            print(f"{issue.severity.upper()} [{issue.code}] {issue.path}: {issue.message}")
    return 1 if error_count else 0


def _parse_category_weights(values: list[str]) -> tuple[tuple[str, float], ...]:
    """Parse repeated CATEGORY=WEIGHT values into normalized settings."""
    parsed: list[tuple[str, float]] = []
    for value in values:
        if "=" not in value:
            raise SequenceGenerationError(
                f"Invalid category weight '{value}'. Use CATEGORY=WEIGHT."
            )
        category, raw_weight = value.rsplit("=", 1)
        try:
            weight = float(raw_weight.strip())
        except ValueError as exc:
            raise SequenceGenerationError(
                f"Invalid category weight '{value}'. Use a positive number."
            ) from exc
        parsed.append((category.strip(), weight))
    return tuple(parsed)


def _run_generate(args: argparse.Namespace) -> int:
    try:
        if args.audio:
            music_asset = load_music_asset(args.audio)
            target_duration = (
                music_asset.duration_seconds if args.duration is None else args.duration
            )
            soundtrack = create_soundtrack_track(
                music_asset,
                duration_seconds=target_duration,
                volume=args.audio_volume,
                fade_in_seconds=args.audio_fade_in,
                fade_out_seconds=args.audio_fade_out,
            )
        else:
            if args.duration is None:
                raise MusicIntegrationError(
                    "Provide --audio to use its duration, or specify --duration explicitly."
                )
            target_duration = args.duration
            soundtrack = None

        audio_analysis = None
        if args.sync_to_audio and not args.audio:
            raise MusicIntegrationError("--sync-to-audio requires --audio.")
        if args.beat_aware_durations and not args.audio:
            raise MusicIntegrationError("--beat-aware-durations requires --audio.")
        if args.sync_to_audio or args.beat_aware_durations:
            audio_analysis = analyze_audio_file(args.audio)

        library = _load_library(args.library)
        source_assets = filter_source_assets(
            library,
            collection=args.collection,
            tags=args.tag,
            tag_mode=args.tag_mode,
        )
        if not source_assets:
            raise SequenceGenerationError(
                "The selected collection and tag combination contains no media assets. "
                "Check the collection name/ID and selected tags."
            )
        settings = SequenceSettings(
            video_min_seconds=args.video_min,
            video_max_seconds=args.video_max,
            image_min_seconds=args.image_min,
            image_max_seconds=args.image_max,
            video_ratio=args.video_ratio,
            no_repeat_window=args.no_repeat_window,
            visual_coherence_weight=args.visual_coherence_weight,
            category_weights=_parse_category_weights(args.category_weight),
            max_asset_reuses=args.max_asset_reuses,
            seed=args.seed,
            width=args.width,
            height=args.height,
            frame_rate=args.frame_rate,
            fit_mode=args.fit_mode,
            image_motion=args.image_motion,
            transition_duration_seconds=args.transition_duration,
            color_brightness=args.color_brightness,
            color_contrast=args.color_contrast,
            color_saturation=args.color_saturation,
            color_gamma=args.color_gamma,
            blur_sigma=args.blur_sigma,
            grain_strength=args.grain_strength,
            sync_interval_seconds=args.sync_interval,
            sync_tolerance_seconds=args.sync_tolerance,
            sync_min_gap_seconds=args.sync_min_gap,
            beat_aware_durations=args.beat_aware_durations,
            project_name=args.name,
        )
        timeline = generate_sequence(
            source_assets, target_duration, settings, audio_analysis=audio_analysis
        )
        if args.visual_fade_in or args.visual_fade_out:
            timeline.items = [
                replace(
                    item,
                    fade_in_seconds=args.visual_fade_in,
                    fade_out_seconds=args.visual_fade_out,
                )
                for item in timeline.items
            ]
        if soundtrack is not None:
            timeline.audio_tracks.append(soundtrack)
        timeline.save(args.output)
    except (
        MediaLibraryError,
        MusicIntegrationError,
        AudioAnalysisDependencyError,
        AudioDetectionError,
        SequenceGenerationError,
        TimelineFileError,
        TimelineValidationError,
    ) as exc:
        print(f"ERROR: {exc}")
        return 1

    video_items = sum(item.kind.value == "video" for item in timeline.items)
    image_items = len(timeline.items) - video_items
    video_seconds = sum(
        item.duration_seconds for item in timeline.items if item.kind.value == "video"
    )
    summary = {
        "output": args.output,
        "duration_seconds": timeline.duration_seconds,
        "item_count": len(timeline.items),
        "video_items": video_items,
        "image_items": image_items,
        "video_duration_seconds": video_seconds,
        "video_ratio": video_seconds / timeline.duration_seconds,
        "seed": settings.seed,
        "project_id": timeline.project_id,
        "soundtrack": soundtrack.source_path if soundtrack else None,
        "soundtrack_duration_seconds": soundtrack.duration_seconds if soundtrack else None,
        "visual_fade_in_seconds": args.visual_fade_in,
        "visual_fade_out_seconds": args.visual_fade_out,
        "image_motion": args.image_motion,
        "transition_duration_seconds": timeline.transition_duration_seconds,
        "color_brightness": timeline.color_brightness,
        "color_contrast": timeline.color_contrast,
        "color_saturation": timeline.color_saturation,
        "color_gamma": timeline.color_gamma,
        "blur_sigma": timeline.blur_sigma,
        "grain_strength": timeline.grain_strength,
        "max_asset_reuses": settings.max_asset_reuses,
        "visual_coherence_weight": settings.visual_coherence_weight,
        "source_collection": args.collection,
        "source_tags": args.tag,
        "source_tag_mode": args.tag_mode,
        "eligible_source_asset_count": len(source_assets),
        "category_weights": dict(settings.category_weights),
        "audio_sync_enabled": audio_analysis is not None,
        "beat_aware_durations": settings.beat_aware_durations,
        "audio_sync_tempo_bpm": audio_analysis.tempo_bpm if audio_analysis else None,
        "audio_sync_event_count": len(audio_analysis.events) if audio_analysis else 0,
    }
    if args.json:
        print(json.dumps(summary, indent=2))
    else:
        print(
            f"Generated {len(timeline.items)} timeline item(s) "
            f"({image_items} image, {video_items} video)."
        )
        print(f"Duration: {timeline.duration_seconds:.2f}s")
        print(f"Video share: {summary['video_ratio']:.1%}")
        print(f"Seed: {settings.seed}")
        if audio_analysis is not None:
            tempo = (
                f"{audio_analysis.tempo_bpm:.1f} BPM"
                if audio_analysis.tempo_bpm
                else "unknown tempo"
            )
            print(
                f"Audio sync: {tempo}; {len(audio_analysis.events)} beat/onset event(s) detected."
            )
        print(f"Saved project: {args.output}")
    return 0


def _run_regenerate_range(args: argparse.Namespace) -> int:
    try:
        timeline = Timeline.load(args.project)
        library = _load_library(args.library)
        settings = SequenceSettings(
            video_min_seconds=args.video_min,
            video_max_seconds=args.video_max,
            image_min_seconds=args.image_min,
            image_max_seconds=args.image_max,
            video_ratio=args.video_ratio,
            no_repeat_window=args.no_repeat_window,
            max_asset_reuses=args.max_asset_reuses,
            seed=args.seed,
            width=timeline.width,
            height=timeline.height,
            frame_rate=timeline.frame_rate,
            fit_mode=args.fit_mode,
            image_motion=args.image_motion,
            project_name=timeline.name,
        )
        updated = regenerate_selected_range(
            timeline,
            library.assets.values(),
            args.from_item,
            args.to_item,
            settings,
            fade_in_seconds=args.visual_fade_in,
            fade_out_seconds=args.visual_fade_out,
        )
        output_path = (
            Path(args.output)
            if args.output
            else Path(args.project).with_name(f"{Path(args.project).stem}-regenerated.json")
        )
        source_path = Path(args.project).expanduser().resolve()
        destination = output_path.expanduser().resolve()
        if destination.exists() and not args.overwrite:
            raise TimelineFileError(
                f"Output already exists: {destination}; pass --overwrite to replace it."
            )
        if destination == source_path and not args.overwrite:
            raise TimelineFileError(
                "Refusing to overwrite the source project; pass --overwrite explicitly."
            )
        updated.save(output_path)
    except (
        MediaLibraryError,
        RangeRegenerationError,
        SequenceGenerationError,
        TimelineFileError,
        TimelineValidationError,
        OSError,
    ) as exc:
        print(f"ERROR: {exc}")
        return 1

    report = {
        "project": args.project,
        "output": str(output_path),
        "from_item": args.from_item,
        "to_item": args.to_item,
        "duration_seconds": updated.duration_seconds,
        "item_count": len(updated.items),
        "locked_item_count": sum(item.locked for item in updated.items),
        "seed": settings.seed,
        "project_id": updated.project_id,
    }
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(
            f"Regenerated items {args.from_item}-{args.to_item}; "
            f"{len(updated.items)} timeline item(s) now present."
        )
        print(f"Duration: {updated.duration_seconds:.2f}s")
        print(f"Locked items retained: {report['locked_item_count']}")
        print(f"Saved project: {output_path}")
    return 0


def _timeline_inspection(timeline: Timeline, project_path: str) -> dict:
    """Build a JSON-compatible overview of a saved timeline."""
    video_items = [item for item in timeline.items if item.kind.value == "video"]
    image_items = [item for item in timeline.items if item.kind.value == "image"]
    video_duration = sum(item.duration_seconds for item in video_items)
    image_duration = sum(item.duration_seconds for item in image_items)
    total_duration = timeline.duration_seconds

    return {
        "project": project_path,
        "project_name": timeline.name,
        "project_id": timeline.project_id,
        "duration_seconds": total_duration,
        "resolution": {"width": timeline.width, "height": timeline.height},
        "frame_rate": timeline.frame_rate,
        "summary": {
            "item_count": len(timeline.items),
            "image_count": len(image_items),
            "video_count": len(video_items),
            "image_duration_seconds": image_duration,
            "video_duration_seconds": video_duration,
            "image_ratio": image_duration / total_duration if total_duration else 0.0,
            "video_ratio": video_duration / total_duration if total_duration else 0.0,
            "audio_track_count": len(timeline.audio_tracks),
            "text_overlay_count": len(timeline.text_overlays),
        },
        "items": [
            {
                "index": index,
                "kind": item.kind.value,
                "asset_id": item.asset_id,
                "source_path": item.source_path,
                "start_seconds": item.start_seconds,
                "duration_seconds": item.duration_seconds,
                "end_seconds": item.end_seconds,
                "source_in_seconds": item.source_in_seconds,
                "fit_mode": item.fit_mode,
                "image_motion": item.image_motion,
                "fade_in_seconds": item.fade_in_seconds,
                "fade_out_seconds": item.fade_out_seconds,
                "locked": item.locked,
            }
            for index, item in enumerate(timeline.items, start=1)
        ],
        "audio_tracks": [
            {
                "source_path": track.source_path,
                "start_seconds": track.start_seconds,
                "duration_seconds": track.duration_seconds,
                "source_in_seconds": track.source_in_seconds,
                "volume": track.volume,
                "fade_in_seconds": track.fade_in_seconds,
                "fade_out_seconds": track.fade_out_seconds,
            }
            for track in timeline.audio_tracks
        ],
        "text_overlays": [
            {
                "text": overlay.text,
                "start_seconds": overlay.start_seconds,
                "duration_seconds": overlay.duration_seconds,
                "x": overlay.x,
                "y": overlay.y,
                "font_family": overlay.font_family,
                "font_size": overlay.font_size,
                "color": overlay.color,
                "opacity": overlay.opacity,
                "alignment": overlay.alignment,
            }
            for overlay in timeline.text_overlays
        ],
    }


def _run_replace(args: argparse.Namespace) -> int:
    try:
        if args.item < 1:
            raise TimelineValidationError("--item must be a one-based positive item number.")
        timeline = Timeline.load(args.project)
        if args.item > len(timeline.items):
            raise TimelineValidationError(
                f"Timeline item {args.item} does not exist; project contains "
                f"{len(timeline.items)} item(s)."
            )
        library = _load_library(args.library)
        asset = library.assets.get(args.asset_id)
        if asset is None:
            raise TimelineValidationError(
                f"Media asset '{args.asset_id}' was not found in the library."
            )
        if not asset.enabled:
            raise TimelineValidationError("The replacement media asset is disabled.")
        if not Path(asset.path).is_file():
            raise TimelineValidationError(
                f"Replacement media source does not exist: {asset.path}"
            )
        if asset.kind not in (MediaKind.IMAGE, MediaKind.VIDEO):
            raise TimelineValidationError("Replacement asset must be an image or video.")
        current = timeline.items[args.item - 1]
        if asset.kind.value != current.kind.value:
            raise TimelineValidationError(
                f"Replacement kind '{asset.kind.value}' does not match timeline item "
                f"kind '{current.kind.value}'. Image/video type conversion is not "
                "supported by this command."
            )

        if asset.kind is MediaKind.IMAGE:
            if args.source_in is not None and args.source_in != 0:
                raise TimelineValidationError("Image replacements cannot use --source-in.")
            source_in = 0.0
            image_motion = current.image_motion
        else:
            source_in = 0.0 if args.source_in is None else args.source_in
            duration = asset.duration_seconds
            if (
                isinstance(duration, bool)
                or not isinstance(duration, (int, float))
                or not math.isfinite(duration)
                or duration <= 0
            ):
                raise TimelineValidationError("Replacement video has no valid duration metadata.")
            if (
                isinstance(source_in, bool)
                or not isinstance(source_in, (int, float))
                or not math.isfinite(source_in)
                or source_in < 0
                or source_in + current.duration_seconds > duration
            ):
                raise TimelineValidationError(
                    "The replacement video does not contain the requested timeline "
                    "duration from this source in-point."
                )
            image_motion = "static"

        timeline.items[args.item - 1] = replace(
            current,
            source_path=asset.path,
            asset_id=asset.asset_id,
            source_in_seconds=source_in,
            image_motion=image_motion,
        )
        output_path = Path(args.output) if args.output else (
            Path(".local") / "projects" / f"{Path(args.project).stem}-replaced.json"
        )
        output_resolved = output_path.expanduser().resolve()
        project_resolved = Path(args.project).expanduser().resolve()
        if output_resolved.exists() and not args.overwrite:
            raise TimelineFileError(
                f"Output already exists: {output_resolved}. Choose another --output "
                "or pass --overwrite."
            )
        if output_resolved == project_resolved and not args.overwrite:
            raise TimelineFileError(
                "Writing over the original project requires the --overwrite option."
            )
        timeline.save(output_path)
    except (
        MediaLibraryError,
        TimelineFileError,
        TimelineValidationError,
        OSError,
    ) as exc:
        print(f"ERROR: {exc}")
        return 1

    result = {
        "project": args.project,
        "output": str(output_path),
        "item": args.item,
        "asset_id": asset.asset_id,
        "source_path": asset.path,
        "kind": asset.kind.value,
        "start_seconds": current.start_seconds,
        "duration_seconds": current.duration_seconds,
        "source_in_seconds": source_in,
    }
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print(
            f"Replaced item {args.item} with {asset.filename} "
            f"({asset.kind.value}, {current.duration_seconds:.2f}s)."
        )
        print(f"Saved project: {output_path}")
    return 0


def _run_set_lock(args: argparse.Namespace, *, locked: bool) -> int:
    try:
        if args.item < 1:
            raise TimelineValidationError("--item must be a one-based positive item number.")
        timeline = Timeline.load(args.project)
        if args.item > len(timeline.items):
            raise TimelineValidationError(
                f"Timeline item {args.item} does not exist; project contains "
                f"{len(timeline.items)} item(s)."
            )

        item = timeline.items[args.item - 1]
        if item.locked == locked:
            state = "already locked" if locked else "already unlocked"
            raise TimelineValidationError(f"Timeline item {args.item} is {state}.")

        item.locked = locked
        output_path = Path(args.output) if args.output else (
            Path(".local") / "projects" / f"{Path(args.project).stem}-lock-updated.json"
        )
        output_resolved = output_path.expanduser().resolve()
        project_resolved = Path(args.project).expanduser().resolve()
        if output_resolved.exists() and not args.overwrite:
            raise TimelineFileError(
                f"Output already exists: {output_resolved}. Choose another --output "
                "or pass --overwrite."
            )
        if output_resolved == project_resolved and not args.overwrite:
            raise TimelineFileError(
                "Writing over the original project requires the --overwrite option."
            )
        timeline.save(output_path)
    except (TimelineFileError, TimelineValidationError, OSError) as exc:
        print(f"ERROR: {exc}")
        return 1

    state = "locked" if locked else "unlocked"
    result = {
        "project": args.project,
        "output": str(output_path),
        "item": args.item,
        "item_id": item.item_id,
        "locked": locked,
    }
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print(f"Timeline item {args.item} is now {state}.")
        print(f"Saved project: {output_path}")
    return 0


def _run_inspect(args: argparse.Namespace) -> int:
    try:
        timeline = Timeline.load(args.project)
    except (TimelineFileError, TimelineValidationError, OSError) as exc:
        print(f"ERROR: {exc}")
        return 1

    report = _timeline_inspection(timeline, args.project)
    if args.json:
        print(json.dumps(report, indent=2))
        return 0

    summary = report["summary"]
    print(f"Project: {timeline.name}")
    print(f"File: {args.project}")
    print(
        f"Duration: {timeline.duration_seconds:.2f}s | "
        f"Resolution: {timeline.width}x{timeline.height} | "
        f"Frame rate: {timeline.frame_rate:g} fps"
    )
    print(
        f"Items: {summary['item_count']} "
        f"({summary['image_count']} image, {summary['video_count']} video) | "
        f"Image share: {summary['image_ratio']:.1%} | "
        f"Video share: {summary['video_ratio']:.1%}"
    )
    print(
        f"Audio tracks: {summary['audio_track_count']} | "
        f"Text overlays: {summary['text_overlay_count']}"
    )
    print("Timeline:")
    for item in report["items"]:
        motion = (
            f" | motion: {item['image_motion']}"
            if item["kind"] == "image" and item["image_motion"] != "static"
            else ""
        )
        print(
            f"  {item['index']:>3}. [{item['kind']}] "
            f"{item['start_seconds']:.2f}-{item['end_seconds']:.2f}s "
            f"({item['duration_seconds']:.2f}s) "
            f"{Path(item['source_path']).name}{motion}"
        )
    for index, track in enumerate(report["audio_tracks"], start=1):
        print(
            f"Audio {index}: {track['source_path']} "
            f"({track['duration_seconds']:.2f}s, volume {track['volume']:.2f})"
        )
    return 0


def _run_render(args: argparse.Namespace) -> int:
    try:
        if args.variants < 1:
            raise TimelineValidationError("--variants must be at least one.")
        timeline = Timeline.load(args.project)
        output_path = Path(args.output) if args.output else (
            Path(".local") / "renders" / f"{Path(args.project).stem}.mp4"
        )
        if args.variants == 1:
            results = [render_timeline(
                timeline, str(output_path), ffmpeg_path=args.ffmpeg,
                ffprobe_path=args.ffprobe, timeout_seconds=args.timeout,
                overwrite=args.overwrite,
            )]
        else:
            library = _load_library(args.library)
            seeds = list(range(args.seed_start, args.seed_start + args.variants))
            variants = generate_visual_variants(
                timeline, library.assets.values(), seeds,
                SequenceSettings(seed=args.seed_start, no_repeat_window=1),
            )
            results = []
            for index, (seed, variant) in enumerate(zip(seeds, variants, strict=True), 1):
                destination = output_path.with_name(
                    f"{output_path.stem}-{index:03d}-seed-{seed}{output_path.suffix or '.mp4'}"
                )
                if destination.exists() and not args.overwrite:
                    raise TimelineFileError(
                        f"Output already exists: {destination}; pass --overwrite to replace it."
                    )
                results.append(render_timeline(
                    variant, str(destination), ffmpeg_path=args.ffmpeg,
                    ffprobe_path=args.ffprobe, timeout_seconds=args.timeout,
                    overwrite=args.overwrite,
                ))
    except (
        FFmpegRenderError, MediaLibraryError, SequenceGenerationError,
        TimelineFileError, TimelineValidationError, OSError,
    ) as exc:
        print(f"ERROR: {exc}")
        return 1
    summaries = [{
        "project": args.project, "output": result.output_path,
        "duration_seconds": result.duration_seconds,
        "file_size_bytes": result.file_size_bytes,
        "width": result.width, "height": result.height,
        "has_audio": result.has_audio,
    } for result in results]
    if args.json:
        print(json.dumps({"variant_count": len(summaries), "renders": summaries}
                         if len(summaries) > 1 else summaries[0], indent=2))
    else:
        for summary in summaries:
            print(f"Rendered video: {summary['output']}")
            print(
                f"Duration: {summary['duration_seconds']:.2f}s | "
                f"Resolution: {summary['width']}x{summary['height']}"
            )
            print(f"File size: {summary['file_size_bytes']:,} bytes")
            print(f"Soundtrack: {'included' if summary['has_audio'] else 'none'}")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command-line application and return a process exit code."""
    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.command == "scan":
        return _run_scan(args)
    if args.command == "thumbnails":
        return _run_thumbnails(args)
    if args.command == "analyze-visuals":
        return _run_analyze_visuals(args)
    if args.command == "evaluate-visual-coherence":
        return _run_evaluate_visual_coherence(args)
    if args.command == "benchmark-visual-coherence":
        return _run_benchmark_visual_coherence(args)
    if args.command == "validate":
        return _run_validate(args)
    if args.command == "generate":
        return _run_generate(args)
    if args.command == "regenerate":
        return _run_regenerate_range(args)
    if args.command == "replace":
        return _run_replace(args)
    if args.command == "lock":
        return _run_set_lock(args, locked=True)
    if args.command == "unlock":
        return _run_set_lock(args, locked=False)
    if args.command == "inspect":
        return _run_inspect(args)
    if args.command == "render":
        return _run_render(args)
    parser.error("Unknown command.")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
