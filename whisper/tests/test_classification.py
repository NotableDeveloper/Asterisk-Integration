import asyncio
import io
import json
from types import SimpleNamespace
import time
import unittest
from unittest.mock import patch

from classification import classify
from app import process_classifications


class ClassificationTests(unittest.TestCase):
    def test_real_request_shape_and_probabilities(self):
        answer = {"answers": {"product": {"choice": "washer", "probabilities": {
            "washer": .98, "vacuum": .01, "aircon": .01, "unknown": 0}}}}
        with patch("classification.urllib.request.urlopen", return_value=io.BytesIO(json.dumps(answer).encode())) as send:
            result = classify("세탁기가 고장났어요")
        body = json.loads(send.call_args.args[0].data)
        self.assertEqual(body["state"]["transcript"], "세탁기가 고장났어요")
        self.assertEqual(result["probabilities"], answer["answers"]["product"]["probabilities"])

    def test_unknown_is_a_valid_classification(self):
        answer = {"answers": {"product": {"choice": "unknown", "probabilities": {
            "washer": .01, "vacuum": .01, "aircon": .01, "unknown": .97}}}}
        with patch("classification.urllib.request.urlopen", return_value=io.BytesIO(json.dumps(answer).encode())):
            result = classify("텔레비전 화면이 안 나와요")
        self.assertEqual(result["status"], "done")
        self.assertEqual(result["product"], "unknown")
        self.assertEqual(result["probabilities"]["unknown"], .97)

    def test_invalid_probabilities_rejected(self):
        for probabilities in ({"washer": 1}, {"washer": 2, "vacuum": -1, "aircon": 0, "unknown": 0},
                              {"washer": .1, "vacuum": .1, "aircon": .1, "unknown": .1}):
            answer = {"answers": {"product": {"choice": "washer", "probabilities": probabilities}}}
            with patch("classification.urllib.request.urlopen", return_value=io.BytesIO(json.dumps(answer).encode())):
                with self.assertRaises(ValueError):
                    classify("문의")


class WorkerTests(unittest.IsolatedAsyncioTestCase):
    async def test_failure_preserves_transcript_and_stale_work_is_ignored(self):
        payload = {"status": "done", "text": "세탁기", "classification": {"status": "pending"}}
        state = SimpleNamespace(results={"key": (time.monotonic() + 300, payload)}, classifications=asyncio.Queue())
        state.classifications.put_nowait(("key", {"text": "이전 문의"}, time.monotonic()))
        state.classifications.put_nowait(("key", payload, time.monotonic()))
        with patch("app.classify", side_effect=TimeoutError) as classify_mock:
            worker = asyncio.create_task(process_classifications(SimpleNamespace(state=state)))
            await asyncio.wait_for(state.classifications.join(), 2)
            worker.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await worker
        classify_mock.assert_called_once_with("세탁기")
        self.assertEqual(payload["text"], "세탁기")
        self.assertEqual(payload["status"], "done")
        self.assertEqual(payload["classification"]["status"], "failed")

class RoutingTests(unittest.IsolatedAsyncioTestCase):
    async def test_destinations_failure_and_call_isolation(self):
        from app import app, routing_result
        from fastapi import HTTPException
        entries = {}
        with patch.object(app.state, "results", entries, create=True):
            for index, (product, destination) in enumerate((("washer", "7101"), ("vacuum", "7102"), ("aircon", "7103"), ("unknown", "failed"))):
                key = f"open-{index:010d}.wav"
                entries[key] = (time.monotonic() + 300, {"status": "done", "classification": {"status": "done", "product": product}})
                self.assertEqual(await routing_result(key), destination)
            self.assertEqual(await routing_result("open-9999999999.wav"), "pending")
            key = "open-0000000000.wav"
            entries[key] = (time.monotonic() + 300, {"status": "done", "classification": {"status": "failed"}})
            self.assertEqual(await routing_result(key), "failed")
            self.assertEqual(await routing_result("open-0000000001.wav"), "7102")
            with self.assertRaises(HTTPException):
                await routing_result("../../other")
