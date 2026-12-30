# syntax=docker/dockerfile:1
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PORT=8080 \
    AI_FREE_TIER_ONLY=1 \
    GEMINI_FREE_DAILY_LIMIT=1200 \
    STORAGE_BACKEND=auto

WORKDIR /app

# Create non-root runtime user for Google Cloud Run security best practices.
RUN adduser --disabled-password --gecos "" appuser

COPY requirements.txt .
RUN pip install --upgrade pip && pip install -r requirements.txt

COPY --chown=appuser:appuser app.py document_processor.py storage_backend.py pptx_builder.py clinical_tools.py clinical_fts_engine.py medref_ai_engine.py qbank_engine.py admin_engine.py features_blueprint.py ./
COPY --chown=appuser:appuser static ./static
COPY --chown=appuser:appuser templates ./templates

USER appuser

EXPOSE 8080

# Default 2 workers x 4 threads balances concurrency and memory (~350 MB RSS) with 180s timeout for AI/OCR.
CMD ["sh", "-c", "exec gunicorn --bind 0.0.0.0:${PORT:-8080} --workers ${GUNICORN_WORKERS:-2} --threads ${GUNICORN_THREADS:-4} --timeout ${GUNICORN_TIMEOUT:-180} --graceful-timeout 30 --keep-alive 5 app:app"]
