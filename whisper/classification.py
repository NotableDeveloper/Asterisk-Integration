"""Scenario-driven Laya classification; does not transfer calls."""
import json
import math
import time
import urllib.request

from scenarios import Scenario


def classify(text: str, scenario: Scenario):
    criteria = scenario.criteria
    body = {
        "model": "multilingual",
        "state": {"transcript": text},
        "questions": {"category": {
            "type": "choice",
            "instructions": scenario.instructions,
            "criteria": criteria,
        }},
    }
    request = urllib.request.Request(
        "http://laya:8000/v1/systemone",
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    started = time.monotonic()
    with urllib.request.urlopen(request, timeout=10) as response:
        result = json.load(response)
    answer = result["answers"]["category"]
    probabilities = answer["probabilities"]
    if set(probabilities) != set(criteria) or answer["choice"] not in criteria:
        raise ValueError("Invalid category response")
    if any(type(p) not in (int, float) or not math.isfinite(p) or not 0 <= p <= 1
           for p in probabilities.values()):
        raise ValueError("Invalid probabilities")
    if not math.isclose(sum(probabilities.values()), 1, abs_tol=0.01):
        raise ValueError("Invalid probability sum")
    return {
        "status": "done",
        "category": answer["choice"],
        "probabilities": probabilities,
        "processing_seconds": round(time.monotonic() - started, 3),
    }
