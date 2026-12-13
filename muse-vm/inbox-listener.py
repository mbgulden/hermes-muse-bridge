#!/usr/bin/env python3
"""muse-inbox-listener.py — Self-healing HTTP listener on the Muse VM.

Receives PUSHED kanban events and inbox messages from your Hermes box
over Tailscale (this VM's tailnet IP: <your-vm-tailnet-ip>).

Endpoints:
  POST /kanban-event  — JSON body with required fields (id, task_id, kind);
                        writes ~/workspace/inbox/kanban-push/<event_id>.json, 200 {"ok": true}
  POST /inbox          — JSON body with fields (id, body);
                        writes ~/workspace/inbox/from-hermes/<id>.md, 200 {"ok": true}
  POST /kanban-db-corrupt — JSON body with optional fields (file, detected_at);
                        writes ~/workspace/.flags/kanban-db-corrupt, 200 {"ok": true}
                        (event leg, t_db229257, Dec 3, 2026: the box-side .path
                        unit posts here the moment the hermes CLI guard mints
                        a kanban.db.corrupt.*.bak file)
  POST /github-webhook — GitHub webhook receiver (event conversion Phase 1,
                        t_670d8dbc, Dec 3, 2026): verifies X-Hub-Signature-256
                        HMAC-SHA256 against GITHUB_WEBHOOK_SECRET from the
                        process environment (fail-closed 401 when unset),
                        dedupes by X-GitHub-Delivery, writes
                        ~/workspace/.flags/kanban-okf-hub-gate-needed (push to
                        <owner>/<hub-repo> main) or
                        kanban-pr-merge-needed (pull_request / completed
                        check_run on <owner> repos). Public route: box
                        Tailscale Funnel :8443 /github-webhook path → forwarder
                        → reverse-SSH tunnel → this listener.
  GET  /health         — 200 {"status": "ok"}

Stdlib only. Logs to ~/workspace/inbox/listener.log.
Robust: every request is wrapped in exception handling; a bad request
never kills the server.
"""
import hashlib
import hmac
import json
import os
import re
import subprocess
import threading
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer

HOST = "0.0.0.0"  # All interfaces — reachable via Tailscale (<your-vm-tailnet-ip>), not publicly exposed
PORT = 8899
VERSION = "1.9.0"

# For /health/detailed — track server start and last event
START_TIME = time.time()
LAST_EVENT_AT = {"ts": 0}
LAST_EVENT_LOCK = threading.Lock()

HOME = os.path.expanduser("~")
WORKSPACE = os.path.join(HOME, "workspace")
INBOX = os.path.join(WORKSPACE, "inbox")
KANBAN_PUSH_DIR = os.path.join(INBOX, "kanban-push")
FROM_HERMES_DIR = os.path.join(INBOX, "from-hermes")
LOG_FILE = os.path.join(INBOX, "listener.log")

# Heartbeat for ~/workspace/bin/work-guard.sh — keeps the failsafe from
# logging a bogus RESTART every 15 minutes. Guard only checks mtime.
HEARTBEAT_FILE = os.path.join(WORKSPACE, ".work-heartbeat-muse-inbox-listener")
HEARTBEAT_INTERVAL_S = 300

# Event IDs are used as filenames — reject anything that could escape the dir.
SAFE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")

# --- Option A completion verification (event-driven, Nov 15, 2026) ---------
# On a kanban "completed" event, run the Prismatic kanban adapter via
# kanban-verify.sh in a daemon thread (never blocks the HTTP response).
# Success = exit 0 and the last stdout line carries VERDICT. Three attempts,
# 20s apart; final failure writes an incident file into FROM_HERMES_DIR,
# which the inbox trigger surfaces in the main chat (fail-loud). Plan:
# the Option A completion-verification hook plan (Nov 15, 2026)
VERIFY_SCRIPT = os.path.join(WORKSPACE, "bin", "kanban-verify.sh")
VERIFY_ATTEMPTS = 3
VERIFY_RETRY_DELAY_S = 20
VERIFY_TIMEOUT_S = 150
_VERIFY_INFLIGHT = set()
_VERIFY_LOCK = threading.Lock()


def _event_log(msg):
    ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        with open(LOG_FILE, "a") as f:
            f.write("[%s] VERIFY %s\n" % (ts, msg))
    except Exception:
        pass


def _verify_completion(task_id, event_id):
    """Run the kanban adapter for one completed task, with retries.

    Advisory only: the adapter posts its own verdict comment. Any failure of
    the checker itself ends in an incident file, never in silence.
    """
    try:
        last_out = ""
        for attempt in range(1, VERIFY_ATTEMPTS + 1):
            try:
                r = subprocess.run(
                    [VERIFY_SCRIPT, task_id],
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    text=True,
                    timeout=VERIFY_TIMEOUT_S,
                )
                lines = (r.stdout or "").strip().splitlines()
                last_out = ((r.stdout or "") + (r.stderr or "")).strip()
                if r.returncode == 0 and lines and "VERDICT" in lines[-1]:
                    _event_log(
                        "ok task=%s event=%s attempt=%d verdict=%s"
                        % (task_id, event_id, attempt, lines[-1][:120])
                    )
                    return
            except Exception as exc:
                last_out = "verify run error: %s" % exc
            _event_log(
                "fail task=%s event=%s attempt=%d" % (task_id, event_id, attempt)
            )
            if attempt < VERIFY_ATTEMPTS:
                time.sleep(VERIFY_RETRY_DELAY_S)
        incident = os.path.join(
            FROM_HERMES_DIR, "kanban-verify-failure-%s.md" % event_id
        )
        body = (
            "# Kanban verify: adapter failure\n\n"
            "The Option A completion check ran the kanban adapter %d times on a\n"
            "completed task and it failed every time. The verdict for this\n"
            "completion was NOT posted automatically. The 30-minute review\n"
            "sweep remains the backstop and runs the same check in review.\n\n"
            "- task_id: %s\n- event_id: %s\n- attempts: %d\n"
            "- last adapter output (tail):\n\n%s\n"
            % (
                VERIFY_ATTEMPTS,
                task_id,
                event_id,
                VERIFY_ATTEMPTS,
                "\n".join(last_out.splitlines()[-5:]),
            )
        )
        try:
            os.makedirs(FROM_HERMES_DIR, exist_ok=True)
            with open(incident, "w") as f:
                f.write(body)
            _event_log("incident filed task=%s event=%s" % (task_id, event_id))
        except Exception as exc:
            _event_log(
                "incident write FAILED task=%s event=%s err=%s"
                % (task_id, event_id, exc)
            )
    finally:
        with _VERIFY_LOCK:
            _VERIFY_INFLIGHT.discard(task_id)


def _spawn_verify(task_id, event_id):
    """Start a verify thread for a task unless one is already in flight."""
    with _VERIFY_LOCK:
        if task_id in _VERIFY_INFLIGHT:
            _event_log(
                "skip duplicate in-flight task=%s event=%s" % (task_id, event_id)
            )
            return
        _VERIFY_INFLIGHT.add(task_id)
    t = threading.Thread(
        target=_verify_completion,
        args=(task_id, event_id),
        name="verify-%s" % task_id,
        daemon=True,
    )
    t.start()


# --- Event-driven review trigger (Nov 15, 2026) -----------------------------
# Significant kanban events (the retired fleet-review-trigger hook's exact
# set) are captured at POST time into a durable pending list. A flusher
# thread writes ~/workspace/.flags/kanban-review-needed after a 45s quiet
# window; the hermes-inbox-trigger wakes an agent on the flag, and the
# agent runs one review pass per procedures/review-pass-procedure.md,
# then deletes the flag. No polling anywhere in this path.
FLAGS_DIR = os.path.join(WORKSPACE, ".flags")
FLAG_MAX_LINES = 200  # Lane C Dec 12 2026: bounded rotation, keep newest


def _bound_flag_lines(lines):
    """Cap merged flag event lines; note how many oldest were rotated out."""
    if len(lines) <= FLAG_MAX_LINES:
        return lines
    dropped = len(lines) - FLAG_MAX_LINES
    return ["rotated-out %d oldest event lines (bounded flag, cap %d)" % (dropped, FLAG_MAX_LINES)] + lines[-FLAG_MAX_LINES:]

