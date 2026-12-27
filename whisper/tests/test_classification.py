import asyncio
import io
import json
from types import SimpleNamespace
import time
import unittest
from unittest.mock import patch

from classification import classify
from scenarios import Category, Scenario, ScenarioRegistry, ScenarioUI, UnknownCategory, load_scenarios


def _banking_scenario() -> Scenario:
    return Scenario(
        id="banking",
        name="은행 고객센터",
        description="카드·계좌 문의",
        ui=ScenarioUI("문의 안내 테스트", "문의 내용을 말해 보세요.", "카드 분실 신고합니다."),
        instructions="고객이 문의하는 은행 업무를 고르세요.",
        unknown=UnknownCategory("unknown", "기타/알 수 없음", "기타 문의"),
        greeting_prompt="안녕하세요.",
        categories=(
            Category("card", "카드", "신용카드, 체크카드, 분실", "7111", "카드 상담사입니다."),
            Category("account", "계좌", "입출금, 이체, 잔액", "7112", "계좌 상담사입니다."),
        ),
    )


class ClassificationTests(unittest.TestCase):
    def test_real_request_shape_and_probabilities(self):
        appliances = load_scenarios().default
        answer = {"answers": {"category": {"choice": "washer", "probabilities": {
            "washer": .98, "vacuum": .01, "aircon": .01, "unknown": 0}}}}
        with patch("classification.urllib.request.urlopen", return_value=io.BytesIO(json.dumps(answer).encode())) as send:
            result = classify("세탁기가 고장났어요", appliances)
        body = json.loads(send.call_args.args[0].data)
        self.assertEqual(body["state"]["transcript"], "세탁기가 고장났어요")
        self.assertEqual(set(body["questions"]["category"]["criteria"]), {"washer", "vacuum", "aircon", "unknown"})
        self.assertEqual(result["category"], "washer")
        self.assertEqual(result["probabilities"], answer["answers"]["category"]["probabilities"])

    def test_classify_supports_arbitrary_non_appliance_scenario(self):
        banking = _banking_scenario()
        answer = {"answers": {"category": {"choice": "card", "probabilities": {
            "card": .91, "account": .06, "unknown": .03}}}}
        with patch("classification.urllib.request.urlopen", return_value=io.BytesIO(json.dumps(answer).encode())) as send:
            result = classify("체크카드를 잃어버렸어요", banking)
        body = json.loads(send.call_args.args[0].data)
        self.assertEqual(body["questions"]["category"]["instructions"], banking.instructions)
        self.assertEqual(set(body["questions"]["category"]["criteria"]), {"card", "account", "unknown"})
        self.assertEqual(result["category"], "card")
        self.assertEqual(result["probabilities"]["card"], .91)

    def test_unknown_is_a_valid_classification(self):
        appliances = load_scenarios().default
        answer = {"answers": {"category": {"choice": "unknown", "probabilities": {
            "washer": .01, "vacuum": .01, "aircon": .01, "unknown": .97}}}}
        with patch("classification.urllib.request.urlopen", return_value=io.BytesIO(json.dumps(answer).encode())):
            result = classify("텔레비전 화면이 안 나와요", appliances)
        self.assertEqual(result["status"], "done")
        self.assertEqual(result["category"], "unknown")
        self.assertEqual(result["probabilities"]["unknown"], .97)

    def test_invalid_probabilities_rejected(self):
        appliances = load_scenarios().default
        for probabilities in ({"washer": 1}, {"washer": 2, "vacuum": -1, "aircon": 0, "unknown": 0},
                              {"washer": .1, "vacuum": .1, "aircon": .1, "unknown": .1}):
            answer = {"answers": {"category": {"choice": "washer", "probabilities": probabilities}}}
            with patch("classification.urllib.request.urlopen", return_value=io.BytesIO(json.dumps(answer).encode())):
                with self.assertRaises(ValueError):
                    classify("문의", appliances)


class WorkerTests(unittest.IsolatedAsyncioTestCase):
    async def test_failure_preserves_transcript_and_stale_work_is_ignored(self):
        from app import process_classifications

        appliances = load_scenarios().default
        payload = {"status": "done", "scenario": "appliances", "text": "세탁기", "classification": {"status": "pending"}}
        state = SimpleNamespace(results={"key": (time.monotonic() + 300, payload)}, classifications=asyncio.Queue())
        state.classifications.put_nowait(("key", appliances, {"text": "이전 문의"}, time.monotonic()))
        state.classifications.put_nowait(("key", appliances, payload, time.monotonic()))
        with patch("app.classify", side_effect=TimeoutError) as classify_mock:
            worker = asyncio.create_task(process_classifications(SimpleNamespace(state=state)))
            await asyncio.wait_for(state.classifications.join(), 2)
            worker.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await worker
        classify_mock.assert_called_once_with("세탁기", appliances)
        self.assertEqual(payload["text"], "세탁기")
        self.assertEqual(payload["status"], "done")
        self.assertEqual(payload["classification"]["status"], "failed")


class RoutingTests(unittest.IsolatedAsyncioTestCase):
    async def test_ready_filename_parsing(self):
        from app import parse_ready_filename

        self.assertEqual(
            parse_ready_filename("ready.appliances.internal.open-Ab12Cd34Ef.wav"),
            ("appliances", "internal", "open-Ab12Cd34Ef.wav"),
        )
        self.assertEqual(
            parse_ready_filename("ready.mobile-carrier.0123456789abcdef0123456789abcdef.open-Ab12Cd34Ef.wav"),
            ("mobile-carrier", "0123456789abcdef0123456789abcdef", "open-Ab12Cd34Ef.wav"),
        )
        with self.assertRaises(ValueError):
            parse_ready_filename("ready-invalid.wav")

    async def test_destinations_multi_scenario_and_call_isolation(self):
        from app import app, routing_result
        from fastapi import HTTPException

        appliances = load_scenarios().default
        banking = _banking_scenario()
        registry = ScenarioRegistry("appliances", [appliances, banking])
        entries = {}
        with patch.object(app.state, "results", entries, create=True), \
                patch.object(app.state, "scenarios", registry, create=True):
            cases = (
                ("appliances", "washer", "7101"),
                ("appliances", "vacuum", "7102"),
                ("appliances", "aircon", "7103"),
                ("appliances", "unknown", "failed"),
                ("banking", "card", "7111"),
                ("banking", "account", "7112"),
                ("banking", "washer", "failed"),  # Category from another scenario must not route.
            )
            for index, (scenario_id, category, destination) in enumerate(cases):
                key = f"open-{index:010d}.wav"
                entries[key] = (
                    time.monotonic() + 300,
                    {"status": "done", "scenario": scenario_id,
                     "classification": {"status": "done", "category": category}},
                )
                self.assertEqual(await routing_result(key), destination)
            self.assertEqual(await routing_result("open-9999999999.wav"), "pending")
            key = "open-0000000000.wav"
            entries[key] = (
                time.monotonic() + 300,
                {"status": "done", "scenario": "appliances", "classification": {"status": "failed"}},
            )
            self.assertEqual(await routing_result(key), "failed")
            self.assertEqual(await routing_result("open-0000000001.wav"), "7102")
            with self.assertRaises(HTTPException):
                await routing_result("../../other")
