#!/bin/bash
# route-incident.sh — route one incident filing to the muse lane as a kanban task.
#
# Gap fix 1 (t_d1bd48c3): the muse-inbox watcher used to decline every
# request of type `incident` with "Unknown request type". This helper is the
# routing path: one kanban task per unique incident, repeats update it.
#
# Usage: route-incident.sh <request-file> <source> <request-id>
#   <request-file>  local path to the incident filing (frontmatter or plain md)
#   <source>        filing source, e.g. box-canary, watchdog-external
#   <request-id>    filing id, e.g. box-canary-incident-20261129220701
# Prints the routed task id on stdout. Exit 0 on success, 1 on failure.
#
# Dedupe: idempotency key = incident-<source>-<category>, where <category>
# is the normalized failure signature (first body line, volatile parts
# stripped: "backup stale: last success 2h ago" and "backup stale: no
# last-success marker" both collapse to "backup stale"). The kanban create
# returns the existing task for a repeat key instead of a duplicate; this
# helper then posts a repeat comment on that task (the update).
#
# Env override (tests): ROUTE_CREATE_CMD — command invoked as
#   $ROUTE_CREATE_CMD <body-file> <title> <assignee> <priority> <idem-key>
# and expected to print the create --json output. Default:
#   ~/workspace/bin/create-kanban-task.sh
set -uo pipefail

REQ_FILE="${1:-}"; SOURCE="${2:-}"; REQ_ID="${3:-}"
[ -n "$REQ_FILE" ] && [ -f "$REQ_FILE" ] || { echo "route-incident: request file missing: $REQ_FILE" >&2; exit 1; }
[ -n "$SOURCE" ] || { echo "route-incident: source missing" >&2; exit 1; }
[ -n "$REQ_ID" ] || { echo "route-incident: request id missing" >&2; exit 1; }

CREATE_CMD="${ROUTE_CREATE_CMD:-$HOME/workspace/bin/create-kanban-task.sh}"
LOG() { echo "[$(date -u +%FT%TZ)] route-incident: $*" >> "${ROUTE_LOG:-$HOME/workspace/inbox/watch.log}"; }

# --- extract body: after the second --- when frontmatter exists, else whole file
BODY_TEXT=$(python3 - "$REQ_FILE" <<'PYEOF'
import sys
txt = open(sys.argv[1]).read()
if txt.startswith("---"):
    parts = txt.split("---", 2)
    body = parts[2] if len(parts) > 2 else ""
else:
    body = txt
print(body)
PYEOF
)

# --- signature: first non-empty body line; endpoints: "- name:" bullets
SIG_LINE=$(printf '%s' "$BODY_TEXT" | grep -m1 -v '^[[:space:]]*$' | sed 's/^[[:space:]]*//' || true)
ENDPOINTS=$(printf '%s' "$BODY_TEXT" | grep -o -E '^- [a-z0-9-]+:' | sed 's/^- //; s/:$//' | paste -sd, - || true)

CATEGORY=""
if [ -n "$ENDPOINTS" ]; then
  CATEGORY="$ENDPOINTS"
elif printf '%s' "$SIG_LINE" | grep -qi 'canary failure:'; then
  CATEGORY=$(printf '%s' "$SIG_LINE" | sed -E 's/.*[Ff]ailure:[[:space:]]*//; s/:.*//; s/^[[:space:]]*//; s/[[:space:]]*$//' | tr '[:upper:]' '[:lower:]')
else
  CATEGORY=$(printf '%s' "$SIG_LINE" | cut -c1-60 | tr '[:upper:]' '[:lower:]' | sed 's/[^a-z0-9][^a-z0-9]*/-/g; s/^-//; s/-$//')
fi
[ -n "$CATEGORY" ] || CATEGORY="unknown"

SRC_NORM=$(printf '%s' "$SOURCE" | tr '[:upper:]' '[:lower:]' | sed 's/[^a-z0-9][^a-z0-9]*/-/g; s/^-//; s/-$//')
CAT_NORM=$(printf '%s' "$CATEGORY" | tr '[:upper:]' '[:lower:]' | sed 's/[^a-z0-9][^a-z0-9]*/-/g; s/^-//; s/-$//')
IDEM="incident-${SRC_NORM}-${CAT_NORM}"
TITLE="incident: ${SOURCE} ${CATEGORY}"

