"""Local CPU transcription with asynchronous Laya product classification."""

import asyncio
from contextlib import asynccontextmanager, suppress
from pathlib import Path
import re
import io
import logging
import time
import wave

from classification import classify

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import PlainTextResponse
from faster_whisper import WhisperModel
from huggingface_hub import snapshot_download
from starlette.concurrency import run_in_threadpool


MODEL_ID = "Systran/faster-whisper-small"
MODEL_REVISION = "536b0662742c02347bc0e980a01041f333bce120"
MAX_BYTES = 16 * 1024 * 1024
MAX_SECONDS = 120
INQUIRIES = Path("/inquiries")
RESULT_TTL = 300
logger = logging.getLogger("uvicorn.error")


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("Loading multilingual Whisper small, device=cpu, compute_type=int8")
    model_path = snapshot_download(
        MODEL_ID,
        revision=MODEL_REVISION,
        allow_patterns=["config.json", "model.bin", "tokenizer.json", "vocabulary.*", "preprocessor_config.json"],
    )
    app.state.model = WhisperModel(
        model_path, device="cpu", compute_type="int8", cpu_threads=4,
        num_workers=1, local_files_only=True,
    )
    app.state.inference_lock = asyncio.Lock()
    logger.info("Whisper model ready")
    app.state.results = {}
    app.state.classifications = asyncio.Queue(maxsize=16)
    classifier = asyncio.create_task(process_classifications(app))
    worker = asyncio.create_task(process_inquiries(app))
    try:
        yield
    finally:
        worker.cancel()
        classifier.cancel()
        with suppress(asyncio.CancelledError):
            await worker
        with suppress(asyncio.CancelledError):
            await classifier
        del app.state.model


app = FastAPI(title="Fast Contact Router — Whisper", lifespan=lifespan)


@app.get("/health")
async def health():
    return {
        "status": "ok", "model": MODEL_ID, "revision": MODEL_REVISION,
        "device": "cpu", "compute_type": "int8", "vad_filter": False,
    }


def validate_wav(audio: bytes, max_seconds: int = MAX_SECONDS) -> float:
    try:
        with wave.open(io.BytesIO(audio), "rb") as file:
            if file.getsampwidth() != 2 or file.getnchannels() not in (1, 2):
                raise HTTPException(422, "WAV must be 16-bit PCM, mono or stereo")
            if not 8000 <= file.getframerate() <= 48000:
                raise HTTPException(422, "WAV sample rate must be 8000–48000 Hz")
            duration = file.getnframes() / file.getframerate()
            if not 0 < duration <= max_seconds:
                raise HTTPException(422, f"WAV duration must be greater than 0 and at most {max_seconds} seconds")
            expected = file.getnframes() * file.getnchannels() * file.getsampwidth()
            if len(file.readframes(file.getnframes())) != expected:
                raise HTTPException(422, "Truncated WAV data")
            return duration
    except (wave.Error, EOFError) as error:
        raise HTTPException(422, "Invalid PCM WAV file") from error


def transcribe(model: WhisperModel, audio: bytes, duration: float):
    started = time.monotonic()
    segments, _ = model.transcribe(
        io.BytesIO(audio), language="ko", task="transcribe", beam_size=1,
        vad_filter=False, condition_on_previous_text=False,
    )
    text = "".join(segment.text for segment in segments).strip()
    return {"text": text, "language": "ko", "audio_seconds": duration,
            "processing_seconds": round(time.monotonic() - started, 3)}


@app.post("/transcribe")
async def transcribe_audio(request: Request):
    # Reject rather than build an unbounded inference queue.
    lock = request.app.state.inference_lock
    if lock.locked():
        raise HTTPException(429, "Whisper is busy; retry later", headers={"Retry-After": "1"})
    async with lock:
        audio = bytearray()
        async for chunk in request.stream():
            if len(audio) + len(chunk) > MAX_BYTES:
                raise HTTPException(413, "Audio exceeds 16 MiB")
            audio.extend(chunk)
        data = bytes(audio)
        duration = validate_wav(data)
        try:
            return await run_in_threadpool(transcribe, request.app.state.model, data, duration)
        except Exception as error:
            # Do not include customer text/audio in logs or API errors.
            logger.error("Whisper inference failed (%s)", type(error).__name__)
            raise HTTPException(500, "Transcription failed") from error


def transcribe_recording(model, path):
    audio = path.read_bytes()
    # The recording includes the initial 30s wait and the 120s speech window.
    duration = validate_wav(audio, max_seconds=152)
    return transcribe(model, audio, duration)


async def process_inquiries(app):
    while True:
        for key, (expires, _) in list(app.state.results.items()):
            if expires <= time.monotonic():
                del app.state.results[key]
        for path in sorted(INQUIRIES.glob("ready-*.wav"), key=lambda p: p.stat().st_mtime):
            _, key, call_id = path.name.split("-", 2)
            try:
                async with app.state.inference_lock:
                    result = await run_in_threadpool(transcribe_recording, app.state.model, path)
                payload = {"status": "done", **result,
                           "classification": {"status": "pending" if result["text"] else "skipped"}}
            except Exception:
                logger.exception("Call recording transcription failed")
                payload = {"status": "failed"}
            entry = (time.monotonic() + RESULT_TTL, payload)
            app.state.results[call_id] = entry
            if key != "internal":
                app.state.results[key] = entry
            if payload.get("classification", {}).get("status") == "pending":
                try:
                    app.state.classifications.put_nowait((call_id, payload, time.monotonic()))
                except asyncio.QueueFull:
                    payload["classification"] = {"status": "failed", "reason": "busy"}
            path.unlink(missing_ok=True)
        await asyncio.sleep(0.5)


async def process_classifications(app):
    while True:
        key, payload, queued = await app.state.classifications.get()
        try:
            entry = app.state.results.get(key)
            if not entry or entry[1] is not payload or entry[0] <= time.monotonic():
                continue
            if time.monotonic() - queued > 30:
                payload["classification"] = {"status": "failed", "reason": "busy"}
                continue
            try:
                result = await run_in_threadpool(classify, payload["text"])
            except Exception as error:
                logger.warning("Laya classification failed (%s)", type(error).__name__)
                result = {"status": "failed", "reason": "unavailable"}
            # A late result must not replace another inquiry using the same lookup key.
            entry = app.state.results.get(key)
            if entry and entry[1] is payload and entry[0] > time.monotonic():
                payload["classification"] = result
        finally:
            app.state.classifications.task_done()


@app.get("/inquiries/{key}")
async def inquiry_result(key: str):
    if not re.fullmatch(r"[0-9a-f]{32}", key):
        raise HTTPException(404)
    entry = app.state.results.get(key)
    if entry and entry[0] > time.monotonic():
        return entry[1]
    if any(INQUIRIES.glob(f"ready-{key}-*.wav")):
        return {"status": "processing"}
    raise HTTPException(404)


@app.get("/routing/{call_id}", response_class=PlainTextResponse)
async def routing_result(call_id: str):
    # Asterisk's mktemp identifier is independent of the browser-supplied lookup key.
    if not re.fullmatch(r"open-[A-Za-z0-9]{10}\.wav", call_id):
        raise HTTPException(404)
    entry = app.state.results.get(call_id)
    if not entry or entry[0] <= time.monotonic():
        return "pending"
    payload = entry[1]
    classification = payload.get("classification", {})
    if classification.get("status") == "done":
        return {"washer": "7101", "vacuum": "7102", "aircon": "7103"}.get(classification.get("product"), "failed")
    if payload["status"] == "failed" or classification.get("status") in ("failed", "skipped"):
        return "failed"
    return "pending"
