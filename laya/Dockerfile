FROM python:3.11-slim-bookworm

ENV HF_HOME=/models/huggingface \
    HF_HUB_DISABLE_TELEMETRY=1 \
    HF_HUB_DISABLE_XET=1 \
    PYTHONUNBUFFERED=1

RUN pip install --no-cache-dir --index-url https://download.pytorch.org/whl/cpu 'torch==2.8.0' \
    && pip install --no-cache-dir 'laya[serve]==0.5.3' \
    && useradd --create-home --uid 10001 app \
    && install -d -o app -g app /models

USER app
CMD ["laya-serve"]