REVIEW_PENDING_FILE = os.path.join(INBOX, ".review-pending.json")
REVIEW_FLAG_FILE = os.path.join(FLAGS_DIR, "kanban-review-needed")
REVIEW_QUIET_S = 45
REVIEW_FLUSH_TICK_S = 5
SIGNIFICANT_KINDS = {
    "completed",
    "blocked",
    "crashed",
    "failed",
    "gave_up",
    "gave-up",
    "timed_out",
    "verification_failed",  # Hermes 1.0 terminal verdict kind (Dec 12 P5)
}
_PENDING_LOCK = threading.Lock()
_EVENT_LINE = re.compile(r"^event (\S+) task (\S+) kind (\S+) status (\S+)")
_PROCEDURE_PATH = (
    "~/workspace/procedures/review-pass-procedure.md"
)


def _pending_load():
    try:
        with open(REVIEW_PENDING_FILE) as f:
            d = json.load(f)
        if isinstance(d, dict) and isinstance(d.get("events"), list):
            return d
    except Exception:
        pass
    return {"events": [], "updated_at": 0}


def _pending_save(d):
    tmp = REVIEW_PENDING_FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(d, f)
    os.replace(tmp, REVIEW_PENDING_FILE)


def _review_capture(data, event_id):
    """Record a significant event for the next review-flag flush."""
    kind = str(data.get("kind", ""))
    status = str(data.get("status", ""))
    if kind not in SIGNIFICANT_KINDS and status != "review":
        # Unknown kinds (1.0 additions) pass through: logged, never wake,
        # never error (kanban_compat shim, plan §7).
        if kind and kind not in (
            "created", "claimed", "promoted", "reclaimed", "assigned",
            "commented", "edited", "unblocked", "block_loop_detected",
            "heartbeat", "checkpoint",
            # Hermes 1.0 kinds observed live Dec 12, 2026 (P5 census)
            "spawned", "owner_admitted", "worker_bound", "worker_lost",
            "worker_result", "worker_registered", "protocol_violation",
            "claim_extended", "reaper_reclaimed", "reclaim_deferred",
            "respawn_guarded", "terminal_worker_reaped", "archived",
            "model_override_set", "specified", "skipped_nonspawnable",
            "attached",
        ):
            _event_log("REVIEW unknown-kind %s task=%s" % (kind, data.get("task_id", "")))
        return
    title = str(data.get("title", "")).replace("\n", " ")[:120]
    ev = {
        "id": event_id,
        "task_id": str(data.get("task_id", "")),
        "kind": kind,
        "status": status,
        "title": title,
        # Board slug passthrough; old payloads default (plan §8).
        "board": str(data.get("board") or "default"),
    }
    with _PENDING_LOCK:
        d = _pending_load()
        if any(e.get("id") == event_id for e in d["events"]):
            return
        d["events"].append(ev)
        d["updated_at"] = int(time.time())
        _pending_save(d)
    _event_log(
        "REVIEW captured event=%s task=%s kind=%s" % (event_id, ev["task_id"], kind)
    )


def _flag_event_lines(events):
    return [
        "event %s task %s kind %s status %s - %s"
        % (e["id"], e["task_id"], e["kind"], e["status"], e["title"])
        for e in events
    ]


def _review_flush_once():
    """Write the review flag if the pending list has gone quiet."""
    with _PENDING_LOCK:
        d = _pending_load()
        if not d["events"]:
            return
        if int(time.time()) - int(d.get("updated_at", 0)) < REVIEW_QUIET_S:
            return
        events = d["events"]
        # Merge with an unconsumed flag: keep its events, append new ones.
        merged = []
        seen = set()
        try:
            with open(REVIEW_FLAG_FILE) as f:
                for line in f:
                    m = _EVENT_LINE.match(line.strip())
                    if m and m.group(1) not in seen:
                        seen.add(m.group(1))
                        merged.append(line.strip())
        except OSError:
            pass
        for line in _flag_event_lines(events):
            eid = line.split(" ")[1]
            if eid not in seen:
                seen.add(eid)
                merged.append(line)
        try:
            os.makedirs(FLAGS_DIR, exist_ok=True)
            body = (
                "KANBAN-REVIEW-NEEDED\n"
                "Run ONE event-triggered review pass for the tasks below, "
                "following %s exactly, then delete this file.\n\n%s\n"
                % (_PROCEDURE_PATH, "\n".join(_bound_flag_lines(merged)))
            )
            tmp = REVIEW_FLAG_FILE + ".tmp"
            with open(tmp, "w") as f:
                f.write(body)
            os.replace(tmp, REVIEW_FLAG_FILE)
        except Exception as exc:
            _event_log("REVIEW flag write FAILED err=%s" % exc)
            return
        _pending_save({"events": [], "updated_at": 0})
        _event_log("REVIEW flag written events=%d" % len(events))


def _review_flusher():
    while True:
        try:
            _review_flush_once()
        except Exception as exc:
            _event_log("REVIEW flusher error err=%s" % exc)
        time.sleep(REVIEW_FLUSH_TICK_S)


# --- Event-driven verify trigger (Nov 21, 2026, t_ce15fc6a) ---------------
# Same fabric as the review flag (v1.2.0): completed events are captured at
# POST time into a durable pending list. A flusher thread writes
# ~/workspace/.flags/kanban-verify-needed after a 45s quiet window; the
# hermes-inbox-trigger wakes an agent on the flag, and the agent runs one
# verify pass per procedures/verify-pass-procedure.md, then deletes the
# flag. No polling anywhere in this path. The kanban-verify-driver cron
# (4h) is the backstop only. The in-process Option A adapter verify above
# is untouched — the adapter verdict and the driver's VERIFIED stamp are
# different checks on the same completion.
VERIFY_PENDING_FILE = os.path.join(INBOX, ".verify-pending.json")
VERIFY_FLAG_FILE = os.path.join(FLAGS_DIR, "kanban-verify-needed")
VERIFY_QUIET_S = 45
VERIFY_FLUSH_TICK_S = 5
_VERIFY_PENDING_LOCK = threading.Lock()
_VERIFY_EVENT_LINE = re.compile(r"^event (\S+) task (\S+) kind (\S+) status (\S+)")
_VERIFY_PROCEDURE_PATH = (
    "~/workspace/procedures/verify-pass-procedure.md"
)


def _verify_pending_load():
    try:
        with open(VERIFY_PENDING_FILE) as f:
            d = json.load(f)
        if isinstance(d, dict) and isinstance(d.get("events"), list):
            return d
    except Exception:
        pass
    return {"events": [], "updated_at": 0}


def _verify_pending_save(d):
    tmp = VERIFY_PENDING_FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(d, f)
    os.replace(tmp, VERIFY_PENDING_FILE)


def _verify_capture(data, event_id):
    """Record a completed event for the next verify-flag flush."""
    kind = str(data.get("kind", ""))
    if kind != "completed":
        return
    title = str(data.get("title", "")).replace("\n", " ")[:120]
    ev = {
        "id": event_id,
        "task_id": str(data.get("task_id", "")),
        "kind": kind,
        "status": str(data.get("status", "")),
        "title": title,
    }
    with _VERIFY_PENDING_LOCK:
        d = _verify_pending_load()
        if any(e.get("id") == event_id for e in d["events"]):
            return
        d["events"].append(ev)
        d["updated_at"] = int(time.time())
        _verify_pending_save(d)
    _event_log(
        "VERIFYFLAG captured event=%s task=%s kind=%s" % (event_id, ev["task_id"], kind)
    )


def _verify_flag_event_lines(events):
    return [
        "event %s task %s kind %s status %s - %s"
        % (e["id"], e["task_id"], e["kind"], e["status"], e["title"])
        for e in events
    ]


