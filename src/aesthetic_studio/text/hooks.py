"""Persistent hook templates and render-only, independently styled overlays."""

from __future__ import annotations

import csv
import json
import os
import random
import re
import tempfile
import uuid
from copy import deepcopy
from dataclasses import asdict, dataclass, field, replace
from importlib.resources import files
from pathlib import Path

from aesthetic_studio.project.models import TextEffectLayer, TextOverlay, Timeline

VARIABLE_NAME_PATTERN = re.compile(r"[A-Za-z_][A-Za-z0-9_ -]*")
VARIABLE_PATTERN = re.compile(r"\[([A-Za-z_][A-Za-z0-9_ -]*)\]")
LEGACY_SLOT_PATTERN = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")
DEFAULT_VARIABLE_NAMES = (
    "similar artist", "mood", "vibe", "activity", "genre", "subgenre",
    "instrument", "time of day", "setting", "season", "occasion",
    "listener type", "song title", "artist name",
)
MAX_CAPTION_HASHTAGS = 5
HASHTAG_PATTERN = re.compile(r"(?<!\w)#[\w]+")
HOOK_OVERLAY_PREFIX = "hook-render-"
HOOK_STYLE_ROW_ID = "hook-library-style"
DEFAULT_HOOK_LIBRARY = Path(".local/hook-library.json")
HOOK_LIBRARY_SETTINGS_PATH = Path(".local/hook-library-settings.json")


def get_default_hook_library_path() -> Path:
    """Return the chosen startup library, falling back when it no longer exists."""
    try:
        payload = json.loads(HOOK_LIBRARY_SETTINGS_PATH.read_text(encoding="utf-8"))
        configured = payload.get("default_library_path") if isinstance(payload, dict) else None
        if isinstance(configured, str) and configured.strip():
            path = Path(configured).expanduser()
            if path.is_file():
                return path
    except (OSError, UnicodeError, ValueError):
        pass
    return DEFAULT_HOOK_LIBRARY


def set_default_hook_library_path(path: str | Path) -> None:
    """Validate and atomically remember a saved hook library for startup."""
    destination = Path(path).expanduser().resolve()
    HookLibrary.load(destination)
    settings = HOOK_LIBRARY_SETTINGS_PATH
    settings.parent.mkdir(parents=True, exist_ok=True)
    temporary: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=settings.parent,
            prefix=f".{settings.name}.", suffix=".tmp", delete=False,
        ) as stream:
            temporary = Path(stream.name)
            json.dump({"schema_version": 1, "default_library_path": str(destination)}, stream)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, settings)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)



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


def active_pool_values(
    name: str, variables: dict[str, list[str]], selections: dict[str, list[str]],
) -> list[str]:
    """Absent selection means all values; an explicit empty list means none."""
    values = variables.get(name, [])
    if name not in selections:
        return list(values)
    checked = set(selections[name])
    return [value for value in values if value in checked]


def normalize_hashtags(text: str) -> list[str]:
    """Accept comma/space-separated hashtag tokens, preserving order and case."""
    tags = {}
    for value in re.split(r"[,;\s]+", text.strip()):
        token = value.lstrip("#")
        if token and re.fullmatch(r"\w+", token):
            tags.setdefault(token.casefold(), "#" + token)
    return list(tags.values())


def suggested_caption(template: str, category: str = "") -> str:
    """Offline starting point; users can replace it with their own copy."""
    endings = {
        "discovery": "Found something new for your rotation? Save it for later.",
        "mood & vibe": "Let this play for a minute and settle into the feeling.",
        "activity": "Keep this one around for your next session.",
        "relatable": "If this feels familiar, you're not the only one.",
        "curiosity": "Give it a listen and tell me what you hear.",
        "engagement": "I'd love to know what you think of this one.",
    }
    ending = endings.get(category.casefold(), "Save this if it fits your playlist.")
    return template.rstrip() + "\n" + ending


