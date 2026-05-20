FROM python:3.12-slim AS base

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# System dependencies (minimal: pandas/numpy wheels are pre-built)
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential curl tzdata ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Install Python deps first for layer caching
COPY requirements.txt /app/requirements.txt
RUN pip install --upgrade pip && pip install -r requirements.txt

# Copy source
COPY . /app

# Non-root user
RUN useradd -m -u 10001 apex && chown -R apex:apex /app
USER apex

# Healthcheck hits the FastAPI /health endpoint
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=5 \
    CMD curl -fsS http://127.0.0.1:8080/health || exit 1

EXPOSE 8080

CMD ["python", "-m", "apex_fx_bot"]
