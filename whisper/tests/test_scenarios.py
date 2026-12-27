import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

from scenarios import load_scenarios


ROOT = Path(__file__).resolve().parents[2]


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _write_scenario(base: Path, scenario: dict, with_wavs: bool = False):
    folder = base / scenario["id"]
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "scenario.json").write_text(json.dumps(scenario, ensure_ascii=False), encoding="utf-8")
    if with_wavs:
        sounds = folder / "sounds"
        sounds.mkdir(exist_ok=True)
        (sounds / "greeting.wav").write_bytes(b"RIFF")
        for category in scenario["categories"]:
            (sounds / f"agent-{category['id']}.wav").write_bytes(b"RIFF")


def _sample_scenario(scenario_id="banking", ext_start=7111):
    return {
        "id": scenario_id,
        "name": "은행 고객센터",
        "description": "카드·계좌 문의를 담당 가상 상담사로 연결합니다.",
        "ui": {
            "call_label": "문의 안내 테스트",
            "call_hint": "안내를 듣고 문의 내용을 말해 보세요.",
            "example_inquiry": "카드를 분실해서 정지하고 싶어요.",
        },
        "classification": {
            "instructions": "고객이 문의하는 은행 업무를 고르세요.",
            "unknown": {
                "id": "unknown",
                "label": "기타/알 수 없음",
                "criteria": "지원 외 은행 문의 또는 불명확한 문의",
            },
        },
        "prompts": {
            "greeting": "안녕하세요. 상담 가능한 항목은 카드, 계좌입니다.",
        },
        "categories": [
            {
                "id": "card",
                "label": "카드",
                "criteria": "신용카드, 체크카드, 분실, 결제",
                "extension": str(ext_start),
                "agent_prompt": "카드 가상 상담사입니다.",
            },
            {
                "id": "account",
                "label": "계좌",
                "criteria": "입출금, 이체, 통장, 잔액",
                "extension": str(ext_start + 1),
                "agent_prompt": "계좌 가상 상담사입니다.",
            },
        ],
    }


class ScenarioLoaderTests(unittest.TestCase):
    def test_loads_repository_scenarios(self):
        registry = load_scenarios()
        self.assertEqual(registry.default_id, "appliances")
        self.assertEqual(
            [s.id for s in registry.ordered],
            ["appliances", "insurance", "hospital", "mart", "electronics"],
        )
        appliances = registry.default
        self.assertEqual([c.id for c in appliances.categories], ["washer", "vacuum", "aircon"])
        self.assertEqual(appliances.extensions, {"washer": "7101", "vacuum": "7102", "aircon": "7103"})
        self.assertEqual(registry.get("insurance").extensions, {"auto": "7111", "health": "7112", "travel": "7113"})
        self.assertEqual(registry.get("hospital").extensions, {"internal": "7121", "orthopedics": "7122", "dermatology": "7123"})
        self.assertEqual(registry.get("mart").extensions, {"fresh": "7131", "household": "7132", "processed": "7133"})
        self.assertEqual(registry.get("electronics").extensions, {"smartphone": "7141", "laptop": "7142", "tv": "7143"})
        public = registry.public_dict()
        self.assertEqual(public["default"], "appliances")
        self.assertEqual(len(public["scenarios"]), 5)
        self.assertEqual(public["scenarios"][0]["unknown"], {"id": "unknown", "label": "기타/알 수 없음"})

    def test_loads_multiple_scenarios_preserving_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            first = _sample_scenario("banking", 7111)
            second = _sample_scenario("telecom", 7121)
            (root / "index.json").write_text(
                json.dumps({"default": "telecom", "scenarios": ["banking", "telecom"]}),
                encoding="utf-8",
            )
            _write_scenario(root, first)
            _write_scenario(root, second)
            registry = load_scenarios(root)
            self.assertEqual(registry.default_id, "telecom")
            self.assertEqual([s.id for s in registry.ordered], ["banking", "telecom"])
            self.assertEqual(registry.get("banking").extensions, {"card": "7111", "account": "7112"})
            self.assertEqual(registry.get("telecom").extensions, {"card": "7121", "account": "7122"})

    def test_rejects_conflicting_extensions_across_scenarios(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "index.json").write_text(
                json.dumps({"default": "banking", "scenarios": ["banking", "telecom"]}),
                encoding="utf-8",
            )
            _write_scenario(root, _sample_scenario("banking", 7111))
            _write_scenario(root, _sample_scenario("telecom", 7112))
            with self.assertRaisesRegex(ValueError, "conflicts"):
                load_scenarios(root)

    def test_rejects_reserved_extension_and_unknown_id_collision(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "index.json").write_text(
                json.dumps({"default": "banking", "scenarios": ["banking"]}),
                encoding="utf-8",
            )
            bad_ext = _sample_scenario("banking", 7000)
            _write_scenario(root, bad_ext)
            with self.assertRaisesRegex(ValueError, "reserved"):
                load_scenarios(root)

            bad_id = _sample_scenario("banking", 7111)
            bad_id["categories"][0]["id"] = "unknown"
            _write_scenario(root, bad_id)
            with self.assertRaisesRegex(ValueError, "duplicates"):
                load_scenarios(root)

    def test_rejects_invalid_scenario_id_and_missing_default(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "index.json").write_text(
                json.dumps({"default": "missing", "scenarios": ["banking"]}),
                encoding="utf-8",
            )
            _write_scenario(root, _sample_scenario("banking", 7111))
            with self.assertRaisesRegex(ValueError, "Default scenario"):
                load_scenarios(root)

            (root / "index.json").write_text(
                json.dumps({"default": "_bad", "scenarios": ["_bad"]}),
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "must match"):
                load_scenarios(root)