@dataclass(frozen=True)
class ResolvedHook:
    hook_id: str
    text: str
    caption: str
    hashtags: tuple[str, ...]


@dataclass(frozen=True)
class Hook:
    template: str
    category: str = ""
    mood: str = ""
    platform: str = ""
    tags: str = ""
    hook_id: str = field(default_factory=lambda: str(uuid.uuid4()))

    caption: str = ""
    hashtags: str = ""

    def __post_init__(self) -> None:
        for name in ("template", "category", "mood", "platform", "tags", "hook_id",
                     "caption", "hashtags"):
            if not isinstance(getattr(self, name), str):
                raise ValueError(f"{name} must be text.")
        if not self.template.strip() or not self.hook_id.strip():
            raise ValueError("A hook needs text and an ID.")

    @property
    def references(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys((*variable_names(self.template), *variable_names(self.caption))))

    def missing_variables(self, variables: dict[str, list[str]]) -> tuple[str, ...]:
        return tuple(name for name in self.references if not variables.get(name))

    def resolve(self, rng: random.Random, variables: dict[str, list[str]]) -> str:
        missing = self.missing_variables(variables)
        if missing:
            labels = ", ".join(f"[{name}]" for name in missing)
            raise ValueError(f"Check at least one confirmed value in Variables for: {labels}.")
        # A repeated reference uses the same candidate throughout the hook.
        values = {name: rng.choice(variables[name]) for name in self.references}
        return self._substitute(self.template, values)

    @staticmethod
    def _substitute(template: str, values: dict[str, str]) -> str:
        return VARIABLE_PATTERN.sub(
            lambda match: values[normalize_variable_name(match.group(1))], template
        )

    def resolve_post(
        self, rng: random.Random, variables: dict[str, list[str]],
        general_hashtags: str, hashtag_limit: int,
    ) -> ResolvedHook:
        missing = self.missing_variables(variables)
        if missing:
            raise ValueError("Missing checked values: " + ", ".join(missing))
        values = {name: rng.choice(variables[name]) for name in self.references}
        text = self._substitute(self.template, values)
        caption = self._substitute(self.caption, values) if self.caption.strip() else (
            suggested_caption(text, self.category)
        )
        inline = HASHTAG_PATTERN.findall(caption)
        caption = HASHTAG_PATTERN.sub("", caption).strip()
        general = normalize_hashtags(general_hashtags)
        rng.shuffle(general)
        tags = normalize_hashtags(" ".join([*inline, self.hashtags, *general]))[:hashtag_limit]
        if tags:
            caption = (caption + "\n\n" + " ".join(tags)).strip()
        return ResolvedHook(self.hook_id, text, caption, tuple(tags))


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


def _import_hook_entries(entries: list) -> list[Hook]:
    """Accept a lightweight array of strings and/or hook metadata objects."""
    if not isinstance(entries, list):
        raise ValueError("JSON hooks must be an array of strings or objects.")
    hooks = []
    for index, entry in enumerate(entries, start=1):
        try:
            if isinstance(entry, str):
                hooks.append(Hook(template=entry))
            elif isinstance(entry, dict):
                hooks.append(Hook(**entry))
            else:
                raise ValueError("Expected a text string or hook object.")
        except (TypeError, ValueError) as exc:
            raise ValueError(f"JSON hook {index}: {exc}") from exc
    return hooks


