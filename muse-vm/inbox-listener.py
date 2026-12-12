#!/usr/bin/env python3
"""inbox-listener.py — Self-healing HTTP listener on Muse VM.

Receives PUSHED kanban events and inbox messages from your Hermes box
over Tailscale (this VM's tailnet IP: <your-vm-tailnet-ip>).

Endpoints:
  POST /kanban-event  — JSON body with required fields (id, task_id, kind);
                        writes ~/workspace/inbox/kanban-push/<event_id>.json, 200 {"ok": true}
  POST /inbox          — JSON body with fields (id, body);
                        writes ~/workspace/inbox/from-hermes/<id>.md, 200 {"ok": true}
  GET  /health         — 200 {"status": "ok"}

Stdlib only. Logs to ~/workspace/inbox/listener.log.
Robust: every request is wrapped in exception handling; a bad request
never kills the server.
"""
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
VERSION = "1.6.0"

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

# Heartbeat for the work-guard failsafe (see docs/WORK-GUARD.md) — keeps the failsafe from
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
# the Option A completion-verification hook plan (Nov 15, 2026).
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
# agent runs one review pass per hidden_files/review-pass-procedure.md,
# then deletes the flag. No polling anywhere in this path.
FLAGS_DIR = os.path.join(WORKSPACE, ".flags")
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
    "verification_failed",  # Hermes 1.0 terminal verdict kind
}
_PENDING_LOCK = threading.Lock()
_EVENT_LINE = re.compile(r"^event (\S+) task (\S+) kind (\S+) status (\S+)")
_PROCEDURE_PATH = (
    "~/workspace/review-pass-procedure.md"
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
        return
    title = str(data.get("title", "")).replace("\n", " ")[:120]
    ev = {
        "id": event_id,
        "task_id": str(data.get("task_id", "")),
        "kind": kind,
        "status": status,
        "title": title,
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
                % (_PROCEDURE_PATH, "\n".join(merged))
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
# verify pass per ~/workspace/verify-pass-procedure.md, then deletes the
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
    "~/workspace/verify-pass-procedure.md"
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
                % (_VERIFY_PROCEDURE_PATH, "\n".join(merged))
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
# lane pass per ~/workspace/lane-pass-procedure.md, then deletes the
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
    "~/workspace/lane-pass-procedure.md"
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
                % (_LANE_PROCEDURE_PATH, "\n".join(merged))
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
# ~/workspace/triage-pass-procedure.md, then deletes the flag. No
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
    "~/workspace/triage-pass-procedure.md"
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
                % (_TRIAGE_PROCEDURE_PATH, "\n".join(merged))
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
# ~/workspace/stocking-pass-procedure.md, then deletes the flag. No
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
    "~/workspace/stocking-pass-procedure.md"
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
                % (_STOCKING_PROCEDURE_PATH, "\n".join(merged))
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
        self._send_json(200, {"ok": True})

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
