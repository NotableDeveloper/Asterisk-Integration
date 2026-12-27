"""Static scenario configuration loader and validator."""

from dataclasses import dataclass
import json
import os
from pathlib import Path
import re

ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
EXTENSION_PATTERN = re.compile(r"^[0-9]{3,6}$")
RESERVED_EXTENSIONS = frozenset({"1001", "1002", "1003", "7000", "7200"})


@dataclass(frozen=True)
class Category:
    id: str
    label: str
    criteria: str
    extension: str
    agent_prompt: str


@dataclass(frozen=True)
class UnknownCategory:
    id: str
    label: str
    criteria: str


@dataclass(frozen=True)
class ScenarioUI:
    call_label: str
    call_hint: str
    example_inquiry: str


@dataclass(frozen=True)
class Scenario:
    id: str
    name: str
    description: str
    ui: ScenarioUI
    instructions: str
    unknown: UnknownCategory
    greeting_prompt: str
    categories: tuple[Category, ...]

    @property
    def criteria(self) -> dict[str, str]:
        items = {category.id: category.criteria for category in self.categories}
        items[self.unknown.id] = self.unknown.criteria
        return items

    @property
    def extensions(self) -> dict[str, str]:
        return {category.id: category.extension for category in self.categories}

    def public_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "ui": {
                "call_label": self.ui.call_label,
                "call_hint": self.ui.call_hint,
                "example_inquiry": self.ui.example_inquiry,
            },
            "categories": [
                {"id": category.id, "label": category.label, "extension": category.extension}
                for category in self.categories
            ],
            "unknown": {"id": self.unknown.id, "label": self.unknown.label},
        }


class ScenarioRegistry:
    def __init__(self, default_id: str, scenarios: list[Scenario]):
        self.default_id = default_id
        self._ordered = tuple(scenarios)
        self._by_id = {scenario.id: scenario for scenario in scenarios}

    @property
    def default(self) -> Scenario:
        return self._by_id[self.default_id]

    @property
    def ordered(self) -> tuple[Scenario, ...]:
        return self._ordered

    def get(self, scenario_id: str) -> Scenario | None:
        return self._by_id.get(scenario_id)

    def public_dict(self) -> dict:
        return {
            "default": self.default_id,
            "scenarios": [scenario.public_dict() for scenario in self._ordered],
        }


def default_scenarios_dir() -> Path:
    env_dir = os.environ.get("SCENARIOS_DIR")
    if env_dir:
        return Path(env_dir)
    local = Path(__file__).resolve().parent / "scenarios"
    if local.is_dir():
        return local
    return Path(__file__).resolve().parents[1] / "scenarios"