@unittest.skipUnless((ROOT / "asterisk" / "render_scenarios.py").is_file(), "Requires repository root")
class AsteriskRenderTests(unittest.TestCase):
    def test_renders_multi_scenario_dialplan_and_copies_sounds(self):
        renderer = _load_module("render_scenarios", ROOT / "asterisk" / "render_scenarios.py")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "scenarios"
            out = Path(tmp) / "out"
            root.mkdir()
            (root / "index.json").write_text(
                json.dumps({"default": "banking", "scenarios": ["banking", "telecom"]}),
                encoding="utf-8",
            )
            _write_scenario(root, _sample_scenario("banking", 7111), with_wavs=True)
            _write_scenario(root, _sample_scenario("telecom", 7121), with_wavs=True)

            renderer.build_asterisk_scenarios(root, out)
            conf = (out / "extensions-scenarios.conf").read_text(encoding="utf-8")
            self.assertIn("FCR_DEFAULT_SCENARIO=banking", conf)
            self.assertIn("exten => scn_banking,1,Return()", conf)
            self.assertIn("exten => scn_telecom,1,Return()", conf)
            self.assertIn("exten => 7111,1,Gosub(virtual-agent,s,1(banking,card))", conf)
            self.assertIn("exten => 7122,1,Gosub(virtual-agent,s,1(telecom,account))", conf)
            self.assertTrue((out / "sounds" / "scenarios" / "banking" / "greeting.wav").is_file())
            self.assertTrue((out / "sounds" / "scenarios" / "telecom" / "agent-account.wav").is_file())

    def test_fails_fast_when_audio_prompt_is_missing(self):
        renderer = _load_module("render_scenarios", ROOT / "asterisk" / "render_scenarios.py")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "scenarios"
            out = Path(tmp) / "out"
            root.mkdir()
            (root / "index.json").write_text(
                json.dumps({"default": "banking", "scenarios": ["banking"]}),
                encoding="utf-8",
            )
            _write_scenario(root, _sample_scenario("banking", 7111), with_wavs=False)
            with self.assertRaisesRegex(ValueError, "Missing required audio prompt"):
                renderer.build_asterisk_scenarios(root, out)

    def test_repository_scenarios_build_cleanly(self):
        renderer = _load_module("render_scenarios", ROOT / "asterisk" / "render_scenarios.py")
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "out"
            registry = renderer.build_asterisk_scenarios(ROOT / "scenarios", out)
            self.assertEqual(registry.default_id, "appliances")
            self.assertEqual(len(registry.ordered), 5)
            for scenario in registry.ordered:
                self.assertTrue((out / "sounds" / "scenarios" / scenario.id / "greeting.wav").is_file())
                for category in scenario.categories:
                    self.assertTrue(
                        (out / "sounds" / "scenarios" / scenario.id / f"agent-{category.id}.wav").is_file()
                    )


@unittest.skipUnless((ROOT / "scripts" / "generate_prompts.py").is_file(), "Requires repository root")
class PromptGeneratorTests(unittest.TestCase):
    def test_collect_jobs_for_common_and_scenarios(self):
        generator = _load_module("generate_prompts", ROOT / "scripts" / "generate_prompts.py")
        all_jobs = generator.collect_jobs(ROOT / "scenarios", common_only=False, scenario_id=None, names=[])
        labels = [label for label, _, _ in all_jobs]
        # 2 common + 5 scenarios * (1 greeting + 3 virtual agents) = 22 jobs
        self.assertEqual(len(labels), 22)
        self.assertEqual(labels[:6], [
            "common/connecting",
            "common/route-failed",
            "appliances/greeting",
            "appliances/agent-washer",
            "appliances/agent-vacuum",
            "appliances/agent-aircon",
        ])
        self.assertIn("insurance/greeting", labels)
        self.assertIn("hospital/agent-orthopedics", labels)
        self.assertIn("mart/agent-fresh", labels)
        self.assertIn("electronics/agent-laptop", labels)
        single = generator.collect_jobs(ROOT / "scenarios", common_only=False, scenario_id="insurance", names=["greeting"])
        self.assertEqual([label for label, _, _ in single], ["insurance/greeting"])
