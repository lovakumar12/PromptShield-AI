# syntax=docker/dockerfile:1

# --- Stage 1: Dependency Builder ---
FROM python:3.12-slim AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /build

COPY requirements.txt .
RUN pip install --upgrade pip \
    && pip install --prefix=/install -r requirements.txt

# --- Stage 2: Hardened Runtime Container ---
FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8000 \
    AWS_REGION=us-east-1 \
    USE_MOCK_BEDROCK=false

WORKDIR /app

# Create a non-root user for container security hardening
RUN groupadd --gid 10001 promptshield \
    && useradd --uid 10001 --gid promptshield --shell /bin/false --create-home promptshield

COPY --from=builder /install /usr/local
COPY backend ./backend
COPY frontend ./frontend

RUN chown -R promptshield:promptshield /app

USER promptshield

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health').read()"

CMD ["uvicorn", "backend.app:app", "--host", "0.0.0.0", "--port", "8000"]