def _read_csv_hooks(source: Path) -> list[Hook]:
    """Read comma- or semicolon-separated UTF-8 CSV without splitting cell contents."""
    with source.open(encoding="utf-8-sig", newline="") as stream:
        header = stream.readline()
        header_line = 1
        while header and not header.strip():
            header = stream.readline()
            header_line += 1
        if not header:
            raise ValueError("CSV file is empty. Include a template header.")
        offset = stream.tell()
        try:
            delimiter = csv.Sniffer().sniff(header, delimiters=",;").delimiter
        except csv.Error:
            delimiter = ","
        try:
            columns = next(csv.reader([header], delimiter=delimiter, strict=True))
            columns = [column.strip().lower() for column in columns]
            aliases = {"hook": "template", "text": "template", "caption_template": "caption"}
            fields = [aliases.get(column, column) for column in columns]
            allowed = {
                "template", "category", "mood", "platform", "tags", "hook_id",
                "caption", "hashtags",
            }
            if "template" not in fields:
                raise ValueError("CSV needs a template column (or hook/text).")
            if len(set(fields)) != len(fields):
                raise ValueError("CSV has duplicate or conflicting column names.")
            unknown = set(fields) - allowed
            if unknown:
                raise ValueError("Unknown CSV column(s): " + ", ".join(sorted(unknown)))
            stream.seek(offset)
            reader = csv.reader(stream, delimiter=delimiter, strict=True)
            hooks = []
            for row in reader:
                line = reader.line_num + header_line
                if not any(value.strip() for value in row):
                    continue
                if len(row) != len(fields):
                    raise ValueError(
                        f"CSV row {line}: expected {len(fields)} cells, got {len(row)}. "
                        "Quote cells that contain delimiters."
                    )
                values = dict(zip(fields, row, strict=True))
                if not values.get("hook_id", "").strip():
                    values.pop("hook_id", None)
                try:
                    hooks.append(Hook(**values))
                except (TypeError, ValueError) as exc:
                    raise ValueError(f"CSV row {line}: {exc}") from exc
        except csv.Error as exc:
            raise ValueError(f"Malformed CSV: {exc}") from exc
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
    variable_selections: dict[str, list[str]] = field(default_factory=dict)
    text_effect_layers: list[TextEffectLayer] = field(default_factory=list)
    full_video: bool = True
    general_hashtags: str = ""
    hashtag_limit: int = MAX_CAPTION_HASHTAGS

    def __post_init__(self) -> None:
        if not isinstance(self.general_hashtags, str):
            raise ValueError("General hashtags must be text.")
        if (type(self.hashtag_limit) is not int
                or not 0 <= self.hashtag_limit <= MAX_CAPTION_HASHTAGS):
            raise ValueError(f"Hashtag limit must be between 0 and {MAX_CAPTION_HASHTAGS}.")
        if not isinstance(self.full_video, bool):
            raise ValueError("Full-video hook timing must be a boolean.")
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
        if not isinstance(self.variable_selections, dict):
            raise ValueError("Variable selections must contain named lists of checked values.")
        normalized = {}
        for raw_name, checked in self.variable_selections.items():
            name = normalize_variable_name(raw_name)
            if name in normalized or name not in self.variables:
                raise ValueError(f"Invalid or duplicate variable selection: [{name}].")
            if not isinstance(checked, list) or not all(
                isinstance(value, str) and value in self.variables[name] for value in checked
            ):
                raise ValueError(f"Selections for [{name}] must reference confirmed values.")
            normalized[name] = list(dict.fromkeys(checked))
        self.variable_selections = normalized
        if not isinstance(self.text_effect_layers, list) or not all(
            isinstance(layer, TextEffectLayer) for layer in self.text_effect_layers
        ):
            raise ValueError("Hook effects must contain text effect layers.")
        effect_ids = {layer.layer_id for layer in self.text_effect_layers}
        if len(effect_ids) != len(self.text_effect_layers):
            raise ValueError("Hook effect IDs must be unique.")

    @property
    def active_variables(self) -> dict[str, list[str]]:
        return {
            name: active_pool_values(name, self.variables, self.variable_selections)
            for name in self.variables
        }

    def with_track_metadata(self, *, artist_name: str = "", song_title: str = "") -> HookLibrary:
        """Return a job-specific snapshot; explicit metadata overrides checked pools."""
        library = deepcopy(self)
        for name, value in (("artist name", artist_name), ("song title", song_title)):
            value = value.strip()
            if value:
                library.variables[name] = [value]
                library.variable_selections[name] = [value]
        return library

    def ensure_references(self) -> None:
        """Register new placeholder names, leaving new pools empty until confirmed."""
        for hook in self.hooks:
            for name in hook.references:
                self.variables.setdefault(name, [])

    def validate_selection(self) -> None:
        if not self.enabled:
            return
        active = self.active_variables
        missing = dict.fromkeys(
            name for hook in self.selected for name in hook.missing_variables(active)
        )
        if missing:
            labels = ", ".join(f"[{name}]" for name in missing)
            raise ValueError(f"Selected hooks need checked values in Variables for: {labels}.")

    def resolve_hook(self, hook: Hook, rng: random.Random) -> str:
        return hook.resolve(rng, self.active_variables)

    @property
    def selected(self) -> list[Hook]:
        return [hook for hook in self.hooks if hook.hook_id in self.selected_ids]

    def to_dict(self) -> dict:
        return {
            "version": 3, "hooks": [asdict(hook) for hook in self.hooks],
            "variables": self.variables,
            "variable_selections": self.variable_selections,
            "selected_ids": self.selected_ids, "enabled": self.enabled,
            "full_video": self.full_video,
            "general_hashtags": self.general_hashtags, "hashtag_limit": self.hashtag_limit,
            "style": asdict(self.style),
            "text_effect_layers": [asdict(layer) for layer in self.text_effect_layers],
        }

    @classmethod
    def load(cls, path: str | Path) -> HookLibrary:
        data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
        return cls.from_dict(data)

    @classmethod
    def from_dict(cls, data: dict) -> HookLibrary:
        if not isinstance(data, dict) or data.get("version") not in (1, 2, 3):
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
            variable_selections=data.get("variable_selections", {}) if data["version"] == 3 else {},
            selected_ids=data.get("selected_ids", []),
            enabled=data.get("enabled", False),
            full_video=data.get("full_video", True),
            general_hashtags=data.get("general_hashtags", ""),
            hashtag_limit=data.get("hashtag_limit", MAX_CAPTION_HASHTAGS),
            style=TextOverlay(**data["style"]) if "style" in data else default_style(),
            text_effect_layers=[
                TextEffectLayer(**layer) for layer in data.get("text_effect_layers", [])
            ],
        )

    def save(self, path: str | Path) -> None:
        destination = Path(path)
        destination.parent.mkdir(parents=True, exist_ok=True)
        temporary = destination.with_name(destination.name + ".tmp")
        temporary.write_text(json.dumps(self.to_dict(), ensure_ascii=False, indent=2),
                             encoding="utf-8")
        temporary.replace(destination)

    @classmethod
    def starter(cls) -> HookLibrary:
        """Return a fresh editable library from the packaged, original starter pack."""
        resource = files("aesthetic_studio.text").joinpath("starter_hooks.json")
        return cls.from_dict(json.loads(resource.read_text(encoding="utf-8")))

    def add_starter_hooks(self) -> int:
        """Merge templates only; leave existing settings and candidate values intact."""
        return self._merge_hooks(self.starter().hooks)

    def import_hooks(self, path: str | Path) -> int:
        source = Path(path)
        suffix = source.suffix.lower()
        imported_variables = {}
        imported_selection: list[str] = []
        if suffix == ".json":
            data = json.loads(source.read_text(encoding="utf-8-sig"))
            if isinstance(data, dict) and "version" in data:
                imported = self.from_dict(data)
                incoming = imported.hooks
                imported_variables = imported.variables
                imported_selection = imported.selected_ids
            elif isinstance(data, list):
                incoming = _import_hook_entries(data)
            elif isinstance(data, dict) and "hooks" in data:
                incoming = _import_hook_entries(data["hooks"])
                _merge_variables(imported_variables, data.get("variables", {}))
            else:
                raise ValueError("JSON must contain a hook array or hook library object.")
        elif suffix == ".csv":
            incoming = _read_csv_hooks(source)
        elif suffix == ".txt":
            incoming = [
                Hook(template=line.strip())
                for line in source.read_text(encoding="utf-8-sig").splitlines()
                if line.strip()
            ]
        else:
            raise ValueError("Choose a .json, .csv or .txt hook file.")
        _merge_variables(self.variables, imported_variables)
        return self._merge_hooks(incoming, selected_ids=imported_selection)

    def _merge_hooks(
        self, incoming: list[Hook], *, selected_ids: list[str] | None = None,
    ) -> int:
        """Merge templates and map imported checks to the resulting local IDs."""
        existing = {hook.hook_id: hook for hook in self.hooks}
        signatures: dict[str, str] = {}
        for hook in self.hooks:
            signature = json.dumps(asdict(hook) | {"hook_id": ""}, sort_keys=True)
            signatures.setdefault(signature, hook.hook_id)
        imported_checks = set(selected_ids or [])
        selected = set(self.selected_ids)
        added = []
        for hook in incoming:
            source_id = hook.hook_id
            signature = json.dumps(asdict(hook) | {"hook_id": ""}, sort_keys=True)
            if signature in signatures:
                # A saved hook may already be present with a different ID.
                # Prefer the exact identity if it exists and has the same content.
                target_id = source_id if existing.get(source_id) == hook else signatures[signature]
            else:
                if source_id in existing:
                    hook = replace(hook, hook_id=str(uuid.uuid4()))
                target_id = hook.hook_id
                existing[target_id] = hook
                signatures[signature] = target_id
                added.append(hook)
            if source_id in imported_checks:
                selected.add(target_id)
        self.hooks.extend(added)
        self.selected_ids = [hook.hook_id for hook in self.hooks if hook.hook_id in selected]
        self.ensure_references()
        return len(added)

    def resolve_batch(self, seeds: tuple[int, ...]) -> list[str | None]:
        return [post.text if post else None for post in self.resolve_posts(seeds)]

    def resolve_posts(self, seeds: tuple[int, ...]) -> list[ResolvedHook | None]:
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
            result.append(hook.resolve_post(
                random.Random(f"hook-slot:{seed}"), self.active_variables,
                self.general_hashtags, self.hashtag_limit,
            ))
        return result

    def effective_overlay(self, overlay: TextOverlay, visual_end: float) -> TextOverlay | None:
        """Fit hook timing to the current video, shared by preview and export."""
        start = 0.0 if self.full_video else overlay.start_seconds
        duration = visual_end if self.full_video else min(
            overlay.duration_seconds, visual_end - start
        )
        if duration <= 0:
            return None
        total_fade = overlay.fade_in_seconds + overlay.fade_out_seconds
        fade_scale = min(1.0, duration / total_fade) if total_fade else 1.0
        return replace(
            overlay, start_seconds=start, duration_seconds=duration,
            fade_in_seconds=overlay.fade_in_seconds * fade_scale,
            fade_out_seconds=overlay.fade_out_seconds * fade_scale,
            animation_in_seconds=min(overlay.animation_in_seconds, duration),
            animation_out_seconds=min(overlay.animation_out_seconds, duration),
        )

    def apply(self, timeline: Timeline, text: str | None) -> Timeline:
        """Append a render-only overlay, bounded by the actual visual duration."""
        if text is None:
            return timeline
        end = max((item.end_seconds for item in timeline.items), default=0.0)
        overlay = self.effective_overlay(self.style, end)
        if overlay is None:
            return timeline
        overlay = replace(
            overlay, text=text, overlay_id=HOOK_OVERLAY_PREFIX + str(uuid.uuid4()),
        )
        return replace(
            timeline, text_overlays=[*timeline.text_overlays, overlay],
            hook_text_effect_layers=list(self.text_effect_layers),
        )
