"""Product and unknown Laya classification; does not transfer calls."""
import json
import math
import time
import urllib.request

PRODUCTS = {
    "washer": "세탁기, 드럼세탁기, 세탁물 탈수와 세탁통 배수",
    "vacuum": "청소기, 로봇청소기, 먼지 흡입과 청소 브러시",
    "aircon": "에어컨, 실외기, 냉방과 찬바람",
    "unknown": "기타 제품, 지원 외 문의, 제품 식별 단서 부족, 복수 제품 중 상담 대상 불명",
}


def classify(text):
    body = {
        "model": "multilingual",
        "state": {"transcript": text},
        "questions": {"product": {
            "type": "choice",
            "instructions": "고객이 지금 상담받으려는 제품을 고르세요. 문제가 없다고 부정한 제품과 실제 문의 대상 제품을 구분하세요. 지원 외 제품이거나 상담 대상이 불분명하면 unknown을 고르세요.",
            "criteria": PRODUCTS,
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
    answer = result["answers"]["product"]
    probabilities = answer["probabilities"]
    if set(probabilities) != set(PRODUCTS) or answer["choice"] not in PRODUCTS:
        raise ValueError("Invalid product response")
    if any(type(p) not in (int, float) or not math.isfinite(p) or not 0 <= p <= 1
           for p in probabilities.values()):
        raise ValueError("Invalid probabilities")
    if not math.isclose(sum(probabilities.values()), 1, abs_tol=0.01):
        raise ValueError("Invalid probability sum")
    return {"status": "done", "product": answer["choice"],
            "probabilities": probabilities,
            "processing_seconds": round(time.monotonic() - started, 3)}
