#!/bin/sh
# KRUGGAR_ROLE: api (HTTP + WebSocket), worker (arq queue + reminder cron), or all (both in one container).
set -e
api() { exec python -m uvicorn kruggar.main:create_app --factory --host 0.0.0.0 --port "${PORT:-8000}" --proxy-headers --forwarded-allow-ips='*'; }
worker() { exec python -m arq kruggar.worker.WorkerSettings; }
case "${KRUGGAR_ROLE:-api}" in
  api) api ;;
  worker) worker ;;
  all)
    # If the worker dies, take the container down (PID 1 is the API) so the platform restarts it.
    ( python -m arq kruggar.worker.WorkerSettings; echo "worker exited; stopping" >&2; kill 1 ) &
    api ;;
  *) echo "unknown KRUGGAR_ROLE=$KRUGGAR_ROLE" >&2; exit 64 ;;
esac
