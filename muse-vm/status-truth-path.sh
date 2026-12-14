#!/usr/bin/env bash
# status-truth-path.sh — debounced, locked runner for the status generator.
# Fired by status-truth.path (inotify: kanban-push receipts, MEMORY.md,
# knowledge threads, reviewer-direct queue). Board events arrive
# constantly; coalesce 55s so regeneration runs at most ~1/min. The
# generator is idempotent, so our own doc writes re-firing the path unit
# end in one no-op run. Generator path: STATUS_TRUTH_PY (default
# ~/workspace/bin/status-truth.py); absent generator = clean skip.
set -u
export TZ="${TZ:-UTC}"
GEN="${STATUS_TRUTH_PY:-$HOME/workspace/bin/status-truth.py}"
if [ ! -f "$GEN" ]; then echo "status-truth-path: $GEN absent, skipping"; exit 0; fi
exec 9>"$HOME/workspace/.status-truth.lock"
flock -n 9 || exit 0
sleep 55
python3 "$GEN"
