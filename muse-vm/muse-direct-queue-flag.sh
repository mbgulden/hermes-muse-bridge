#!/usr/bin/env bash
# muse-direct-queue-flag.sh — called by muse-direct-queue.service when
# muse-direct-queue.path fires (the queue file changed on disk). Writes the
# muse-lane-needed flag that wakes the hermes-inbox-trigger hook for one
# event-triggered lane pass (lane-pass-procedure.md).
#
# SELF-WAKE SUPPRESSION: the lane pass itself writes
# the queue file (its run-log entry, via queue-write.sh `log`), which would
# otherwise re-trigger this unit and wake an endless chain of empty passes
# once the ready queue drains. queue-write.sh touches
# ~/.flags/.muse-lane-last-write on every `log` write; if the queue file's
# mtime is within 120s of that marker, the change was the pass's own exhaust
# and this script exits without flagging. Real inputs — `entry` appends (new
# queue items) and direct hand-edits — never touch the marker, so they wake.
# The 5s sleep lets queue-write.sh's marker touch land before we compare.
set -euo pipefail

FLAGS_DIR="$HOME/workspace/.flags"
FLAG="$FLAGS_DIR/muse-lane-needed"
PROC="${LANE_PASS_PROCEDURE:-$HOME/workspace/procedures/lane-pass-procedure.md}"
LOCK="$FLAGS_DIR/.muse-direct-queue.lock"
MARKER="$FLAGS_DIR/.muse-lane-last-write"
QUEUE="${MUSE_DIRECT_QUEUE_FILE:-$HOME/workspace/procedures/muse-direct-queue.md}"

mkdir -p "$FLAGS_DIR"
sleep 5

if [ -f "$MARKER" ] && [ -f "$QUEUE" ]; then
  qm=$(stat -c %Y "$QUEUE"); mm=$(stat -c %Y "$MARKER")
  d=$(( qm > mm ? qm - mm : mm - qm ))
  if [ "$d" -le 120 ]; then echo "muse-direct-queue-flag: own-write (queue/marker $d s apart), suppressing"; exit 0; fi
fi

mtime() { stat -c %Y "$1" 2>/dev/null || echo "?"; }

exec 9>"$LOCK"
flock -x 9
TS="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
LINE="queue changed $TS mtime=$(mtime "$QUEUE")"
if [ -f "$FLAG" ]; then
  printf '%s\n' "$LINE" >> "$FLAG"
  # Lane C bounded rotation: keep header + newest 100 trigger lines
  if [ "$(wc -l < "$FLAG")" -gt 103 ]; then
    { head -3 "$FLAG"; tail -100 "$FLAG"; } > "$FLAG.trim" && mv "$FLAG.trim" "$FLAG"
  fi
else
  {
    printf 'MUSE-LANE-NEEDED\n'
    printf 'The muse-direct queue file changed on disk. Run ONE event-triggered muse-lane-driver pass following %s exactly, then delete this file (or rewrite it listing the next batch if workable muse tasks remain in ready).\n\n' "$PROC"
    printf '%s\n' "$LINE"
  } > "$FLAG.tmp"
  mv "$FLAG.tmp" "$FLAG"
fi