FILED_AT=$(grep -m1 '^created:' "$REQ_FILE" 2>/dev/null | sed 's/created:[[:space:]]*//' || true)
[ -n "$FILED_AT" ] || FILED_AT="(no created: line; file mtime $(stat -c %y "$REQ_FILE" 2>/dev/null || echo unknown))"

# --- build task body (kanban-tasks skill shape: objective, work, verifier, boundaries)
BODY_FILE=$(mktemp /tmp/route-incident-body.XXXXXX)
{
  echo "Title: $TITLE"
  echo ""
  echo "Objective: incident filed by $SOURCE ($REQ_ID, $FILED_AT) — $SIG_LINE. Diagnose the underlying failure, fix it or route it to the owner, and verify the check goes green."
  echo ""
  echo "Evidence (from the filing):"
  echo ""
  echo '```'
  printf '%s\n' "$BODY_TEXT" | head -40
  echo '```'
  echo ""
  echo "Work:"
  echo "1. Read the filing above and reproduce the failing check first-hand (do not trust the filed text alone)."
  echo "2. Diagnose the underlying cause; fix it if it is lane-workable, otherwise name the owner and the exact handoff."
  echo "3. Verify the check that filed this incident goes green after the fix (run it, do not assert it)."
  echo "4. If this task was routed in error (transient flap, already fixed), say so with the live evidence and close it — do not leave it open."
  echo ""
  echo "Boundaries: this task owns the incident, not the world around it — no scope creep into adjacent systems. Repeats of this incident update THIS task (a comment per repeat filing); never spawn a duplicate task for the same source + signature."
  echo ""
  echo "Verifier: the failing check named above passes on a live run, and the repeat-dedupe holds (a second filing with the same source + signature returns this task id, no duplicate)."
  echo ""
  echo "Routed by the muse-inbox watcher (gap fix 1, t_d1bd48c3). Dedupe key: $IDEM. First filing: $REQ_ID."
} > "$BODY_FILE"

# --- create (idempotent) or return the existing task
CREATE_OUT=$("$CREATE_CMD" "$BODY_FILE" "$TITLE" muse 8 "$IDEM" 2>&1) || {
  echo "route-incident: create failed for $IDEM" >&2
  printf '%s\n' "$CREATE_OUT" | tail -5 >&2
  rm -f "$BODY_FILE"
  exit 1
}
rm -f "$BODY_FILE"

TASK_ID=$(printf '%s' "$CREATE_OUT" | python3 -c "
import json, sys
out = sys.stdin.read()
i = out.find('{')
print(json.loads(out[i:]).get('id', '') if i >= 0 else '')
" 2>/dev/null || true)
CREATED_AT=$(printf '%s' "$CREATE_OUT" | python3 -c "
import json, sys
out = sys.stdin.read()
i = out.find('{')
print(json.loads(out[i:]).get('created_at', '') if i >= 0 else '')
" 2>/dev/null || true)
[ -n "$TASK_ID" ] || { echo "route-incident: no task id in create output for $IDEM" >&2; exit 1; }

# --- repeat? created_at older than 120s means the key already existed:
#     post the repeat as a comment (the update). A fresh task needs none.
NOW=$(date +%s)
if [ -n "$CREATED_AT" ] && [ "$CREATED_AT" -lt $((NOW - 120)) ] 2>/dev/null; then
  "${BRIDGE_SSH_CMD:-$HOME/workspace/bin/mwh-safe.sh}" "HERMES_HOME=/home/ubuntu/.hermes hermes kanban comment $TASK_ID --max-len 6000 'Repeat filing $REQ_ID at $FILED_AT: $SIG_LINE (routed by watcher; dedupe key $IDEM — no duplicate task created.)'" 2>/dev/null | grep -v "Warning:" || true
  LOG "repeat $REQ_ID -> existing $TASK_ID (key $IDEM)"
else
  LOG "routed $REQ_ID -> $TASK_ID (key $IDEM)"
fi

echo "$TASK_ID"
exit 0
