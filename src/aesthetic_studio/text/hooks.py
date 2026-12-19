"""Persistent hook templates and render-only, independently styled overlays."""

from __future__ import annotations

import json
import random
import re
import uuid
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path

from aesthetic_studio.project.models import TextOverlay, Timeline

VARIABLE_NAME_PATTERN = re.compile(r"[A-Za-z_][A-Za-z0-9_ -]*")
VARIABLE_PATTERN = re.compile(r"\[([A-Za-z_][A-Za-z0-9_ -]*)\]")
LEGACY_SLOT_PATTERN = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")
DEFAULT_VARIABLE_NAMES = (
    "similar artist", "mood", "vibe", "activity", "genre", "subgenre",
    "instrument", "time of day", "setting", "season", "occasion",
    "listener type", "song title", "artist name",
)
HOOK_OVERLAY_PREFIX = "hook-render-"
DEFAULT_HOOK_LIBRARY = Path(".local/hook-library.json")


def normalize_variable_name(name: str) -> str:
    if not isinstance(name, str):
        raise ValueError("Variable names must be text.")
    name = " ".join(name.strip().lower().split())
    if not VARIABLE_NAME_PATTERN.fullmatch(name):
        raise ValueError("Use letters, numbers, spaces, underscores or hyphens for variable names.")
    return name


def variable_names(template: str) -> tuple[str, ...]:
    return tuple(dict.fromkeys(
        normalize_variable_name(value) for value in VARIABLE_PATTERN.findall(template)
    ))


def default_variables() -> dict[str, list[str]]:
    return {name: [] for name in DEFAULT_VARIABLE_NAMES}


def _merge_variables(
    target: dict[str, list[str]], incoming: dict[str, list[str]],
) -> None:
    """Merge confirmed values as opaque strings, never splitting on punctuation."""
    if not isinstance(incoming, dict):
        raise ValueError("Variables must be an object containing named value lists.")
    for raw_name, values in incoming.items():
        name = normalize_variable_name(raw_name)
        if not isinstance(values, list) or not all(
            isinstance(value, str) and value.strip() for value in values
        ):
            raise ValueError(f"Variable [{name}] must contain a list of non-empty text values.")
        pool = target.setdefault(name, [])
        for value in values:
            if value not in pool:
                pool.append(value)


@dataclass(frozen=True)
class Hook:
    template: str
    category: str = ""
    mood: str = ""
    platform: str = ""
    tags: str = ""
    hook_id: str = field(default_factory=lambda: str(uuid.uuid4()))

    def __post_init__(self) -> None:
        for name in ("template", "category", "mood", "platform", "tags", "hook_id"):
            if not isinstance(getattr(self, name), str):
                raise ValueError(f"{name} must be text.")
        if not self.template.strip() or not self.hook_id.strip():
            raise ValueError("A hook needs text and an ID.")

    @property
    def references(self) -> tuple[str, ...]:
        return variable_names(self.template)

    def missing_variables(self, variables: dict[str, list[str]]) -> tuple[str, ...]:
        return tuple(name for name in self.references if not variables.get(name))

    def resolve(self, rng: random.Random, variables: dict[str, list[str]]) -> str:
        missing = self.missing_variables(variables)
        if missing:
            labels = ", ".join(f"[{name}]" for name in missing)
            raise ValueError(f"Add confirmed values in Variables for: {labels}.")
        # A repeated reference uses the same candidate throughout the hook.
        values = {name: rng.choice(variables[name]) for name in self.references}
        return VARIABLE_PATTERN.sub(
            lambda match: values[normalize_variable_name(match.group(1))], self.template
        )


def _migrate_legacy_hooks(
    data: list[dict], variables: dict[str, list[str]]
) -> list[Hook]:
    """Convert v1 per-hook braces to reusable pools, preserving every candidate."""
    hooks = []
    for entry in data:
        if not isinstance(entry, dict):
            raise ValueError("Hook entries must be objects.")
        fields = dict(entry)
        slots = fields.pop("slots", {})
        if not isinstance(slots, dict):
            raise ValueError("Legacy hook slots must be an object.")

        def shared_name(name: str) -> str:
            raw = normalize_variable_name(name)
            friendly = raw.replace("_", " ").strip()
            name = normalize_variable_name(friendly) if VARIABLE_NAME_PATTERN.fullmatch(
                friendly
            ) else raw
            return "similar artist" if name == "artist" else name

        for name, candidates in slots.items():
            _merge_variables(variables, {shared_name(name): candidates})
        fields["template"] = LEGACY_SLOT_PATTERN.sub(
            lambda match: f"[{shared_name(match.group(1))}]",
            fields["template"],
        )
        hooks.append(Hook(**fields))
    return hooks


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
    variables: dict[str, list[str]] = field(default_factory=default_variables)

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
        variables = default_variables()
        _merge_variables(variables, self.variables)
        self.variables = variables
        self.ensure_references()

    def ensure_references(self) -> None:
        """Register new placeholder names, leaving new pools empty until confirmed."""
        for hook in self.hooks:
            for name in hook.references:
                self.variables.setdefault(name, [])

    def validate_selection(self) -> None:
        if not self.enabled:
            return
        missing = dict.fromkeys(
            name for hook in self.selected for name in hook.missing_variables(self.variables)
        )
        if missing:
            labels = ", ".join(f"[{name}]" for name in missing)
            raise ValueError(f"Selected hooks need confirmed values in Variables for: {labels}.")

    def resolve_hook(self, hook: Hook, rng: random.Random) -> str:
        return hook.resolve(rng, self.variables)

    @property
    def selected(self) -> list[Hook]:
        return [hook for hook in self.hooks if hook.hook_id in self.selected_ids]

    def to_dict(self) -> dict:
        return {
            "version": 2, "hooks": [asdict(hook) for hook in self.hooks],
            "variables": self.variables,
            "selected_ids": self.selected_ids, "enabled": self.enabled,
            "style": asdict(self.style),
        }

    @classmethod
    def load(cls, path: str | Path) -> HookLibrary:
        data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
        if not isinstance(data, dict) or data.get("version") not in (1, 2):
            raise ValueError("Unsupported hook library format.")
        if not isinstance(data.get("hooks"), list):
            raise ValueError("Hook library hooks must be a list.")
        variables = default_variables()
        if data["version"] == 1:
            hooks = _migrate_legacy_hooks(data["hooks"], variables)
        else:
            _merge_variables(variables, data.get("variables", {}))
            hooks = [Hook(**entry) for entry in data["hooks"]]
        return cls(
            hooks=hooks, variables=variables,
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
            imported = self.load(source)
            incoming = imported.hooks
            _merge_variables(self.variables, imported.variables)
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
        self.ensure_references()
        return len(added)

    def resolve_batch(self, seeds: tuple[int, ...]) -> list[str | None]:
        if not self.enabled or not self.selected:
            return [None] * len(seeds)
        self.validate_selection()
        pool = self.selected
        rng = random.Random(str(seeds))
        bag: list[Hook] = []
        result = []
        for seed in seeds:
            if not bag:
                bag = pool.copy()
                rng.shuffle(bag)
            hook = bag.pop()
            result.append(self.resolve_hook(hook, random.Random(f"hook-slot:{seed}")))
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