def _verify_flush_once():
    """Write the verify flag if the pending list has gone quiet."""
    with _VERIFY_PENDING_LOCK:
        d = _verify_pending_load()
        if not d["events"]:
            return
        if int(time.time()) - int(d.get("updated_at", 0)) < VERIFY_QUIET_S:
            return
        events = d["events"]
        # Merge with an unconsumed flag: keep its events, append new ones.
        merged = []
        seen = set()
        try:
            with open(VERIFY_FLAG_FILE) as f:
                for line in f:
                    m = _VERIFY_EVENT_LINE.match(line.strip())
                    if m and m.group(1) not in seen:
                        seen.add(m.group(1))
                        merged.append(line.strip())
        except OSError:
            pass
        for line in _verify_flag_event_lines(events):
            eid = line.split(" ")[1]
            if eid not in seen:
                seen.add(eid)
                merged.append(line)
        try:
            os.makedirs(FLAGS_DIR, exist_ok=True)
            body = (
                "KANBAN-VERIFY-NEEDED\n"
                "Run ONE event-triggered verify-driver pass for the task(s) below, "
                "following %s exactly, then delete this file.\n\n%s\n"
                % (_VERIFY_PROCEDURE_PATH, "\n".join(_bound_flag_lines(merged)))
            )
            tmp = VERIFY_FLAG_FILE + ".tmp"
            with open(tmp, "w") as f:
                f.write(body)
            os.replace(tmp, VERIFY_FLAG_FILE)
        except Exception as exc:
            _event_log("VERIFYFLAG flag write FAILED err=%s" % exc)
            return
        _verify_pending_save({"events": [], "updated_at": 0})
        _event_log("VERIFYFLAG flag written events=%d" % len(events))


def _verify_flusher():
    while True:
        try:
            _verify_flush_once()
        except Exception as exc:
            _event_log("VERIFYFLAG flusher error err=%s" % exc)
        time.sleep(VERIFY_FLUSH_TICK_S)


# --- Event-driven lane trigger (Nov 21, 2026, t_7c59d33c) ------------------
# Same fabric as the review/verify flags (v1.2.0/v1.3.0): queue events that
# make work available to the muse lane are captured at POST time into a
# durable pending list. A flusher thread writes
# ~/workspace/.flags/muse-lane-needed after a 45s quiet window; the
# hermes-inbox-trigger wakes an agent on the flag, and the agent runs one
# lane pass per procedures/lane-pass-procedure.md, then deletes the
# flag. No polling anywhere in this path. The muse-lane-driver cron (30m)
# is the backstop only (checkpoint continuations + decision-blocked
# retries). Capture rule: the task is ready for the muse lane right now —
# kind in {created, promoted, reclaimed, assigned} AND payload status ==
# "ready" AND payload assignee == "muse". The daemon POSTs the task's
# CURRENT status/assignee, so a create-then-promote inside the 2s poll
# window still arrives as ready+muse. `assigned` has fired 0x in the last
# 7d (kind exists historically); it is included so a reassignment to muse
# while already ready is not missed — its live coverage is unconfirmed.
LANE_PENDING_FILE = os.path.join(INBOX, ".lane-pending.json")
LANE_FLAG_FILE = os.path.join(FLAGS_DIR, "muse-lane-needed")
LANE_QUIET_S = 45
LANE_FLUSH_TICK_S = 5
LANE_KINDS = {"created", "promoted", "reclaimed", "assigned"}
_LANE_PENDING_LOCK = threading.Lock()
_LANE_EVENT_LINE = re.compile(r"^event (\S+) task (\S+) kind (\S+) status (\S+)")
_LANE_PROCEDURE_PATH = (
    "~/workspace/procedures/lane-pass-procedure.md"
)


def _lane_pending_load():
    try:
        with open(LANE_PENDING_FILE) as f:
            d = json.load(f)
        if isinstance(d, dict) and isinstance(d.get("events"), list):
            return d
    except Exception:
        pass
    return {"events": [], "updated_at": 0}


def _lane_pending_save(d):
    tmp = LANE_PENDING_FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(d, f)
    os.replace(tmp, LANE_PENDING_FILE)


def _lane_capture(data, event_id):
    """Record a muse-lane queue event for the next lane-flag flush."""
    kind = str(data.get("kind", ""))
    status = str(data.get("status", ""))
    assignee = str(data.get("assignee", ""))
    if kind not in LANE_KINDS or status != "ready" or assignee != "muse":
        return
    title = str(data.get("title", "")).replace("\n", " ")[:120]
    ev = {
        "id": event_id,
        "task_id": str(data.get("task_id", "")),
        "kind": kind,
        "status": status,
        "title": title,
    }
    with _LANE_PENDING_LOCK:
        d = _lane_pending_load()
        if any(e.get("id") == event_id for e in d["events"]):
            return
        d["events"].append(ev)
        d["updated_at"] = int(time.time())
        _lane_pending_save(d)
    _event_log(
        "LANEFLAG captured event=%s task=%s kind=%s" % (event_id, ev["task_id"], kind)
    )


def _lane_flag_event_lines(events):
    return [
        "event %s task %s kind %s status %s - %s"
        % (e["id"], e["task_id"], e["kind"], e["status"], e["title"])
        for e in events
    ]


def _lane_flush_once():
    """Write the lane flag if the pending list has gone quiet."""
    with _LANE_PENDING_LOCK:
        d = _lane_pending_load()
        if not d["events"]:
            return
        if int(time.time()) - int(d.get("updated_at", 0)) < LANE_QUIET_S:
            return
        events = d["events"]
        # Merge with an unconsumed flag: keep its events, append new ones.
        merged = []
        seen = set()
        try:
            with open(LANE_FLAG_FILE) as f:
                for line in f:
                    m = _LANE_EVENT_LINE.match(line.strip())
                    if m and m.group(1) not in seen:
                        seen.add(m.group(1))
                        merged.append(line.strip())
        except OSError:
            pass
        for line in _lane_flag_event_lines(events):
            eid = line.split(" ")[1]
            if eid not in seen:
                seen.add(eid)
                merged.append(line)
        try:
            os.makedirs(FLAGS_DIR, exist_ok=True)
            body = (
                "MUSE-LANE-NEEDED\n"
                "Run ONE event-triggered muse-lane-driver pass for the task(s) below, "
                "following %s exactly, then delete this file.\n\n%s\n"
                % (_LANE_PROCEDURE_PATH, "\n".join(_bound_flag_lines(merged)))
            )
            tmp = LANE_FLAG_FILE + ".tmp"
            with open(tmp, "w") as f:
                f.write(body)
            os.replace(tmp, LANE_FLAG_FILE)
        except Exception as exc:
            _event_log("LANEFLAG flag write FAILED err=%s" % exc)
            return
        _lane_pending_save({"events": [], "updated_at": 0})
        _event_log("LANEFLAG flag written events=%d" % len(events))


def _lane_flusher():
    while True:
        try:
            _lane_flush_once()
        except Exception as exc:
            _event_log("LANEFLAG flusher error err=%s" % exc)
        time.sleep(LANE_FLUSH_TICK_S)


# --- Event-driven triage trigger (Nov 21, 2026, t_ddbdee1a) --------------
# Same fabric as the review/verify/lane flags (v1.2.0/v1.3.0/v1.4.0): task
# arrivals in triage are captured at POST time into a durable pending
# list. A flusher thread writes ~/workspace/.flags/kanban-triage-needed
# after a 45s quiet window; the hermes-inbox-trigger wakes an agent on
# the flag, and the agent runs one triage pass per
# procedures/triage-pass-procedure.md, then deletes the flag. No
# polling anywhere in this path. The kanban-triage-driver cron (4h) is
# the backstop only. Capture rule: the task entered triage right now —
# kind == "created" AND payload status == "triage" (create --triage), OR
# kind == "block_loop_detected" AND payload status == "triage" (the
# loop-breaker parks a repeatedly-blocked worked task in triage; all 3
# tasks in triage on Nov 21 arrived that way, e.g. event 122569). The
# daemon POSTs the task's CURRENT status, so the status check is what
# makes a created/block_loop_detected event a triage arrival. Deliberately
# NOT "any event with status triage": commented/edited events on triage
# tasks (including the triage pass's own disposition comments) would
# re-wake on every comment — a wake loop. A status change that writes no
# task_events row produces no push at all and stays the backstop cron's
# job; the listener cannot see it.
TRIAGE_PENDING_FILE = os.path.join(INBOX, ".triage-pending.json")
TRIAGE_FLAG_FILE = os.path.join(FLAGS_DIR, "kanban-triage-needed")
TRIAGE_QUIET_S = 45
TRIAGE_FLUSH_TICK_S = 5
_TRIAGE_PENDING_LOCK = threading.Lock()
_TRIAGE_EVENT_LINE = re.compile(r"^event (\S+) task (\S+) kind (\S+) status (\S+)")
_TRIAGE_PROCEDURE_PATH = (
    "~/workspace/procedures/triage-pass-procedure.md"
)


