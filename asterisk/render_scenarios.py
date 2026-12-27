"""Render Asterisk dialplan snippets and collect audio prompts from scenarios/."""

from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parents[1]
WHISPER_DIR = ROOT / "whisper"
if WHISPER_DIR.is_dir() and str(WHISPER_DIR) not in sys.path:
    sys.path.insert(0, str(WHISPER_DIR))

from scenarios import ScenarioRegistry, load_scenarios


def render_dialplan(registry: ScenarioRegistry) -> str:
    lines = [
        "; Auto-generated from scenarios/ at image build time. Do not edit manually.",
        "[globals]",
        f"FCR_DEFAULT_SCENARIO={registry.default_id}",
        "",
        "[scenario-valid]",
    ]
    for scenario in registry.ordered:
        lines.append(f"exten => scn_{scenario.id},1,Return()")
    lines.extend(["", "[virtual-agents]"])
    for scenario in registry.ordered:
        for category in scenario.categories:
            lines.append(
                f"exten => {category.extension},1,Gosub(virtual-agent,s,1({scenario.id},{category.id}))"
            )
            lines.append(" same => n,Hangup()")
    lines.append("")
    return "\n".join(lines)


def build_asterisk_scenarios(scenarios_dir: Path, output_dir: Path) -> ScenarioRegistry:
    registry = load_scenarios(scenarios_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    sounds_root = output_dir / "sounds" / "scenarios"
    for scenario in registry.ordered:
        src_sounds = scenarios_dir / scenario.id / "sounds"
        dst_sounds = sounds_root / scenario.id
        dst_sounds.mkdir(parents=True, exist_ok=True)
        required = ["greeting.wav", *(f"agent-{category.id}.wav" for category in scenario.categories)]
        for filename in required:
            source = src_sounds / filename
            if not source.is_file():
                raise ValueError(f"Missing required audio prompt: {source}")
            shutil.copy2(source, dst_sounds / filename)
    (output_dir / "extensions-scenarios.conf").write_text(
        render_dialplan(registry), encoding="utf-8"
    )
    return registry


def main():
    if len(sys.argv) != 3:
        raise SystemExit(f"Usage: {sys.argv[0]} <scenarios_dir> <output_dir>")
    registry = build_asterisk_scenarios(Path(sys.argv[1]), Path(sys.argv[2]))
    print(
        f"Rendered {len(registry.ordered)} scenario(s); "
        f"default={registry.default_id}"
    )


if __name__ == "__main__":
    main()
