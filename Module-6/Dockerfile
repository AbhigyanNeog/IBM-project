# ==============================================================================
# Module 6: Integration Bus Gateway & Adapters
# Production Container
# ==============================================================================

FROM python:3.11-slim as builder

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir --user \
    --trusted-host pypi.org \
    --trusted-host files.pythonhosted.org \
    -r requirements.txt

FROM python:3.11-slim

WORKDIR /app

COPY --from=builder /root/.local /root/.local
COPY . /app

# Create directory for runtime checkpoints and audit data
RUN mkdir -p /app/data

ENV PATH=/root/.local/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/src:/app \
    NATS_URL=nats://nats:4222 \
    GATEWAY_HOST=0.0.0.0 \
    GATEWAY_PORT=8000

EXPOSE 8000

HEALTHCHECK --interval=15s --timeout=5s --start-period=5s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health')" || exit 1

CMD ["python", "scripts/run_gateway.py", "--host", "0.0.0.0", "--port", "8000", "--nats-url", "nats://nats:4222"]