def _triage_pending_load():
    try:
        with open(TRIAGE_PENDING_FILE) as f:
            d = json.load(f)
        if isinstance(d, dict) and isinstance(d.get("events"), list):
            return d
    except Exception:
        pass
    return {"events": [], "updated_at": 0}


def _triage_pending_save(d):
    tmp = TRIAGE_PENDING_FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(d, f)
    os.replace(tmp, TRIAGE_PENDING_FILE)


def _triage_capture(data, event_id):
    """Record a triage-arrival event for the next triage-flag flush."""
    kind = str(data.get("kind", ""))
    status = str(data.get("status", ""))
    if status != "triage":
        return
    if kind not in ("created", "block_loop_detected"):
        return
    title = str(data.get("title", "")).replace("\n", " ")[:120]
    ev = {
        "id": event_id,
        "task_id": str(data.get("task_id", "")),
        "kind": kind,
        "status": status,
        "title": title,
    }
    with _TRIAGE_PENDING_LOCK:
        d = _triage_pending_load()
        if any(e.get("id") == event_id for e in d["events"]):
            return
        d["events"].append(ev)
        d["updated_at"] = int(time.time())
        _triage_pending_save(d)
    _event_log(
        "TRIAGEFLAG captured event=%s task=%s kind=%s" % (event_id, ev["task_id"], kind)
    )


def _triage_flag_event_lines(events):
    return [
        "event %s task %s kind %s status %s - %s"
        % (e["id"], e["task_id"], e["kind"], e["status"], e["title"])
        for e in events
    ]


def _triage_flush_once():
    """Write the triage flag if the pending list has gone quiet."""
    with _TRIAGE_PENDING_LOCK:
        d = _triage_pending_load()
        if not d["events"]:
            return
        if int(time.time()) - int(d.get("updated_at", 0)) < TRIAGE_QUIET_S:
            return
        events = d["events"]
        # Merge with an unconsumed flag: keep its events, append new ones.
        merged = []
        seen = set()
        try:
            with open(TRIAGE_FLAG_FILE) as f:
                for line in f:
                    m = _TRIAGE_EVENT_LINE.match(line.strip())
                    if m and m.group(1) not in seen:
                        seen.add(m.group(1))
                        merged.append(line.strip())
        except OSError:
            pass
        for line in _triage_flag_event_lines(events):
            eid = line.split(" ")[1]
            if eid not in seen:
                seen.add(eid)
                merged.append(line)
        try:
            os.makedirs(FLAGS_DIR, exist_ok=True)
            body = (
                "KANBAN-TRIAGE-NEEDED\n"
                "Run ONE event-triggered triage-driver pass for the task(s) below, "
                "following %s exactly, then delete this file.\n\n%s\n"
                % (_TRIAGE_PROCEDURE_PATH, "\n".join(_bound_flag_lines(merged)))
            )
            tmp = TRIAGE_FLAG_FILE + ".tmp"
            with open(tmp, "w") as f:
                f.write(body)
            os.replace(tmp, TRIAGE_FLAG_FILE)
        except Exception as exc:
            _event_log("TRIAGEFLAG flag write FAILED err=%s" % exc)
            return
        _triage_pending_save({"events": [], "updated_at": 0})
        _event_log("TRIAGEFLAG flag written events=%d" % len(events))


def _triage_flusher():
    while True:
        try:
            _triage_flush_once()
        except Exception as exc:
            _event_log("TRIAGEFLAG flusher error err=%s" % exc)
        time.sleep(TRIAGE_FLUSH_TICK_S)


# --- Event-driven stocking trigger (Nov 21, 2026, t_b455eb79) ------------
# Same fabric as the review/verify/lane/triage flags (v1.2.0/v1.3.0/v1.4.0/
# v1.5.0): run-end events are captured at POST time into a durable pending
# list. A flusher thread writes ~/workspace/.flags/kanban-stocking-needed
# after a 45s quiet window; the hermes-inbox-trigger wakes an agent on
# the flag, and the agent runs one stocking pass per
# procedures/stocking-pass-procedure.md, then deletes the flag. No
# polling anywhere in this path. The kanban-stocking-driver cron (1h) is
# the backstop only. Capture rule: kind in (completed, failed, crashed,
# timed_out, gave_up) — a fleet or nousqwen run ending is what frees a
# profile slot and can drop it below floor. No status filter: these
# kinds are terminal whatever status the daemon reports. Deliberately
# NOT profile-filtered here: the POST payload carries no profile (the
# daemon sends id/task_id/kind/title/status/assignee only), so the
# profile join happens in the woken pass (task_runs.profile on the box)
# — a flagged run that belongs to no fleet/nousqwen profile is a logged
# quiet no-op, never an authoring pass. The bench-change half of this
# trigger does NOT flow through this listener: bench files live on this
# VM and are watched by the systemd-supervised bench-watch.path unit,
# which writes ~/workspace/.flags/kanban-stocking-bench-needed directly.
STOCKING_PENDING_FILE = os.path.join(INBOX, ".stocking-pending.json")
STOCKING_FLAG_FILE = os.path.join(FLAGS_DIR, "kanban-stocking-needed")
STOCKING_QUIET_S = 45
STOCKING_FLUSH_TICK_S = 5
_STOCKING_PENDING_LOCK = threading.Lock()
_STOCKING_EVENT_LINE = re.compile(r"^event (\S+) task (\S+) kind (\S+) status (\S+)")
_STOCKING_PROCEDURE_PATH = (
    "~/workspace/procedures/stocking-pass-procedure.md"
)
_STOCKING_RUN_END_KINDS = ("completed", "failed", "crashed", "timed_out", "gave_up")


def _stocking_pending_load():
    try:
        with open(STOCKING_PENDING_FILE) as f:
            d = json.load(f)
        if isinstance(d, dict) and isinstance(d.get("events"), list):
            return d
    except Exception:
        pass
    return {"events": [], "updated_at": 0}


def _stocking_pending_save(d):
    tmp = STOCKING_PENDING_FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(d, f)
    os.replace(tmp, STOCKING_PENDING_FILE)


def _stocking_capture(data, event_id):
    """Record a run-end event for the next stocking-flag flush."""
    kind = str(data.get("kind", ""))
    if kind not in _STOCKING_RUN_END_KINDS:
        return
    status = str(data.get("status", ""))
    title = str(data.get("title", "")).replace("\n", " ")[:120]
    ev = {
        "id": event_id,
        "task_id": str(data.get("task_id", "")),
        "kind": kind,
        "status": status,
        "title": title,
    }
    with _STOCKING_PENDING_LOCK:
        d = _stocking_pending_load()
        if any(e.get("id") == event_id for e in d["events"]):
            return
        d["events"].append(ev)
        d["updated_at"] = int(time.time())
        _stocking_pending_save(d)
    _event_log(
        "STOCKINGFLAG captured event=%s task=%s kind=%s" % (event_id, ev["task_id"], kind)
    )


def _stocking_flag_event_lines(events):
    return [
        "event %s task %s kind %s status %s - %s"
        % (e["id"], e["task_id"], e["kind"], e["status"], e["title"])
        for e in events
    ]


def _stocking_flush_once():
    """Write the stocking flag if the pending list has gone quiet."""
    with _STOCKING_PENDING_LOCK:
        d = _stocking_pending_load()
        if not d["events"]:
            return
        if int(time.time()) - int(d.get("updated_at", 0)) < STOCKING_QUIET_S:
            return
        events = d["events"]
        # Merge with an unconsumed flag: keep its events, append new ones.
        merged = []
        seen = set()
        try:
            with open(STOCKING_FLAG_FILE) as f:
                for line in f:
                    m = _STOCKING_EVENT_LINE.match(line.strip())
                    if m and m.group(1) not in seen:
                        seen.add(m.group(1))
                        merged.append(line.strip())
        except OSError:
            pass
        for line in _stocking_flag_event_lines(events):
            eid = line.split(" ")[1]
            if eid not in seen:
                seen.add(eid)
                merged.append(line)
        try:
            os.makedirs(FLAGS_DIR, exist_ok=True)
            body = (
                "KANBAN-STOCKING-NEEDED\n"
                "Run ONE event-triggered stocking-driver pass for the run-end event(s) below, "
                "following %s exactly, then delete this file.\n\n%s\n"
                % (_STOCKING_PROCEDURE_PATH, "\n".join(_bound_flag_lines(merged)))
            )
            tmp = STOCKING_FLAG_FILE + ".tmp"
            with open(tmp, "w") as f:
                f.write(body)
            os.replace(tmp, STOCKING_FLAG_FILE)
        except Exception as exc:
            _event_log("STOCKINGFLAG flag write FAILED err=%s" % exc)
            return
        _stocking_pending_save({"events": [], "updated_at": 0})
        _event_log("STOCKINGFLAG flag written events=%d" % len(events))


