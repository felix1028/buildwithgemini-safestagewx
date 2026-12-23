# Render Free Web Service (512 MB RAM) and portable single-container build for SafeStageWX.
# Runs as non-root UID 1000 on port 10000 (or $PORT) with zero GCP/Vertex AI billing dependencies.
FROM python:3.11.11-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PORT=10000 \
    GOOGLE_GENAI_USE_VERTEXAI=FALSE \
    GEMINI_MODEL=gemini-3.5-flash-lite \
    SQLITE_DB_PATH=/home/user/data/safestagewx_events.db

RUN useradd -m -u 1000 user \
    && mkdir -p /home/user/data \
    && chown user:user /home/user/data \
    && chmod 700 /home/user/data

WORKDIR /app

COPY event-weather-safeguard/requirements-hf.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY event-weather-safeguard/app ./app
COPY event-weather-safeguard/frontend/static ./frontend/static

USER user

EXPOSE 10000

CMD ["sh", "-c", "exec uvicorn app.fast_api_app:app --host 0.0.0.0 --port ${PORT:-10000} --proxy-headers --limit-concurrency 32"]
