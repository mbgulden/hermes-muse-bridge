#!/usr/bin/env bash
# muse-task-dispatch-lock.sh — atomic per-task dispatch guard for muse-direct
# kanban tasks. Incident Dec 12, 2026: t_d860b485 executed twice concurrently
# because overlapping hermes-inbox-watch workers each saw the same brief with
# no .done marker yet (.done is written only at the end) and each spawned an
# executor. mkdir is atomic: exactly one dispatcher wins.
#
# Usage:
#   muse-task-dispatch-lock.sh acquire <task_id>   # before spawning/working
#   muse-task-dispatch-lock.sh release <task_id>   # after writing .done
#   muse-task-dispatch-lock.sh status  <task_id>
#
# Exit codes (acquire): 0 acquired · 3 already dispatched (skip this task) ·
# 4 already done (skip) · 2 usage error.
# A lock older than STALE_S (default 7200 = the 2h executor cap) is broken
# and re-acquired, so a crashed dispatcher cannot wedge a task forever.
# WORK_DIR overridable via MUSE_TASK_WORK_DIR (self-test).
set -u

WORK_DIR="${MUSE_TASK_WORK_DIR:-$HOME/workspace/inbox/work}"
STALE_S="${MUSE_TASK_LOCK_STALE_S:-7200}"

cmd="${1:-}"
tid="${2:-}"
if [ -z "$cmd" ] || [ -z "$tid" ]; then
  echo "usage: $0 acquire|release|status <task_id>" >&2
  exit 2
fi
case "$tid" in
  *[!A-Za-z0-9_-]*)
    echo "refusing unsafe task id: $tid" >&2
    exit 2
    ;;
esac

lock="$WORK_DIR/.dispatch-$tid.lock"

done_exists() {
  [ -f "$WORK_DIR/muse-task-$tid.done" ] || \
  [ -f "$WORK_DIR/muse-task-$tid.md.done" ] || \
  [ -f "$WORK_DIR/jimmy-task-$tid.done" ] || \
  [ -f "$WORK_DIR/jimmy-task-$tid.md.done" ]
}

case "$cmd" in
  acquire)
    if done_exists; then
      echo "already-done $tid"
      exit 4
    fi
    mkdir -p "$WORK_DIR"
    if mkdir "$lock" 2>/dev/null; then
      printf 'pid=%s acquired=%s\n' "$$" "$(date -u +%FT%TZ)" > "$lock/owner"
      echo "acquired $tid"
      exit 0
    fi
    # Lock held. Break it only if stale (dispatcher presumed dead).
    now=$(date +%s)
    mtime=$(stat -c %Y "$lock" 2>/dev/null || echo "$now")
    age=$((now - mtime))
    if [ "$age" -ge "$STALE_S" ]; then
      rm -rf "$lock"
      if mkdir "$lock" 2>/dev/null; then
        printf 'pid=%s acquired=%s stale-broken age=%ss\n' "$$" "$(date -u +%FT%TZ)" "$age" > "$lock/owner"
        echo "acquired $tid (stale lock broken, age ${age}s)"
        exit 0
      fi
    fi
    echo "already-dispatched $tid (lock age ${age}s)"
    exit 3
    ;;
  release)
    rm -rf "$lock"
    echo "released $tid"
    exit 0
    ;;
  status)
    if done_exists; then
      echo "done $tid"
    elif [ -d "$lock" ]; then
      echo "dispatched $tid $(cat "$lock/owner" 2>/dev/null)"
    else
      echo "free $tid"
    fi
    exit 0
    ;;
  *)
    echo "usage: $0 acquire|release|status <task_id>" >&2
    exit 2
    ;;
esac