def _stocking_flusher():
    while True:
        try:
            _stocking_flush_once()
        except Exception as exc:
            _event_log("STOCKINGFLAG flusher error err=%s" % exc)
        time.sleep(STOCKING_FLUSH_TICK_S)


# --- Event-driven routing trigger (Dec 7, 2026, t_0cec84b8, Phase 2) ------
# Same fabric as the triage/stocking flags (v1.5.0/v1.6.0): task creations
# assigned to a fleet profile whose title matches the authoring gate's
# audit/judgment patterns are captured at POST time into a durable pending
# list. A flusher thread writes ~/workspace/.flags/kanban-routing-needed
# after a 45s quiet window; the hermes-inbox-trigger wakes a routing-scan
# pass, and the pass applies the FULL routing rule (title + Deliverable:/
# Task: lines + body, including the Work-type-build hatch, per the
# routing-scan body) before reassigning anything — the flag is a wake, not
# a verdict. The kanban-routing-scan cron (weekly) is the backstop only.
# Capture rule: kind == "created" AND assignee in the fleet (kai, george,
# ned, fred, nousqwen — the scan's scope; the gate also routes gemini /
# cloudflare, which the scan does not cover) AND the title matches any
# AUDIT_PATTERNS or JUDGMENT_PATTERNS regex from
# ~/workspace/custom-skills/hermes-kanban-tasks/check-task-size.py
# (title-only at the listener: the POST payload carries title + assignee
# only, no body; patterns match lowercased, exactly as the gate does).
# Patterns load from the checker at first use (single source of truth);
# if the load fails, the embedded copy below (verbatim as of 2026-12-07)
# is used and the fallback is logged.
ROUTING_PENDING_FILE = os.path.join(INBOX, ".routing-pending.json")
ROUTING_FLAG_FILE = os.path.join(FLAGS_DIR, "kanban-routing-needed")
ROUTING_QUIET_S = 45
ROUTING_FLUSH_TICK_S = 5
_ROUTING_PENDING_LOCK = threading.Lock()
_ROUTING_EVENT_LINE = re.compile(r"^event (\S+) task (\S+) kind (\S+) status (\S+)")
_ROUTING_CONSUMER_PATH = (
    "~/workspace/procedures/kanban-routing-scan.md"
)
_ROUTING_FLEET = ("kai", "george", "ned", "fred", "nousqwen")
_ROUTING_CHECKER = os.path.join(
    WORKSPACE, "custom-skills", "hermes-kanban-tasks", "check-task-size.py"
)
# Fallback copy — verbatim from check-task-size.py as of 2026-12-07.
# Used only if the checker file cannot be loaded; the checker is the
# source of truth and the load is logged either way.
_ROUTING_AUDIT_FALLBACK = {
    "audit": r"\baudit\b",
    "baseline": r"\bbaseline\b",
    "independent verification": r"independent verification",
    "verification drive": r"verification drive",
    "fact-check": r"fact[- ]check",
    "cross-check": r"cross[- ]check",
    "verify- family title": r"^verify[- ]",
    "probe": r"\bprobe\b",
    "crawl/observe": r"\bcrawl\b|\bobserve\b",
}
_ROUTING_JUDGMENT_FALLBACK = {
    "research": r"\bresearch\b",
    "census": r"\bcensus\b",
    "diagnosis": r"\bdiagnos\w*\b",
    "survey": r"\bsurvey\b",
    "blueprint": r"\bblueprint\b",
    "spec task": r"^spec\b|\bspec the\b|\bspec for\b",
    "plan task": r"^plan (the|a|for)\b|\bplan only\b",
}
_ROUTING_PATTERNS = None
_ROUTING_PATTERNS_SOURCE = None


def _routing_patterns():
    """(audit, judgment) pattern dicts, loaded once from the checker."""
    global _ROUTING_PATTERNS, _ROUTING_PATTERNS_SOURCE
    if _ROUTING_PATTERNS is not None:
        return _ROUTING_PATTERNS
    try:
        import importlib.util

        spec = importlib.util.spec_from_file_location(
            "check_task_size", _ROUTING_CHECKER
        )
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _ROUTING_PATTERNS = (dict(mod.AUDIT_PATTERNS), dict(mod.JUDGMENT_PATTERNS))
        _ROUTING_PATTERNS_SOURCE = "checker"
    except Exception as exc:
        _ROUTING_PATTERNS = (
            dict(_ROUTING_AUDIT_FALLBACK),
            dict(_ROUTING_JUDGMENT_FALLBACK),
        )
        _ROUTING_PATTERNS_SOURCE = "fallback:%s" % exc
    _event_log("ROUTINGFLAG patterns source=%s" % _ROUTING_PATTERNS_SOURCE)
    return _ROUTING_PATTERNS


def _routing_match(title):
    """Pattern names matching the (lowercased) title, else []."""
    audit, judgment = _routing_patterns()
    low = str(title or "").lower()
    hits = [name for name, pat in audit.items() if re.search(pat, low)]
    hits += [name for name, pat in judgment.items() if re.search(pat, low)]
    return hits


def _routing_pending_load():
    try:
        with open(ROUTING_PENDING_FILE) as f:
            d = json.load(f)
        if isinstance(d, dict) and isinstance(d.get("events"), list):
            return d
    except Exception:
        pass
    return {"events": [], "updated_at": 0}


def _routing_pending_save(d):
    tmp = ROUTING_PENDING_FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(d, f)
    os.replace(tmp, ROUTING_PENDING_FILE)


def _routing_capture(data, event_id):
    """Record a possibly-misrouted fleet creation for the next routing-flag flush."""
    if str(data.get("kind", "")) != "created":
        return
    if str(data.get("assignee", "")).strip().lower() not in _ROUTING_FLEET:
        return
    title = str(data.get("title", "")).replace("\n", " ")[:120]
    hits = _routing_match(title)
    if not hits:
        return
    ev = {
        "id": event_id,
        "task_id": str(data.get("task_id", "")),
        "kind": "created",
        "status": str(data.get("status", "")),
        "title": title,
        "patterns": hits,
    }
    with _ROUTING_PENDING_LOCK:
        d = _routing_pending_load()
        if any(e.get("id") == event_id for e in d["events"]):
            return
        d["events"].append(ev)
        d["updated_at"] = int(time.time())
        _routing_pending_save(d)
    _event_log(
        "ROUTINGFLAG captured event=%s task=%s patterns=%s"
        % (event_id, ev["task_id"], ",".join(hits))
    )


def _routing_flag_event_lines(events):
    return [
        "event %s task %s kind %s status %s - %s [routing: %s]"
        % (
            e["id"],
            e["task_id"],
            e["kind"],
            e["status"],
            e["title"],
            ",".join(e.get("patterns", [])),
        )
        for e in events
    ]


def _routing_flush_once():
    """Write the routing flag if the pending list has gone quiet."""
    with _ROUTING_PENDING_LOCK:
        d = _routing_pending_load()
        if not d["events"]:
            return
        if int(time.time()) - int(d.get("updated_at", 0)) < ROUTING_QUIET_S:
            return
        events = d["events"]
        # Merge with an unconsumed flag: keep its events, append new ones.
        merged = []
        seen = set()
        try:
            with open(ROUTING_FLAG_FILE) as f:
                for line in f:
                    m = _ROUTING_EVENT_LINE.match(line.strip())
                    if m and m.group(1) not in seen:
                        seen.add(m.group(1))
                        merged.append(line.strip())
        except OSError:
            pass
        for line in _routing_flag_event_lines(events):
            eid = line.split(" ")[1]
            if eid not in seen:
                seen.add(eid)
                merged.append(line)
        try:
            os.makedirs(FLAGS_DIR, exist_ok=True)
            body = (
                "KANBAN-ROUTING-NEEDED\n"
                "Run ONE event-triggered routing-scan pass for the task(s) below, "
                "following %s exactly, then delete this file.\n\n%s\n"
                % (_ROUTING_CONSUMER_PATH, "\n".join(_bound_flag_lines(merged)))
            )
            tmp = ROUTING_FLAG_FILE + ".tmp"
            with open(tmp, "w") as f:
                f.write(body)
            os.replace(tmp, ROUTING_FLAG_FILE)
        except Exception as exc:
            _event_log("ROUTINGFLAG flag write FAILED err=%s" % exc)
            return
        _routing_pending_save({"events": [], "updated_at": 0})
        _event_log("ROUTINGFLAG flag written events=%d" % len(events))


