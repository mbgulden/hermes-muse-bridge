#!/usr/bin/env bash
# okf-sync-path.sh — .path-triggered knowledge sync (Phase 3).
# Fires when a watched sync input changes. Debounce + lock live HERE:
# sync-threads has no locking of its own (verified Dec 7 — no flock, lockfile,
# pidfile; state file read/written unguarded).
# - flock (non-blocking) on a shared lockfile serializes path-triggered runs.
# - 5-min debounce: skip if a run finished <5 min ago.
# - pgrep guard: skip if a sync-threads is already running (e.g. the hourly cron).
# - TimeoutStartSec=3600 in the unit: the retired timer's 900s kill orphaned
#   children mid-push (Dec 7); the path run gets the cron's 1h budget.
# Runs the same two steps as the hourly cron via the existing
# okf-sync-timer.sh (same log the sync timer log, same
# okf-sync-warning flag on WARNING / non-zero exit).
#
# LIMIT (recorded in the Phase 3 report): the lock is ONE-SIDED — the hourly
# cron body does not take it (a lane pass cannot cron.update another
# schedule). Residual race (cron starting mid-path-run) is narrowed by the
# pgrep guard; sync-threads PUTs are idempotent by blob SHA and its state
# file self-heals (a stale last-writer state just re-syncs next run).
# Two-sided lock is deferred to an authorized run.
set -u

FLAGS="$HOME/workspace/.flags"
LOCK="$FLAGS/.okf-sync.lock"
LAST="$FLAGS/.okf-sync-path.last"
mkdir -p "$FLAGS"

exec 9>"$LOCK"
if ! flock -n 9; then echo "okf-sync-path: lock held, skipping"; exit 0; fi

NOW=$(date +%s)
if [ -f "$LAST" ]; then
  L=$(stat -c %Y "$LAST" 2>/dev/null || echo 0)
  if [ $((NOW - L)) -lt 300 ]; then echo "okf-sync-path: debounced ($((NOW - L))s since last run)"; exit 0; fi
fi

if pgrep -f "okf/bin/sync-threads" >/dev/null; then echo "okf-sync-path: sync already running, skipping"; exit 0; fi

touch "$LAST"
exec ~/workspace/bin/okf-sync-timer.sh
