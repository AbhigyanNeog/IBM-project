#!/usr/bin/env bash
# ==============================================================================
# Module 5: Native Production Startup Script (POSIX / Linux / macOS)
# Air-Gapped High-Assurance Deployment
# ==============================================================================

set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
M5_ROOT="$(dirname "$SCRIPT_DIR")"
BACKEND_DIR="$M5_ROOT/backend"
FRONTEND_DIR="$M5_ROOT/operator-frontend"

echo "================================================================="
echo "  IBM Hierarchical Autonomous System - Module 5 Production Startup"
echo "  Profile: Air-Gapped Native Execution (Port 8005 & 5173)"
echo "================================================================="

# 1. Build frontend if dist does not exist
if [ ! -d "$FRONTEND_DIR/dist" ]; then
    echo "[1/4] Building Operator Frontend for Production..."
    cd "$FRONTEND_DIR"
    npm run build
fi

# 2. Start Backend
echo "[2/4] Starting Module 5 Backend Service on Port 8005..."
cd "$BACKEND_DIR"
python3 -m uvicorn app.main:app --host 127.0.0.1 --port 8005 > /tmp/module5_backend.log 2>&1 &
BACKEND_PID=$!
echo "Backend started with PID: $BACKEND_PID"
sleep 2

# 3. Trigger Ingress Poll
echo "[3/4] Triggering Ingress Poll..."
curl -s -X POST http://127.0.0.1:8005/api/v1/integrations/poll || true

# 4. Start Frontend
echo "[4/4] Starting Operator Frontend Production Server on Port 5173..."
cd "$FRONTEND_DIR"
npm run preview -- --port 5173 --host 127.0.0.1 > /tmp/module5_frontend.log 2>&1 &
FRONTEND_PID=$!
echo "Frontend started with PID: $FRONTEND_PID"

echo "================================================================="
echo "  Module 5 is running:"
echo "  Frontend Dashboard: http://127.0.0.1:5173"
echo "  Backend API:        http://127.0.0.1:8005/api/v1/health"
echo "================================================================="