def _routing_flusher():
    while True:
        try:
            _routing_flush_once()
        except Exception as exc:
            _event_log("ROUTINGFLAG flusher error err=%s" % exc)
        time.sleep(ROUTING_FLUSH_TICK_S)


# --- Kanban DB corruption signal (event leg, t_db229257, Dec 3, 2026) -----
# The box-side .path unit watches for ~/.hermes/kanban.db.corrupt.*.bak
# (minted by the hermes CLI guard on a refused open) and its oneshot posts to
# POST /kanban-db-corrupt here. This writes ~/workspace/.flags/kanban-db-corrupt
# directly — no debounce: corruption is rare and the alert path must fire
# within ~1-2 min. The hermes-inbox-trigger hook wakes an agent pass on the
# flag per procedures/kanban-db-corrupt-pass-procedure.md; the pass deletes
# the flag. NOT routed through /kanban-event: a corrupt signal is not a kanban
# task event and must not pollute the kanban-push stream or the review/lane
# flags. The flag content carries the corrupt filename + detection time so the
# pass can name the newest verified-good recovery candidate.
CORRUPT_FLAG_FILE = os.path.join(FLAGS_DIR, "kanban-db-corrupt")
_CORRUPT_PROCEDURE_PATH = (
    "~/workspace/procedures/kanban-db-corrupt-pass-procedure.md"
)


def _write_corrupt_flag(corrupt_file, detected_at):
    """Write the kanban-db-corrupt flag atomically. Returns True on success."""
    received = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    body = (
        "KANBAN-DB-CORRUPT\n"
        "Run ONE event-triggered kanban-db-corrupt pass for the signal below, "
        "following %s exactly, then delete this file.\n\n"
        "file: %s\n"
        "detected_at: %s\n"
        "received_at: %s\n"
        % (_CORRUPT_PROCEDURE_PATH, corrupt_file, detected_at, received)
    )
    try:
        os.makedirs(FLAGS_DIR, exist_ok=True)
        tmp = CORRUPT_FLAG_FILE + ".tmp"
        with open(tmp, "w") as f:
            f.write(body)
        os.replace(tmp, CORRUPT_FLAG_FILE)
    except Exception as exc:
        _event_log("CORRUPT flag write FAILED err=%s" % exc)
        return False
    _event_log("CORRUPT flag written file=%s" % corrupt_file)
    return True


# --- GitHub webhook receiver (event conversion Phase 1, t_670d8dbc) --------
# POST /github-webhook: GitHub delivers push / pull_request / check_run /
# ping events here through the box's funneled :8443 /github-webhook path.
# Security: HMAC-SHA256 (X-Hub-Signature-256) against GITHUB_WEBHOOK_SECRET,
# read ONCE from the process environment at startup — the value is never
# written to a file, log, or board, and the endpoint FAILS CLOSED (401) when
# the secret is unset. Provisioning: ~/workspace/bin/provision-github-webhook.py
# (generates the secret in-process, registers the webhook, sets the systemd
# manager env, restarts this service). Dedupe: X-GitHub-Delivery ids in a
# bounded seen-file (delivery ids only — no payloads, no secrets). Flags
# follow the corrupt-flag pattern: direct atomic write, merged with any
# unconsumed flag, deduped by delivery id. Flag names match the
# hermes-inbox-trigger hook's kanban-*-needed glob, so the hook wakes the agent
# with the flag name + content and the agent runs the named driver pass.
GITHUB_SECRET_ENV = "GITHUB_WEBHOOK_SECRET"
GITHUB_SEEN_FILE = os.path.join(INBOX, ".github-webhook-seen.json")
GITHUB_SEEN_MAX = 500
GITHUB_FLAG_OKF = os.path.join(FLAGS_DIR, "kanban-okf-hub-gate-needed")
GITHUB_FLAG_PR = os.path.join(FLAGS_DIR, "kanban-pr-merge-needed")
GITHUB_HUB_REPO = os.environ.get("BRIDGE_GITHUB_HUB_REPO", "<owner>/<hub-repo>")
GITHUB_OWNER = os.environ.get("BRIDGE_GITHUB_OWNER", "<owner>")
GITHUB_HUB_REF = "refs/heads/main"
GITHUB_OKF_PROCEDURE = (
    "~/workspace/procedures/okf-hub-gate-check.md"
)
GITHUB_PR_PROCEDURE = (
    "~/workspace/procedures/pr-merge-queue-driver.md"
)
_GITHUB_SECRET = None  # set once in main() from the environment; never logged
_GITHUB_SEEN_LOCK = threading.Lock()


def _github_load_secret():
    """Read the webhook secret from the environment into memory. Returns
    True when armed. The value is never written anywhere or logged."""
    global _GITHUB_SECRET
    value = os.environ.get(GITHUB_SECRET_ENV) or ""
    _GITHUB_SECRET = value if value else None
    return _GITHUB_SECRET is not None


def _github_verify_signature(raw, header):
    """HMAC-SHA256 check. False when the secret is unset (fail closed) or
    the header is missing/malformed/mismatched. Constant-time compare."""
    if not _GITHUB_SECRET:
        return False
    if not header or not header.startswith("sha256="):
        return False
    expected = hmac.new(
        _GITHUB_SECRET.encode("utf-8"), raw, hashlib.sha256
    ).hexdigest()
    return hmac.compare_digest("sha256=" + expected, header)


def _github_seen_load():
    try:
        with open(GITHUB_SEEN_FILE) as f:
            d = json.load(f)
        if isinstance(d, list):
            return [str(x) for x in d]
    except Exception:
        pass
    return []


def _github_seen_save(ids):
    os.makedirs(INBOX, exist_ok=True)
    tmp = GITHUB_SEEN_FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(ids, f)
    os.replace(tmp, GITHUB_SEEN_FILE)


def _github_delivery_seen(delivery_id):
    """True if this delivery id was already handled (and record it if new).
    Only called AFTER signature verification, so only GitHub-signed
    deliveries can consume an id."""
    with _GITHUB_SEEN_LOCK:
        ids = _github_seen_load()
        if delivery_id in ids:
            return True
        ids.append(delivery_id)
        _github_seen_save(ids[-GITHUB_SEEN_MAX:])
        return False


def _github_write_flag(flag_file, header_line, procedure_path, event_line):
    """Atomically write (or merge into) a webhook flag file. The first 600
    chars are what the inbox-trigger hook puts in its wake payload, so the
    header + first event line stay short. Returns True on success."""
    received = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    new_line = "%s received_at %s" % (event_line, received)
    merged = []
    seen = set()
    try:
        with open(flag_file) as f:
            for line in f:
                line = line.strip()
                m = re.match(r"^delivery (\S+)", line)
                if m:
                    if m.group(1) in seen:
                        continue
                    seen.add(m.group(1))
                if line:
                    merged.append(line)
    except OSError:
        pass
    delivery = event_line.split(" ")[1] if event_line.split(" ") else ""
    if delivery in seen:
        return True  # already recorded in an unconsumed flag
    if not merged:
        merged = [
            header_line,
            "Run ONE pass for the event(s) below, following %s, then delete this file."
            % procedure_path,
            "",
        ]
    merged.append(new_line)
    try:
        os.makedirs(FLAGS_DIR, exist_ok=True)
        tmp = flag_file + ".tmp"
        with open(tmp, "w") as f:
            f.write("\n".join(_bound_flag_lines(merged)) + "\n")
        os.replace(tmp, flag_file)
    except Exception as exc:
        _event_log("GITHUB-WEBHOOK flag write FAILED err=%s" % exc)
        return False
    return True


def log(method, path, status):
    ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    line = "[%s] %s %s -> %s\n" % (ts, method, path, status)
    try:
        with open(LOG_FILE, "a") as f:
            f.write(line)
    except Exception:
        pass


