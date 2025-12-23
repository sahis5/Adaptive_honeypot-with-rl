# backend/Dockerfile
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

# system deps
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    ca-certificates \
    libpq-dev \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# ⬇️ FIXED PATH (NO "backend/" PREFIX)
COPY requirements.txt /app/requirements.txt

RUN python -m pip install --upgrade pip setuptools wheel
RUN pip install -r /app/requirements.txt

# copy backend source
COPY . /app/backend

# non-root user
RUN useradd -ms /bin/bash appuser

# create writable data dir
RUN mkdir -p /app/data \
    && mkdir -p /var/log/adaptive \
    && chown -R appuser:appuser /app /var/log/adaptive


USER appuser

ENV PYTHONPATH=/app

CMD gunicorn backend.app:app \
    --bind 0.0.0.0:5000 \
    --workers 1 \
    --threads 1 \
    --timeout 120 \
    --max-requests 1000 \
    --max-requests-jitter 100
