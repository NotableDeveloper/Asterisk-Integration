"""Build fixed Korean 8kHz mono 16-bit PCM WAV prompts; no runtime TTS needed.

Supports macOS (Yuna via `say` + `ffmpeg`) and Windows (Korean SAPI voice via PowerShell `System.Speech`).
"""

import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "whisper"))

from scenarios import load_scenarios

COMMON_PROMPTS = ("connecting", "route-failed")

WINDOWS_TTS_SCRIPT = r"""
param([string]$ManifestPath)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Speech
$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer
$voice = $synth.GetInstalledVoices() |
    Where-Object { $_.Enabled -and $_.VoiceInfo.Culture.Name -like 'ko*' } |
    Select-Object -First 1
if (-not $voice) {
    throw 'No enabled Korean (ko-KR) System.Speech voice is installed on Windows.'
}
$synth.SelectVoice($voice.VoiceInfo.Name)
$synth.Rate = 0
$format = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(
    8000,
    [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen,
    [System.Speech.AudioFormat.AudioChannel]::Mono
)
$jobs = Get-Content -Raw -Encoding UTF8 -Path $ManifestPath | ConvertFrom-Json
foreach ($job in $jobs) {
    $parent = Split-Path -Parent $job.target
    if ($parent) { New-Item -ItemType Directory -Force -Path $parent | Out-Null }
    $synth.SetOutputToWaveFile($job.target, $format)
    $synth.Speak($job.text)
    $synth.SetOutputToNull()
}
$synth.Dispose()
"""


def collect_jobs(scenarios_dir: Path, common_only: bool, scenario_id: str | None, names: list[str]):
    registry = load_scenarios(scenarios_dir)
    jobs: list[tuple[str, str, Path]] = []

    if not scenario_id:
        sounds_dir = ROOT / "asterisk" / "sounds"
        for name in COMMON_PROMPTS:
            if names and name not in names:
                continue
            text = (sounds_dir / f"{name}.txt").read_text(encoding="utf-8").strip()
            jobs.append((f"common/{name}", text, sounds_dir / f"{name}.wav"))

    if not common_only:
        if scenario_id:
            scenario = registry.get(scenario_id)
            if scenario is None:
                available = ", ".join(item.id for item in registry.ordered)
                raise SystemExit(f"Unknown scenario {scenario_id!r}. Available: {available}")
            targets = [scenario]
        else:
            targets = list(registry.ordered)

        for scenario in targets:
            sounds_dir = scenarios_dir / scenario.id / "sounds"
            scenario_prompts = [("greeting", scenario.greeting_prompt)]
            for category in scenario.categories:
                scenario_prompts.append((f"agent-{category.id}", category.agent_prompt))
            available_names = {name for name, _ in scenario_prompts}
            if scenario_id and names:
                unknown = [name for name in names if name not in available_names]
                if unknown:
                    raise SystemExit(
                        f"Unknown prompt(s) for {scenario.id}: {', '.join(unknown)}. "
                        f"Available: {', '.join(name for name, _ in scenario_prompts)}"
                    )
            for name, text in scenario_prompts:
                if names and name not in names:
                    continue
                jobs.append((f"{scenario.id}/{name}", text, sounds_dir / f"{name}.wav"))

    if names and not jobs:
        raise SystemExit(f"No matching prompts found for: {', '.join(names)}")
    return jobs


def generate_macos(jobs: list[tuple[str, str, Path]]):
    for command in ("say", "ffmpeg"):
        if not shutil.which(command):
            raise SystemExit(f"{command} is required to regenerate the checked-in WAV prompts on macOS")

    with tempfile.TemporaryDirectory(prefix="fcr-prompts-") as directory:
        for index, (label, text, target) in enumerate(jobs):
            target.parent.mkdir(parents=True, exist_ok=True)
            source = Path(directory) / f"prompt-{index}.txt"
            source.write_text(text + "\n", encoding="utf-8")
            intermediate = Path(directory) / f"prompt-{index}.aiff"
            subprocess.run(["say", "-v", "Yuna", "-r", "170", "-f", str(source), "-o", str(intermediate)], check=True)
            subprocess.run([
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(intermediate),
                "-ar", "8000", "-ac", "1", "-c:a", "pcm_s16le", "-map_metadata", "-1", str(target),
            ], check=True)
            print(f"Created {target.relative_to(ROOT)} ({label})")


def generate_windows(jobs: list[tuple[str, str, Path]]):
    shell = shutil.which("powershell") or shutil.which("pwsh")
    if not shell:
        raise SystemExit("powershell is required to regenerate WAV prompts on Windows")

    with tempfile.TemporaryDirectory(prefix="fcr-prompts-") as directory:
        manifest = Path(directory) / "jobs.json"
        script = Path(directory) / "tts.ps1"
        payload = [{"text": text, "target": str(target)} for _, text, target in jobs]
        manifest.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        script.write_text(WINDOWS_TTS_SCRIPT, encoding="utf-8")
        subprocess.run(
            [shell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script), str(manifest)],
            check=True,
        )
    for label, _, target in jobs:
        print(f"Created {target.relative_to(ROOT)} ({label})")


def main():
    parser = argparse.ArgumentParser(description="Generate Asterisk WAV prompts from scenario definitions.")
    parser.add_argument("--scenario", help="Generate prompts for a single scenario ID")
    parser.add_argument("--common", action="store_true", help="Generate only shared prompts (connecting, route-failed)")
    parser.add_argument("--engine", choices=("auto", "macos", "windows"), default="auto", help="TTS engine backend")
    parser.add_argument("--list", action="store_true", help="List prompt targets without generating audio")
    parser.add_argument("names", nargs="*", help="Optional prompt names (e.g. greeting agent-washer connecting)")
    args = parser.parse_args()
    if args.common and args.scenario:
        parser.error("Cannot combine --common and --scenario")

    jobs = collect_jobs(ROOT / "scenarios", args.common, args.scenario, args.names)
    if args.list:
        for label, text, target in jobs:
            print(f"{label} -> {target.relative_to(ROOT)}")
            print(f"  {text}")
        return

    engine = args.engine
    if engine == "auto":
        engine = "windows" if sys.platform == "win32" else "macos"

    if engine == "windows":
        generate_windows(jobs)
    else:
        generate_macos(jobs)


if __name__ == "__main__":
    main()