class Handler(BaseHTTPRequestHandler):
    server_version = "MuseInbox/1.0"

    def _send_json(self, status_code, payload):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
        log(self.command, self.path.split("?")[0], status_code)

    def _read_json_body(self):
        """Read and parse the request body as JSON. Returns (data, error_msg)."""
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except (TypeError, ValueError):
            length = 0
        if length <= 0 or length > 1_048_576:  # 1 MB cap
            return None, "empty or oversized body"
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
        except Exception as exc:
            return None, "malformed JSON: %s" % exc
        if not isinstance(data, dict):
            return None, "JSON body must be an object"
        return data, None

    def _read_raw_body(self, max_bytes=1_048_576):
        """Read the raw request body. Returns (raw, data, error_msg) where
        data is the parsed JSON object (or None). The raw bytes are needed
        for HMAC verification; _read_json_body discards them."""
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except (TypeError, ValueError):
            length = 0
        if length <= 0 or length > max_bytes:
            return None, None, "empty or oversized body"
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
        except Exception as exc:
            return None, None, "malformed JSON: %s" % exc
        if not isinstance(data, dict):
            return None, None, "JSON body must be an object"
        return raw, data, None

    def do_GET(self):
        try:
            path = self.path.split("?")[0]
            if path == "/health":
                self._send_json(200, {"status": "ok"})
            elif path == "/health/detailed":
                self._handle_health_detailed()
            else:
                self._send_json(404, {"ok": False, "error": "not found"})
        except Exception:
            try:
                self._send_json(500, {"ok": False, "error": "internal error"})
            except Exception:
                pass

    def _handle_health_detailed(self):
        """Detailed health: tunnel status, daemon status, last event, uptime."""
        import subprocess

        result = {
            "status": "ok",
            "version": VERSION,
            "listener_uptime_secs": int(time.time() - START_TIME),
            "tunnel": "unknown",
            "push_daemon": "unknown",
            "last_event_at": 0,
            "github_webhook": "armed" if _GITHUB_SECRET else "unarmed",
        }

        # Last event timestamp (thread-safe read)
        with LAST_EVENT_LOCK:
            result["last_event_at"] = LAST_EVENT_AT["ts"]

        # Tunnel check: can we SSH to the box? (short timeout, don't block)
        try:
            r = subprocess.run(
                [os.path.join(WORKSPACE, "bin", "mwh-safe.sh"), "echo ok"],
                capture_output=True, text=True, timeout=15,
            )
            result["tunnel"] = "up" if r.returncode == 0 and "ok" in r.stdout else "down"
        except Exception:
            result["tunnel"] = "down"

        # Push daemon check: is it running on the box?
        try:
            r = subprocess.run(
                [os.path.join(WORKSPACE, "bin", "mwh-safe.sh"),
                 "pgrep -f kanban-events-daemon.py >/dev/null && echo running || echo stopped"],
                capture_output=True, text=True, timeout=15,
            )
            out = r.stdout.strip().split("\n")[-1] if r.stdout else ""
            result["push_daemon"] = "running" if "running" in out else "stopped"
        except Exception:
            result["push_daemon"] = "unknown"

        # Overall status degrades if components are down
        if result["tunnel"] == "down" or result["push_daemon"] == "stopped":
            result["status"] = "degraded"

        self._send_json(200, result)

    def do_POST(self):
        try:
            path = self.path.split("?")[0]
            if path == "/kanban-event":
                self._handle_kanban_event()
            elif path == "/kanban-db-corrupt":
                self._handle_kanban_db_corrupt()
            elif path == "/github-webhook":
                self._handle_github_webhook()
            elif path == "/inbox":
                self._handle_inbox()
            else:
                self._send_json(404, {"ok": False, "error": "not found"})
        except Exception:
            try:
                self._send_json(500, {"ok": False, "error": "internal error"})
            except Exception:
                pass

    def _handle_kanban_event(self):
        data, err = self._read_json_body()
        if err:
            self._send_json(400, {"ok": False, "error": err})
            return
        for field in ("id", "task_id", "kind"):
            if field not in data:
                self._send_json(400, {"ok": False, "error": "missing field: %s" % field})
                return
        event_id = str(data["id"])
        if not SAFE_ID.match(event_id):
            self._send_json(400, {"ok": False, "error": "invalid id"})
            return
        try:
            os.makedirs(KANBAN_PUSH_DIR, exist_ok=True)
            dest = os.path.join(KANBAN_PUSH_DIR, event_id + ".json")
            with open(dest, "w") as f:
                json.dump(data, f, indent=2)
                f.write("\n")
            # Record for /health/detailed
            with LAST_EVENT_LOCK:
                LAST_EVENT_AT["ts"] = int(time.time())
        except Exception as exc:
            self._send_json(500, {"ok": False, "error": "write failed: %s" % exc})
            return
        # Event-driven Option A check: a completed task gets its adapter
        # verdict without waiting for any poll. Never blocks the response.
        if str(data.get("kind", "")) == "completed" and data.get("task_id"):
            try:
                _spawn_verify(str(data["task_id"]), event_id)
            except Exception as exc:
                _event_log("spawn failed event=%s err=%s" % (event_id, exc))
        # Event-driven review trigger: capture significant events for the
        # debounced kanban-review-needed flag. Never blocks the response.
        try:
            _review_capture(data, event_id)
        except Exception as exc:
            _event_log("REVIEW capture failed event=%s err=%s" % (event_id, exc))
        # Event-driven verify trigger: capture completions for the
        # debounced kanban-verify-needed flag. Never blocks the response.
        try:
            _verify_capture(data, event_id)
        except Exception as exc:
            _event_log("VERIFYFLAG capture failed event=%s err=%s" % (event_id, exc))
        # Event-driven lane trigger: capture muse-queue-ready events for
        # the debounced muse-lane-needed flag. Never blocks the response.
        try:
            _lane_capture(data, event_id)
        except Exception as exc:
            _event_log("LANEFLAG capture failed event=%s err=%s" % (event_id, exc))
        # Event-driven triage trigger: capture triage arrivals for the
        # debounced kanban-triage-needed flag. Never blocks the response.
        try:
            _triage_capture(data, event_id)
        except Exception as exc:
            _event_log("TRIAGEFLAG capture failed event=%s err=%s" % (event_id, exc))
        # Event-driven stocking trigger: capture run-end events for the
        # debounced kanban-stocking-needed flag. Never blocks the response.
        try:
            _stocking_capture(data, event_id)
        except Exception as exc:
            _event_log("STOCKINGFLAG capture failed event=%s err=%s" % (event_id, exc))
        # Event-driven routing trigger: capture possibly-misrouted fleet
        # creations for the debounced kanban-routing-needed flag. Never
        # blocks the response.
        try:
            _routing_capture(data, event_id)
        except Exception as exc:
            _event_log("ROUTINGFLAG capture failed event=%s err=%s" % (event_id, exc))
        self._send_json(200, {"ok": True})

    def _handle_kanban_db_corrupt(self):
        """POST /kanban-db-corrupt: box .path unit signalling a minted .bak file.

        Body: {"file": "<basename, e.g. kanban.db.corrupt.<hash>.bak>",
        "detected_at": <epoch seconds, optional>}. Writes the
        ~/workspace/.flags/kanban-db-corrupt flag; the hermes-inbox-trigger
        hook wakes the corrupt pass on it. Never blocks on anything else.
        """
        data, err = self._read_json_body()
        if err:
            self._send_json(400, {"ok": False, "error": err})
            return
        corrupt_file = str(data.get("file", "")).strip()
        if corrupt_file and not SAFE_ID.match(corrupt_file):
            self._send_json(400, {"ok": False, "error": "invalid file"})
            return
        if not corrupt_file:
            corrupt_file = "(unnamed)"
        try:
            detected_at = int(data.get("detected_at") or 0)
        except (TypeError, ValueError):
            detected_at = 0
        detected = (
            datetime.fromtimestamp(detected_at, tz=timezone.utc).strftime(
                "%Y-%m-%dT%H:%M:%SZ"
            )
            if detected_at
            else "(unknown)"
        )
        if _write_corrupt_flag(corrupt_file, detected):
            with LAST_EVENT_LOCK:
                LAST_EVENT_AT["ts"] = int(time.time())
            self._send_json(200, {"ok": True})
        else:
            self._send_json(500, {"ok": False, "error": "flag write failed"})

    def _handle_github_webhook(self):
        """POST /github-webhook: signature-verified GitHub event receiver.

        Order of checks: body size/parse → delivery id shape → HMAC (fail
        closed) → delivery dedupe → event routing. Only signed deliveries can
        consume a delivery id or write a flag. ping answers 200 with no flag.
        push to the hub repo's main writes kanban-okf-hub-gate-needed;
        pull_request / completed check_run on <owner> repos writes
        kanban-pr-merge-needed. Everything else is 200 + ignored (logged).
        """
        raw, data, err = self._read_raw_body(4_194_304)
        if err:
            self._send_json(400, {"ok": False, "error": err})
            return
        delivery = str(self.headers.get("X-GitHub-Delivery") or "")
        if not SAFE_ID.match(delivery):
            self._send_json(400, {"ok": False, "error": "invalid delivery id"})
            return
        event = str(self.headers.get("X-GitHub-Event") or "")
        if not _github_verify_signature(
            raw, self.headers.get("X-Hub-Signature-256")
        ):
            _event_log(
                "GITHUB-WEBHOOK rejected event=%s delivery=%s reason=%s"
                % (
                    event or "(none)",
                    delivery,
                    "no-secret" if not _GITHUB_SECRET else "bad-signature",
                )
            )
            self._send_json(401, {"ok": False, "error": "bad signature"})
            return
        if _github_delivery_seen(delivery):
            _event_log(
                "GITHUB-WEBHOOK duplicate delivery=%s event=%s ignored"
                % (delivery, event)
            )
            self._send_json(200, {"ok": True, "deduped": True})
            return
        if event == "ping":
            _event_log("GITHUB-WEBHOOK ping delivery=%s" % delivery)
            self._send_json(200, {"ok": True, "event": "pong"})
            return
        repo = data.get("repository") or {}
        repo_name = str(repo.get("full_name") or "")
        owner = str((repo.get("owner") or {}).get("login") or "")
        if event == "push":
            if repo_name == GITHUB_HUB_REPO and data.get("ref") == GITHUB_HUB_REF:
                sha = str(data.get("after") or "")[:40]
                line = "delivery %s repo %s ref %s sha %s" % (
                    delivery,
                    repo_name,
                    GITHUB_HUB_REF,
                    sha,
                )
                ok = _github_write_flag(
                    GITHUB_FLAG_OKF,
                    "KANBAN-OKF-HUB-GATE-NEEDED",
                    GITHUB_OKF_PROCEDURE,
                    line,
                )
                _event_log(
                    "GITHUB-WEBHOOK push delivery=%s repo=%s sha=%s flag=%s"
                    % (delivery, repo_name, sha, "ok" if ok else "FAILED")
                )
                self._send_json(200, {"ok": ok})
            else:
                _event_log(
                    "GITHUB-WEBHOOK push ignored delivery=%s repo=%s ref=%s"
                    % (delivery, repo_name, data.get("ref"))
                )
                self._send_json(200, {"ok": True, "ignored": True})
            return
        if event in ("pull_request", "check_run"):
            if owner != GITHUB_OWNER:
                _event_log(
                    "GITHUB-WEBHOOK %s ignored delivery=%s repo=%s owner=%s"
                    % (event, delivery, repo_name, owner)
                )
                self._send_json(200, {"ok": True, "ignored": True})
                return
            if event == "check_run" and data.get("action") != "completed":
                _event_log(
                    "GITHUB-WEBHOOK check_run ignored delivery=%s action=%s"
                    % (delivery, data.get("action"))
                )
                self._send_json(200, {"ok": True, "ignored": True})
                return
            if event == "pull_request":
                number = data.get("number", "")
                action = str(data.get("action") or "")
                line = "delivery %s repo %s event pull_request action %s number %s" % (
                    delivery,
                    repo_name,
                    action,
                    number,
                )
            else:
                name = str((data.get("check_run") or {}).get("name") or "")
                line = "delivery %s repo %s event check_run name %s" % (
                    delivery,
                    repo_name,
                    name,
                )
            ok = _github_write_flag(
                GITHUB_FLAG_PR,
                "KANBAN-PR-MERGE-NEEDED",
                GITHUB_PR_PROCEDURE,
                line,
            )
            _event_log(
                "GITHUB-WEBHOOK %s delivery=%s repo=%s flag=%s"
                % (event, delivery, repo_name, "ok" if ok else "FAILED")
            )
            self._send_json(200, {"ok": ok})
            return
        _event_log(
            "GITHUB-WEBHOOK ignored event=%s delivery=%s repo=%s"
            % (event or "(none)", delivery, repo_name)
        )
        self._send_json(200, {"ok": True, "ignored": True})

    def _handle_inbox(self):
        data, err = self._read_json_body()
        if err:
            self._send_json(400, {"ok": False, "error": err})
            return
        if "id" not in data or "body" not in data:
            self._send_json(400, {"ok": False, "error": "missing field: id and body required"})
            return
        msg_id = str(data["id"])
        if not SAFE_ID.match(msg_id):
            self._send_json(400, {"ok": False, "error": "invalid id"})
            return
        try:
            os.makedirs(FROM_HERMES_DIR, exist_ok=True)
            dest = os.path.join(FROM_HERMES_DIR, msg_id + ".md")
            with open(dest, "w") as f:
                f.write(str(data["body"]))
        except Exception as exc:
            self._send_json(500, {"ok": False, "error": "write failed: %s" % exc})
            return
        self._send_json(200, {"ok": True})

    def log_message(self, format, *args):
        # Suppress stderr noise; all logging goes to listener.log
        pass


