#!/usr/bin/env bash
# verify-rollout-reconcile-path.sh — .path-triggered rollout reconcile
# (Phase 3). Fires when manifest.tsv or REGISTRY.md changes.
#
# DIRECT-RUN (not flag+wake): reconcile.py is a pure reporter (exit 0 always;
# overwrites the dated reconcile-<date>.md idempotently) and no flag consumer
# exists for this job — inventing one (new flag + hook mapping + pass
# procedure) is a second build. The daily cron remains the reporter: it
# acts on flags and tells the operator. This unit's value is a fresh reconcile
# report the same day a manifest/registry change lands.
# Debounce 5 min + flock serialize; exit 0 when debounced/locked.
set -u

FLAGS="$HOME/workspace/.flags"
LOCK="$FLAGS/.verify-rollout-reconcile.lock"
LAST="$FLAGS/.verify-rollout-reconcile.last"
RECONCILE="${VERIFY_ROLLOUT_RECONCILE:-$HOME/workspace/verify-rollout/reconcile.py}"
LOG="${VERIFY_ROLLOUT_LOG:-$HOME/workspace/verify-rollout/reconcile-path.log}"
mkdir -p "$FLAGS" "$(dirname "$LOG")"

exec 9>"$LOCK"
if ! flock -n 9; then echo "verify-rollout-reconcile-path: lock held, skipping"; exit 0; fi

NOW=$(date +%s)
if [ -f "$LAST" ]; then
  L=$(stat -c %Y "$LAST" 2>/dev/null || echo 0)
  if [ $((NOW - L)) -lt 300 ]; then echo "verify-rollout-reconcile-path: debounced ($((NOW - L))s)"; exit 0; fi
fi

touch "$LAST"
if [ ! -f "$RECONCILE" ]; then echo "verify-rollout-reconcile-path: $RECONCILE absent, skipping"; exit 0; fi
{
  echo "=== $(date -u +%FT%TZ) reconcile.py (path-triggered) ==="
  python3 "$RECONCILE" 2>&1
  echo "--- rc=$? ---"
} >> "$LOG" 2>&1
exit 0
