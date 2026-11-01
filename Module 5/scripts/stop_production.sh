#!/usr/bin/env bash
# ==============================================================================
# Module 5: Native Production Shutdown Script (POSIX / Linux / macOS)
# ==============================================================================

echo "Stopping Module 5 production services..."
pkill -f "uvicorn app.main:app.*8005" || true
pkill -f "vite.*preview.*5173" || true
echo "Module 5 services stopped."