def _heartbeat_loop():
    """Touch the work-guard heartbeat file so the failsafe knows we're alive."""
    while True:
        try:
            with open(HEARTBEAT_FILE, "w") as f:
                f.write(str(time.time()))
        except OSError:
            pass
        time.sleep(HEARTBEAT_INTERVAL_S)


def main():
    os.makedirs(INBOX, exist_ok=True)
    os.makedirs(KANBAN_PUSH_DIR, exist_ok=True)
    os.makedirs(FROM_HERMES_DIR, exist_ok=True)
    # GitHub webhook secret: environment only, never a file. Fail closed
    # (401) when unset; the armed/unarmed state is visible in the startup
    # log line and in /health/detailed.
    armed = _github_load_secret()
    _event_log(
        "GITHUB-WEBHOOK %s" % ("armed" if armed else "unarmed (secret unset)")
    )
    # Self-heartbeat: daemon thread, never blocks shutdown.
    t = threading.Thread(target=_heartbeat_loop, name="work-guard-heartbeat", daemon=True)
    t.start()
    # Review-flag flusher: daemon thread, flushes the pending review list
    # to ~/workspace/.flags/kanban-review-needed after a quiet window.
    os.makedirs(FLAGS_DIR, exist_ok=True)
    rt = threading.Thread(target=_review_flusher, name="review-flusher", daemon=True)
    rt.start()
    # Verify-flag flusher: daemon thread, flushes the pending verify list
    # to ~/workspace/.flags/kanban-verify-needed after a quiet window.
    vt = threading.Thread(target=_verify_flusher, name="verify-flusher", daemon=True)
    vt.start()
    # Lane-flag flusher: daemon thread, flushes the pending lane list
    # to ~/workspace/.flags/muse-lane-needed after a quiet window.
    lt = threading.Thread(target=_lane_flusher, name="lane-flusher", daemon=True)
    lt.start()
    # Triage-flag flusher: daemon thread, flushes the pending triage list
    # to ~/workspace/.flags/kanban-triage-needed after a quiet window.
    tt = threading.Thread(target=_triage_flusher, name="triage-flusher", daemon=True)
    tt.start()
    # Stocking-flag flusher: daemon thread, flushes the pending stocking list
    # to ~/workspace/.flags/kanban-stocking-needed after a quiet window.
    st = threading.Thread(target=_stocking_flusher, name="stocking-flusher", daemon=True)
    st.start()
    # Routing-flag flusher: daemon thread, flushes the pending routing list
    # to ~/workspace/.flags/kanban-routing-needed after a quiet window.
    rt2 = threading.Thread(target=_routing_flusher, name="routing-flusher", daemon=True)
    rt2.start()
    server = HTTPServer((HOST, PORT), Handler)
    log("START", "listener", "listening on %s:%d" % (HOST, PORT))
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
