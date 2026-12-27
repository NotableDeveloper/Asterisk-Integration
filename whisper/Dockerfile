FROM python:3.11-slim-bookworm

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    HF_HOME=/models/huggingface

RUN apt-get update \
    && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 app \
    && mkdir -p /models \
    && chown app:app /models

WORKDIR /app
COPY whisper/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY whisper/app.py whisper/classification.py whisper/scenarios.py ./
COPY whisper/tests/ tests/
COPY scenarios/ scenarios/
USER app
EXPOSE 8000
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--no-access-log"]
