"""Randomized media selection, timeline generation and visual planning."""

from aesthetic_studio.generation.image_motion_sync import (
    ImageMotionCurve,
    ImageMotionPlanningError,
    ImageMotionPoint,
    map_emphasis_to_image_motion,
)
from aesthetic_studio.generation.range import RangeRegenerationError, regenerate_selected_range
from aesthetic_studio.generation.sequence import (
    SequenceGenerationError,
    SequenceSettings,
    generate_sequence,
)
from aesthetic_studio.generation.visual_emphasis import (
    VisualEmphasisPlan,
    VisualEmphasisPoint,
    plan_visual_emphasis,
)

__all__ = [
    "ImageMotionCurve",
    "ImageMotionPlanningError",
    "ImageMotionPoint",
    "RangeRegenerationError",
    "SequenceGenerationError",
    "SequenceSettings",
    "VisualEmphasisPlan",
    "VisualEmphasisPoint",
    "generate_sequence",
    "map_emphasis_to_image_motion",
    "plan_visual_emphasis",
    "regenerate_selected_range",
]
