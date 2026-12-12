"""kanban_compat — Hermes v0.17 / 1.0 adaptation shim (plan §7, Dec 11 2026).

One small compatibility layer so stocking/review/inbox/scorecard machinery
runs unchanged on v0.17 today and on 1.0 after cutover. Rollback needs no
machinery revert: every function is version-detecting and the v0.17 branch
reproduces current behavior exactly.

Consumers import this module (box copy synced beside fleetops) or mirror
the two shell-facing rules: board_db_path and board_cli_args.
"""
import os
import re

DEFAULT_ROOT = "/home/ubuntu/.hermes"
DEFAULT_BOARD = "default"

KNOWN_STATUSES = {
    "triage", "todo", "ready", "running", "review",
    "blocked", "done", "archived", "scheduled",
}
# Statuses a consumer may act on. Anything else (incl. future 1.0 names)
# is parked: never dispatch, never count as failure.
ACTIONABLE_STATUSES = {"todo", "ready", "review"}

SIGNIFICANT_KINDS = {
    "completed", "blocked", "crashed", "failed", "gave_up",
    "gave-up", "timed_out", "verification_failed",
}
KNOWN_KINDS = SIGNIFICANT_KINDS | {
    "created", "claimed", "promoted", "reclaimed", "assigned",
    "commented", "edited", "unblocked", "block_loop_detected",
    "heartbeat", "checkpoint",
    # Hermes 1.0 kinds observed live Dec 12, 2026 (task_events 24h census)
    "spawned", "owner_admitted", "worker_bound", "worker_lost",
    "worker_result", "worker_registered", "protocol_violation",
    "claim_extended", "reaper_reclaimed", "reclaim_deferred",
    "respawn_guarded", "terminal_worker_reaped", "archived",
    "model_override_set", "specified", "skipped_nonspawnable",
    "attached",
}


def parse_version(text):
    """'hermes v1.0.0+7.g5b5e439' -> (1, 0, 0); 'v0.17.0' -> (0, 17, 0)."""
    m = re.search(r"v?(\d+)\.(\d+)(?:\.(\d+))?", text or "")
    if not m:
        return None
    return (int(m.group(1)), int(m.group(2)), int(m.group(3) or 0))


def probe_version(version_text=None, env=None):
    """Fork version + board layout. Env override HERMES_VERSION wins
    (rehearsal/rollback), then caller-supplied `hermes --version` text,
    else the current production assumption: Hermes 1.0 multi-board
    (cutover Dec 11-12, 2026; default flipped Dec 12 P5)."""
    env = os.environ if env is None else env
    v = parse_version(env.get("HERMES_VERSION", "")) or parse_version(version_text)
    if v is None:
        v = (1, 0, 0)
    return {"version": v, "major": v[0], "multi_board": v[0] >= 1}


def _major(version):
    """Major version from a probe dict, version string ('1.0.0',
    'hermes v1.0.0+7'), version tuple, or bare int. None probes."""
    if version is None:
        return probe_version()["major"]
    if isinstance(version, dict):
        return version["major"]
    if isinstance(version, int):
        return version
    if isinstance(version, (tuple, list)):
        return int(version[0])
    parsed = parse_version(str(version))
    if parsed is None:
        raise ValueError("unparseable version %r" % (version,))
    return parsed[0]


def board_db_path(slug=DEFAULT_BOARD, root=DEFAULT_ROOT, version=None):
    """v0.17 and 1.0 default board: <root>/kanban.db (back-compat by
    design). 1.0 named boards: <root>/kanban/boards/<slug>/kanban.db.
    A named slug on v0.17 raises — silently reading the default board
    for a program board would corrupt counts. `version` accepts the
    probe_version() dict, a version string, tuple, or bare major int."""
    slug = slug or DEFAULT_BOARD
    if slug == DEFAULT_BOARD:
        return os.path.join(root, "kanban.db")
    major = _major(version)
    if major < 1:
        raise ValueError(
            "board %r needs Hermes 1.0; v0.17 has only the default board" % slug)
    return os.path.join(root, "kanban", "boards", slug, "kanban.db")


def board_cli_args(slug=DEFAULT_BOARD, version=None):
    """CLI routing args. v0.17: none (flag does not exist; passing it
    would break creation). 1.0: explicit --board always, so authoring
    never depends on the switched-board default."""
    major = _major(version)
    if major < 1:
        if slug and slug != DEFAULT_BOARD:
            raise ValueError("board %r needs Hermes 1.0" % slug)
        return []
    return ["--board", slug or DEFAULT_BOARD]


def block_cli_args(task_id, slug=DEFAULT_BOARD, version=None):
    """Block-as-record always via `kanban block` so the sticky blocked
    event exists on both versions (plan §2/§7). 1.0 --board is a
    `kanban` group flag BEFORE the subcommand (verified Dec 12 P5:
    `hermes kanban --board <slug> create|block ...`)."""
    return ["kanban"] + board_cli_args(slug, version) + ["block", task_id]


def classify_status(status):
    """-> 'actionable' | 'known' | 'parked'. Unknown statuses park."""
    s = (status or "").strip().lower()
    if s in ACTIONABLE_STATUSES:
        return "actionable"
    if s in KNOWN_STATUSES:
        return "known"
    return "parked"


def classify_event_kind(kind):
    """-> 'significant' | 'known' | 'unknown'. Unknown kinds pass
    through (log + watermark advance), never error, never wake."""
    k = (kind or "").strip().lower()
    if k in SIGNIFICANT_KINDS:
        return "significant"
    if k in KNOWN_KINDS:
        return "known"
    return "unknown"


def resolve_failure_limit(config=None, default=2):
    """One resolution order so machinery and dispatcher agree:
    explicit kanban.failure_limit in config, else the 1.0 packaged
    default. Mirrors the §2 carried patch."""
    cfg = (config or {}).get("kanban", {}) if isinstance(config, dict) else {}
    v = cfg.get("failure_limit")
    if isinstance(v, int) and v >= 1:
        return v
    return default


def event_board(payload):
    """Board slug from a push payload; old payloads default (§8)."""
    if isinstance(payload, dict):
        slug = payload.get("board")
        if isinstance(slug, str) and slug:
            return slug
    return DEFAULT_BOARD
