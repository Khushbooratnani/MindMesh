#!/usr/bin/env bash
# Idempotent, flock-protected supervisor for MindMesh working-copy PostgreSQL + FastAPI (port 8002).
# Safely survives SSH disconnects (setsid + /dev/null) and starts backend ONLY after DB readiness.
set -euo pipefail

PROJECT_ROOT="/home/coeai/mindmesh_copy/mindmesh"
PG_BIN="${PROJECT_ROOT}/postgres/bin"
PG_DATA="${PROJECT_ROOT}/data/postgres"
PG_LOG="${PROJECT_ROOT}/Logs/postgres_copy.log"
BACKEND_DIR="${PROJECT_ROOT}/backend/phase1_text_to_json_ingestion"
BACKEND_LOG="${PROJECT_ROOT}/Logs/backend_8002.log"
PYTHON_BIN="/home/coeai/mindmesh/environments/mindmesh/bin/python3"
LOCK_FILE="/tmp/mindmesh_copy_services.lock"

mkdir -p "${PROJECT_ROOT}/Logs"

exec 9>"${LOCK_FILE}"
if ! flock -n 9; then
  exit 0
fi

MODE="${1:---ensure}"

# 1. Verify existing PostgreSQL cluster (NEVER initialize or recreate)
if [ ! -f "${PG_DATA}/PG_VERSION" ]; then
  echo "[FATAL] Existing PostgreSQL cluster not found at ${PG_DATA}/PG_VERSION" >&2
  exit 1
fi

if ! "${PG_BIN}/pg_ctl" -D "${PG_DATA}" status >/dev/null 2>&1; then
  echo "[MindMesh] Starting PostgreSQL cluster ${PG_DATA}..."
  setsid "${PG_BIN}/pg_ctl" -D "${PG_DATA}" -l "${PG_LOG}" start </dev/null >/dev/null 2>&1
fi

# Wait up to 20s for PostgreSQL readiness on mindmesh_copy
DB_READY=0
for _ in $(seq 1 20); do
  if "${PG_BIN}/pg_isready" -h 127.0.0.1 -p 5432 -U coeai -d mindmesh_copy >/dev/null 2>&1; then
    DB_READY=1
    break
  fi
  sleep 1
done

if [ "${DB_READY}" -ne 1 ]; then
  echo "[FATAL] PostgreSQL mindmesh_copy failed readiness check on 127.0.0.1:5432" >&2
  exit 1
fi

# 2. Manage Backend on Port 8002 (deduplicate any stale/duplicate processes)
mapfile -t PIDS < <(pgrep -u coeai -f "uvicorn app\.main:app.*--port 8002" || true)

if [ "${MODE}" = "--restart-backend" ] && [ "${#PIDS[@]}" -gt 0 ]; then
  echo "[MindMesh] Stopping existing port 8002 PIDs: ${PIDS[*]}"
  kill -15 "${PIDS[@]}" 2>/dev/null || true
  for _ in $(seq 1 10); do
    sleep 1
    if ! pgrep -u coeai -f "uvicorn app\.main:app.*--port 8002" >/dev/null 2>&1; then
      break
    fi
  done
  REMAINING=$(pgrep -u coeai -f "uvicorn app\.main:app.*--port 8002" || true)
  if [ -n "${REMAINING}" ]; then
    kill -9 ${REMAINING} 2>/dev/null || true
    sleep 1
  fi
  PIDS=()
elif [ "${#PIDS[@]}" -gt 1 ]; then
  # Keep newest, terminate duplicates
  KEEP_PID="${PIDS[-1]}"
  for pid in "${PIDS[@]}"; do
    if [ "${pid}" != "${KEEP_PID}" ]; then
      kill -15 "${pid}" 2>/dev/null || true
    fi
  done
  PIDS=("${KEEP_PID}")
fi

if [ "${#PIDS[@]}" -eq 0 ]; then
  echo "[MindMesh] Starting FastAPI backend on 0.0.0.0:8002..."
  cd "${BACKEND_DIR}"
  setsid "${PYTHON_BIN}" -m uvicorn app.main:app --host 0.0.0.0 --port 8002 --timeout-keep-alive 30 </dev/null >>"${BACKEND_LOG}" 2>&1 &
  NEW_PID=$!
  for _ in $(seq 1 25); do
    if curl -sf --max-time 3 http://127.0.0.1:8002/health >/dev/null 2>&1; then
      echo "[MindMesh] Backend healthy (PID=${NEW_PID})"
      exit 0
    fi
    sleep 1
  done
  echo "[WARN] Backend started (PID=${NEW_PID}) but /health did not respond within 25s" >&2
  exit 1
fi

exit 0