def _require_text(value, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty string")
    return value.strip()


def _require_id(value, field: str) -> str:
    text = _require_text(value, field)
    if not ID_PATTERN.fullmatch(text):
        raise ValueError(f"{field} must match {ID_PATTERN.pattern}: {text!r}")
    return text


def _load_scenario(path: Path, expected_id: str) -> Scenario:
    data = json.loads(path.read_text(encoding="utf-8"))
    scenario_id = _require_id(data.get("id"), f"{path}: id")
    if scenario_id != expected_id:
        raise ValueError(f"{path}: id {scenario_id!r} does not match directory {expected_id!r}")

    ui_raw = data.get("ui") or {}
    ui = ScenarioUI(
        call_label=_require_text(ui_raw.get("call_label"), f"{scenario_id}.ui.call_label"),
        call_hint=_require_text(ui_raw.get("call_hint"), f"{scenario_id}.ui.call_hint"),
        example_inquiry=_require_text(ui_raw.get("example_inquiry"), f"{scenario_id}.ui.example_inquiry"),
    )

    cls_raw = data.get("classification") or {}
    instructions = _require_text(cls_raw.get("instructions"), f"{scenario_id}.classification.instructions")
    unknown_raw = cls_raw.get("unknown") or {}
    unknown = UnknownCategory(
        id=_require_id(unknown_raw.get("id", "unknown"), f"{scenario_id}.classification.unknown.id"),
        label=_require_text(unknown_raw.get("label"), f"{scenario_id}.classification.unknown.label"),
        criteria=_require_text(unknown_raw.get("criteria"), f"{scenario_id}.classification.unknown.criteria"),
    )

    prompts_raw = data.get("prompts") or {}
    greeting_prompt = _require_text(prompts_raw.get("greeting"), f"{scenario_id}.prompts.greeting")

    raw_categories = data.get("categories")
    if not isinstance(raw_categories, list) or not raw_categories:
        raise ValueError(f"{scenario_id}.categories must be a non-empty list")

    categories: list[Category] = []
    seen_ids: set[str] = {unknown.id}
    for index, raw in enumerate(raw_categories):
        prefix = f"{scenario_id}.categories[{index}]"
        if not isinstance(raw, dict):
            raise ValueError(f"{prefix} must be an object")
        cat_id = _require_id(raw.get("id"), f"{prefix}.id")
        if cat_id in seen_ids:
            raise ValueError(f"{prefix}.id duplicates {cat_id!r}")
        seen_ids.add(cat_id)
        extension = _require_text(raw.get("extension"), f"{prefix}.extension")
        if not EXTENSION_PATTERN.fullmatch(extension):
            raise ValueError(f"{prefix}.extension must be 3-6 digits: {extension!r}")
        if extension in RESERVED_EXTENSIONS:
            raise ValueError(f"{prefix}.extension uses reserved extension {extension!r}")
        categories.append(Category(
            id=cat_id,
            label=_require_text(raw.get("label"), f"{prefix}.label"),
            criteria=_require_text(raw.get("criteria"), f"{prefix}.criteria"),
            extension=extension,
            agent_prompt=_require_text(raw.get("agent_prompt"), f"{prefix}.agent_prompt"),
        ))

    return Scenario(
        id=scenario_id,
        name=_require_text(data.get("name"), f"{scenario_id}.name"),
        description=_require_text(data.get("description"), f"{scenario_id}.description"),
        ui=ui,
        instructions=instructions,
        unknown=unknown,
        greeting_prompt=greeting_prompt,
        categories=tuple(categories),
    )


def load_scenarios(base_dir: Path | None = None) -> ScenarioRegistry:
    root = Path(base_dir) if base_dir is not None else default_scenarios_dir()
    index_path = root / "index.json"
    if not index_path.is_file():
        raise ValueError(f"Scenario index not found: {index_path}")
    index = json.loads(index_path.read_text(encoding="utf-8"))
    scenario_ids = index.get("scenarios")
    if not isinstance(scenario_ids, list) or not scenario_ids:
        raise ValueError("scenarios/index.json must define a non-empty 'scenarios' list")

    seen_scenarios: set[str] = set()
    seen_extensions: dict[str, str] = {}
    scenarios: list[Scenario] = []
    for raw_id in scenario_ids:
        scenario_id = _require_id(raw_id, "index.scenarios[]")
        if scenario_id in seen_scenarios:
            raise ValueError(f"Duplicate scenario id in index.json: {scenario_id!r}")
        seen_scenarios.add(scenario_id)
        scenario_path = root / scenario_id / "scenario.json"
        if not scenario_path.is_file():
            raise ValueError(f"Scenario definition not found: {scenario_path}")
        scenario = _load_scenario(scenario_path, scenario_id)
        for category in scenario.categories:
            owner = seen_extensions.get(category.extension)
            if owner is not None:
                raise ValueError(
                    f"Extension {category.extension!r} in {scenario.id}.{category.id} "
                    f"conflicts with {owner}"
                )
            seen_extensions[category.extension] = f"{scenario.id}.{category.id}"
        scenarios.append(scenario)

    default_id = _require_id(index.get("default"), "index.default")
    if default_id not in seen_scenarios:
        raise ValueError(f"Default scenario {default_id!r} is not listed in index.json")
    return ScenarioRegistry(default_id, scenarios)
