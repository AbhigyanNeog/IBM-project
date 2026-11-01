# ==============================================================================
# Module 5 Backend: State Projection & Real-Time Sync Service
# Air-Gapped Production Container
# ==============================================================================

FROM python:3.11-slim as base

# Set environment variables for production execution
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app \
    PORT=8005 \
    HOST=0.0.0.0 \
    OPERATIONAL_MODE=offline

WORKDIR /app

# Install system dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Copy dependency specifications
COPY requirements.txt .

# Install Python dependencies
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir -r requirements.txt

# Copy application source code
COPY app/ ./app/

# Create a dedicated unprivileged user for security compliance
RUN groupadd -r module5 && useradd -r -g module5 -d /app module5 && \
    chown -R module5:module5 /app

USER module5

# Expose FastAPI REST and WebSocket port
EXPOSE 8005

# Health check against authoritative health endpoint
HEALTHCHECK --interval=15s --timeout=5s --start-period=5s --retries=3 \
    CMD curl -f http://127.0.0.1:8005/api/v1/health || exit 1

# Production entrypoint using Uvicorn
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8005", "--workers", "1", "--no-access-log"]

