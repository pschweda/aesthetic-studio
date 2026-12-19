"""Persistent hook templates and render-only, independently styled overlays."""

from __future__ import annotations

import json
import random
import re
import uuid
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path

from aesthetic_studio.project.models import TextOverlay, Timeline

SLOT_PATTERN = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")
HOOK_OVERLAY_PREFIX = "hook-render-"
DEFAULT_HOOK_LIBRARY = Path(".local/hook-library.json")


def slot_names(template: str) -> tuple[str, ...]:
    return tuple(dict.fromkeys(SLOT_PATTERN.findall(template)))


@dataclass(frozen=True)
class Hook:
    template: str
    category: str = ""
    mood: str = ""
    platform: str = ""
    tags: str = ""
    slots: dict[str, list[str]] = field(default_factory=dict)
    hook_id: str = field(default_factory=lambda: str(uuid.uuid4()))

    def __post_init__(self) -> None:
        for name in ("template", "category", "mood", "platform", "tags", "hook_id"):
            if not isinstance(getattr(self, name), str):
                raise ValueError(f"{name} must be text.")
        if not self.template.strip() or not self.hook_id.strip():
            raise ValueError("A hook needs text and an ID.")
        if not isinstance(self.slots, dict) or set(self.slots) != set(slot_names(self.template)):
            raise ValueError("Provide a list of candidates for every {slot} in the hook.")
        for name, candidates in self.slots.items():
            if not isinstance(candidates, list) or not candidates or not all(
                isinstance(value, str) and value.strip() for value in candidates
            ):
                raise ValueError(f"Slot {{{name}}} needs at least one non-empty candidate.")

    def resolve(self, rng: random.Random) -> str:
        # A repeated named slot uses the same value throughout this hook.
        values = {name: rng.choice(self.slots[name]) for name in slot_names(self.template)}
        return SLOT_PATTERN.sub(lambda match: values[match.group(1)], self.template)


def default_style() -> TextOverlay:
    return TextOverlay(
        text="", start_seconds=0, duration_seconds=3, y=0.2,
        font_size=84, dynamic_font_size=True, outline_width=2,
    )


@dataclass
class HookLibrary:
    hooks: list[Hook] = field(default_factory=list)
    selected_ids: list[str] = field(default_factory=list)
    enabled: bool = False
    style: TextOverlay = field(default_factory=default_style)

    def __post_init__(self) -> None:
        if not isinstance(self.enabled, bool):
            raise ValueError("Hook enabled must be a boolean.")
        if not isinstance(self.hooks, list) or not all(
            isinstance(hook, Hook) for hook in self.hooks
        ):
            raise ValueError("Hooks must be a list of hook entries.")
        ids = [hook.hook_id for hook in self.hooks]
        if len(set(ids)) != len(ids):
            raise ValueError("Hook IDs must be unique.")
        if not isinstance(self.selected_ids, list) or not all(
            isinstance(value, str) for value in self.selected_ids
        ):
            raise ValueError("Selected hook IDs must be a list of strings.")
        if not set(self.selected_ids) <= set(ids):
            raise ValueError("Selected hooks must exist in the library.")

    @property
    def selected(self) -> list[Hook]:
        return [hook for hook in self.hooks if hook.hook_id in self.selected_ids]

    def to_dict(self) -> dict:
        return {
            "version": 1, "hooks": [asdict(hook) for hook in self.hooks],
            "selected_ids": self.selected_ids, "enabled": self.enabled,
            "style": asdict(self.style),
        }

    @classmethod
    def load(cls, path: str | Path) -> HookLibrary:
        data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
        if not isinstance(data, dict) or data.get("version") != 1:
            raise ValueError("Unsupported hook library format.")
        if not isinstance(data.get("hooks"), list):
            raise ValueError("Hook library hooks must be a list.")
        return cls(
            hooks=[Hook(**entry) for entry in data["hooks"]],
            selected_ids=data.get("selected_ids", []),
            enabled=data.get("enabled", False),
            style=TextOverlay(**data["style"]) if "style" in data else default_style(),
        )

    def save(self, path: str | Path) -> None:
        destination = Path(path)
        destination.parent.mkdir(parents=True, exist_ok=True)
        temporary = destination.with_name(destination.name + ".tmp")
        temporary.write_text(json.dumps(self.to_dict(), ensure_ascii=False, indent=2),
                             encoding="utf-8")
        temporary.replace(destination)

    def import_hooks(self, path: str | Path) -> int:
        source = Path(path)
        if source.suffix.lower() == ".json":
            incoming = self.load(source).hooks
        else:
            incoming = [
                Hook(template=line.strip())
                for line in source.read_text(encoding="utf-8-sig").splitlines()
                if line.strip()
            ]
        existing = {hook.hook_id for hook in self.hooks}
        signatures = {
            json.dumps(asdict(hook) | {"hook_id": ""}, sort_keys=True)
            for hook in self.hooks
        }
        added = []
        for hook in incoming:
            signature = json.dumps(asdict(hook) | {"hook_id": ""}, sort_keys=True)
            if signature in signatures:
                continue
            if hook.hook_id in existing:
                hook = replace(hook, hook_id=str(uuid.uuid4()))
            existing.add(hook.hook_id)
            signatures.add(signature)
            added.append(hook)
        self.hooks.extend(added)
        return len(added)

    def resolve_batch(self, seeds: tuple[int, ...]) -> list[str | None]:
        if not self.enabled or not self.selected:
            return [None] * len(seeds)
        pool = self.selected
        rng = random.Random(str(seeds))
        bag: list[Hook] = []
        result = []
        for seed in seeds:
            if not bag:
                bag = pool.copy()
                rng.shuffle(bag)
            hook = bag.pop()
            result.append(hook.resolve(random.Random(f"hook-slot:{seed}")))
        return result

    def apply(self, timeline: Timeline, text: str | None) -> Timeline:
        """Append a render-only overlay, bounded by the actual visual duration."""
        if text is None:
            return timeline
        end = max((item.end_seconds for item in timeline.items), default=0.0)
        start = self.style.start_seconds
        duration = min(self.style.duration_seconds, end - start)
        if duration <= 0:
            return timeline
        overlay = replace(
            self.style, text=text, duration_seconds=duration,
            overlay_id=HOOK_OVERLAY_PREFIX + str(uuid.uuid4()),
            fade_in_seconds=0, fade_out_seconds=0,
            animation_in="none", animation_out="none",
        )
        return replace(timeline, text_overlays=[*timeline.text_overlays, overlay])
