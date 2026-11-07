# ==============================================================================
# Module 4: Central AI & Human Approval Service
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

# Ensure data directory exists for SQLite database persistence
RUN mkdir -p /app/data

ENV PATH=/root/.local/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app \
    MODULE4_HOST=0.0.0.0 \
    MODULE4_PORT=8004 \
    MODULE4_DB_PATH=/app/data/approval_service.db

EXPOSE 8004

HEALTHCHECK --interval=15s --timeout=5s --start-period=5s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8004/health')" || exit 1

CMD ["python", "run_server.py", "--host", "0.0.0.0", "--port", "8004"]
