#!/usr/bin/env python3
"""Task-size checker — the mechanical gate behind the sizing standard.

Origin: Oct 25, 2026. Three Wave 1 verify-skill generation tasks were authored
as single shots (control CLI + feature map + SKILL.md + drive + commit in one
2h task). All three died at the cap twice with no report filed — while the
sizing standard and calibration data already on file said tasks that size land
at 35–46% first-attempt. The standard existed as prose; nothing checked it at
authoring time. This script is the check. the reviewer runs it on every task body
before `hermes kanban create`; a FAIL means decompose first, no exceptions
without the operator's explicit override recorded in the task body.

Usage: check-task-size.py <body-file> [--cap-minutes N] [--title "..."] [--json]
Exit 0 = size OK (warnings allowed); 1 = oversized / malformed.

Family-title gate (added Nov 3, 2026 — the operator's decision): every fleet
task title carries its cost-accounting family as a prefix, so the weekly
report classifies it instead of dropping it into `unclassified`. The checker
takes the title from --title, or from a `Title:` first line in the body.
No title, or a title with no registered prefix, FAILs. The registry below
mirrors the canonical table in AGGREGATION.md §1 / ECONOMICS.md §3
(the cost-accounting registry on the box) — keep the two in sync; S1 of the
decomposition plan landed the same list box-side.

Thresholds updated to TASK-STANDARD v2 (Nov 7, 2026; canonical text in
~/workspace/procedures/TASK-STANDARD.md §2/§5): buckets S ≤5 / M 5–15
human-equivalent minutes; no L bucket — anything over 15 splits before
authoring; the 15–30 band is an absolute ceiling allowed only with a named
mechanical verifier + checkpointing; acceptance criteria 3–5, hard
max 7; task text ≤1,000 words (warn-level proxy — the checker sees the
whole body, the standard counts goal+steps+criteria only).

Nov 9, 2026 — kanban audit decisions (approved by the operator), superseding
the v2 cap rules:
- Decision 1: the runtime cap floor is 2h EVERYWHERE. Any stated cap under
  120 minutes FAILs; the v2 "cap = 3x estimate / 90m maximum" rules are
  retired (measured: 40–45m caps completed 11%, 1h caps 8–9% for
  fleet profiles; the 2h floor roughly triples completion).
- Decision 3: estimates carry a x3 fleet adjustment (median measured
  overrun 3.28x). The checker prints the adjusted figure and FAILs a
  stated cap below it.
- Decision 4: audit-routing keyword gate. With --assignee naming a fleet
  profile (the fleet profiles), an audit-type body (audit / baseline /
  independent verification / verification drive / fact-check /
  cross-check) FAILs — checking work is assigned to `muse` (Nov 4 rule).
  Building a verification SKILL is build work and is exempt, as is any
  body carrying the operator's explicit override.

Verifier-first authoring gate (Nov 15, 2026 — the operator's approval of the
agent-checkpoint arming/activation plan, item 4): three more HARD checks.
The Nov 15 cross-link run burned its full 2h cap and landed nothing; the
paper standards (deliverable location, named verification, the §5 timed
clauses) existed but nothing enforced them at authoring time. Now:
- (a) a deliverable path must be present — a concrete file path the
  deliverable lands at, named as the deliverable (`Deliverable:` line,
  a save-to/lands-at cue line, or a path on any line except the
  `Verifier:` line; the verifier's own path is not the deliverable).
- (b) a named verifier must be present, on an explicit `Verifier:` line:
  `Verifier: <file path or command the reviewer runs to check the
  deliverable>`. Prose like "the reviewer will check it" does not count — the
  line must name a runnable path or command.
- (c) on timed tasks (a cap stated in the body, or --cap-minutes
  passed), both standing clauses must be present: DELIVERABLE-FIRST
  and REPORT-BEFORE-TIMEOUT (Oct 21, 2026 hard rules).
Fixtures + runner: fixtures/ beside this script (run-fixtures.py).

Task Shape v2 (Nov 27, 2026 — the operator approved; plan C1, the Task Shape v2 plan):
seven new gates (a)–(g) land here. Newly-required elements are WARN-first in
v2.0 and become FAIL after one improvement-loop window — --strict applies the
post-window behavior now (the v2 fixture suite runs --strict for those
fixtures to prove the FAIL half of each gate). Rationale recorded in
the checker-v2 test report: the three Task Shape v2
program bodies (checker-v2, template-v2, horizon-measurement) were authored
hours before v2 and carry commit-ACs without git-state verifiers plus no
expected-turns lines; WARN-first keeps them PASSing while the gates fire and
are recorded. Gate (a)'s read-back lives in the create path; this file holds
the helper + a --check-stored-cap CLI mode for it.
"""
import argparse, json, os, re, sqlite3, sys
from pathlib import Path

ARTIFACTS = {
    "control CLI / script": r"control[- ]\w+\.(py|mjs)|control CLI",
    "feature map": r"feature map|features/",
    "SKILL.md / skill doc": r"SKILL\.md",
    "evidence set": r"evidence/",
    "commit / push": r"\bcommit\b|\bpush\b",
    "research / audit report": r"research report|audit report|REPORT\.md",
    "test suite": r"test suite|tests/",
}
CHAIN_MARKERS = r"piece [abc][12]?\b|one piece|this task is one|chained (task|piece)|decomposed"
SUBPIECE_MARKERS = r"piece a[12]\b|build[- ]only|proof[- ]only|sub[- ]piece"
FAMILY_PREFIXES = ("verify", "port", "gardener", "skillforge", "ops")
# Fleet profile names are deployment-specific: set FLEET_ASSIGNEES to a
# comma-separated list of your worker profile names.
FLEET_ASSIGNEES = tuple(s.strip().lower() for s in
                        os.environ.get("FLEET_ASSIGNEES",
                                       "worker-1,worker-2,worker-3,worker-4").split(",")
                        if s.strip())
# Free-tier assignees the audit/judgment gate also binds (gate (f)).
FREE_TIER_ASSIGNEES = tuple(s.strip().lower() for s in
                            os.environ.get("FREE_TIER_ASSIGNEES", "gemini").split(",")
                            if s.strip())
AUDIT_PATTERNS = {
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
# Judgment patterns (Nov 22, 2026 — the operator's go after the board-wide
# routing sweep pulled 18 audit/research tasks back to muse, and the stats
# pull showed fleet audit-type tasks at 65% any-failed-run vs 5% on muse):
# these name work whose DELIVERABLE is a judgment — research, a census, a
# spec, a plan, a diagnosis. The 'Work type: build' and skill-build hatches
# do NOT save them for a fleet/free-tier assignee; only the operator's recorded
# override passes them. The soft AUDIT_PATTERNS above keep the hatches,
# because a declared build may legitimately carry words like "verify".
JUDGMENT_PATTERNS = {
    "research": r"\bresearch\b",
    "census": r"\bcensus\b",
    "diagnosis": r"\bdiagnos\w*\b",
    "survey": r"\bsurvey\b",
    "blueprint": r"\bblueprint\b",
    "spec task": r"^spec\b|\bspec the\b|\bspec for\b",
    "plan task": r"^plan (the|a|for)\b|\bplan only\b",
}
CAP_FLOOR_MINUTES = 120
ESTIMATE_MULTIPLIER = 3  # retired by gate (d) — kept for reference; the
# live factor is PER_CLASS_FACTORS[class] below.

# --- Task Shape v2 gates (a)–(g), Nov 27 2026 ---
# (d) Per-class estimate factors (evidence §3: median overrun build 3.71x,
# research 4.14x, overall 3.70x; H-2026-03). Class from family prefix first,
# then title keywords.
PER_CLASS_FACTORS = {"build": 3.7, "research": 4.1, "default": 3.7}
BUILD_FAMILIES = ("port", "skillforge", "verify")
RESEARCH_KEYWORDS = r"\b(research|audit|census|diagnos\w*|survey|blueprint|measure\w*|classif\w*)\b"
BUILD_KEYWORDS = r"\b(build|implement|patch|create|author|generate)\b"
# (c) Turn-budget feasibility. Latency anchor is MEASURED: the first REPL turn
# on the shared 27B takes ~201s (<task-id>, evidence §4 ex. 4). Applied
# conservatively to every profile until the horizon measurement (Task C)
# supplies per-profile medians — later turns run faster than the first, so
# this overestimates and only catches gross impossibility.
TURN_LATENCY_SECONDS = 201
TURN_BUDGET = 90
TURN_SOFT_CAP = 60
# (g) Aspiration words — the list SKILL.md §3 names as bad criteria, plus
# close kin. A criterion carrying one FAILs unless it also carries a
# measurable assertion (number, %, path, command, count).
ASPIRATION_WORDS = ("comprehensive", "professional", "thorough", "appropriate",
                    "good quality", "high quality", "robust", "polished",
                    "seamless", "elegant", "detailed", "extensive")
MEASURABLE_RE = r"\d|%|exit 0|zero|grep|count|rows?|hash|rev-parse|command|path|all \d"
# (b) Verifier-quality patterns.
GIT_STATE_RE = r"rev-parse|git (log|show|status|branch|diff)|gh (pr|repo)"
BARE_EXISTENCE_RE = (r"^\s*(test\s+-[fe]\b|\[\s+-[fe]\b|ls\s+|cat\s+\S+\s*$"
                     r"|grep\s+-q\b|grep\s+[\"'][^\"']+[\"']\s+\S+\s*$)")
ASSERTION_RE = r"assert|diff\b|jq\b|grep -c|--expect|==|-eq\b|count|wc -l|sha256sum|md5sum|rev-parse|exit 0"
DELIVERABLE_SHAPED_RE = r"(?:~|/)[\w./-]+\.(?:md|txt|json|csv)\b"
# (f) Free-tier confidential-content keywords (gemini no-confidential rule).
CONFIDENTIAL_RE = (r"password|secret|api[-_ ]?key|token|credential|private key"
                   r"|\bPII\b|personal data|birth date|date of birth")
# (e) Durable deliverable roots (plan C1) — /tmp and task-workspace/scratch
# paths FAIL; a bare filename (no root) FAILs as undurable.
# Extra durable roots (e.g. a worker box work dir) via DURABLE_ROOTS,
# colon-separated, in addition to ~/workspace/.
DURABLE_ROOTS = ("~/workspace/",) + tuple(
    r for r in os.environ.get("DURABLE_ROOTS", "").split(":") if r)
NON_DURABLE_RE = r"^/tmp/|/scratch/|/workspaces/t_"
STRICT_MODE = False  # --strict flips WARN-first gates to FAIL (post-window)


def warn_first(msg):
    """A newly-required v2 element: WARN in v2.0, FAIL under --strict."""
    return ("WARN" if not STRICT_MODE else "FAIL", msg)


# --- P2 cost gate (Dec 9, 2026 — task <task-id>; plan P2) ---
# Predicts a task's turn cost from its shape using the banked cost table
# (cost-table.json beside this script, generated from kanban.db history
# by build-cost-table.py). FAIL when the predicted p75 reaches the
# turn budget (90); WARN in the 60-89 band. Additive: it never changes
# any other check's outcome, and a missing/unreadable table degrades to
# WARN (the gate cannot predict) rather than blocking authoring.
# What the data supports (REPORT.md, cost-gate): setup-class p75 plus a
# per-family slope for suite runs. Estimate minutes (r=0.24), step count
# (r=-0.08) and artifact count (r=-0.13) do not predict turns and do not
# enter the model. Turn-count semantics across endpoints are unverified
# (horizon §5a caveat) — the table is pooled, not per-profile.
TURN_BUDGET = 90
COST_WARN_BAND = 60
COST_TABLE_NAME = "cost-table.json"
COST_SETUP = [
    ("pr-fix", [r"one-line", r"one line (only|fix|change)", r"exactly one line",
                r"diff .{0,20}exactly"]),
    ("serves-a-model", [r"serve (the )?base", r"serve .{0,30}adapter",
                        r"\bvllm serve\b", r"serve with --",
                        r"restore .{0,25}serving", r"serving state",
                        r"serve .{0,20}on \w+'s pair"]),
    ("runs-a-suite", [r"run the (full )?suite", r"\bpytest\b",
                      r"eval(uation)? baseline", r"run .{0,20}suite",
                      r"run all (the )?tests"]),
    ("data-transform", [r"\bmigrat\w+ .{0,30}(record|task|data|dataset)",
                        r"transform .{0,20}(data|dataset|csv)",
                        r"assemble the .{0,20}(dataset|manifest)",
                        r"build the .{0,20}dataset"]),
    ("page-edit", [r"edit (the )?page", r"\bhref\b",
                   r"mirror .{0,20}(page|link|\bfix|edit)",
                   r"\bfix (the )?(broken )?link"]),
    ("doc", [r"write (the )?(report|doc|plan)",
             r"deliverable:\s*\S+\.(md|txt)\b"]),
]


def cost_gate_features(text):
    """Shape features for the P2 cost gate. Returns (matched classes in
    specificity order, family count, suite marker, serve marker)."""
    low = text.lower()
    matched = [name for name, pats in COST_SETUP
               if any(re.search(p, low) for p in pats)]
    fm = re.search(r"(\d+)\s*famil", low)
    fams = int(fm.group(1)) if fm else 1
    suite = "runs-a-suite" in matched
    serve = "serves-a-model" in matched
    return matched, fams, suite, serve


def cost_gate_predict(features, table):
    """Predicted p75 turns for the body. Returns (predicted, base_class,
    base_p75, notes). Base class = first matched class with n_completed
    >= 10; falls back to the pooled 'none' class with a note. The family
    slope applies only to suite runs across families."""
    matched, fams, suite, serve = features
    classes = table.get("classes", {})
    base_class, base_p75, notes = "none", None, []
    for name in matched:
        d = classes.get(name)
        if d and d.get("n_completed", 0) >= 10:
            base_class, base_p75 = name, d["p75_completed"]
            break
        if d:
            notes.append(f"class '{name}' thin (n_completed={d.get('n_completed')}) — skipped")
    if base_p75 is None:
        d = classes.get("none", {})
        base_p75 = d.get("p75_completed")
        notes.append("no matched class with enough history — pooled 'none' class used")
    if base_p75 is None:
        return None, base_class, None, notes + ["cost table has no usable p75"]
    predicted = base_p75
    slope = table.get("per_family_turns")
    if suite and fams > 1 and slope:
        predicted = base_p75 + slope * (fams - 1)
        notes.append(f"suite across {fams} families: +{slope}/family")
    return predicted, base_class, base_p75, notes


def cost_gate_recommendation(features):
    """The split the gate recommends when the prediction is over budget."""
    matched, fams, suite, serve = features
    if fams > 1:
        return (f"split per family ({fams} families → separate runs, "
                "at most 2 families each)")
    if serve and suite:
        return "separate the serve setup from the suite run (setup piece + run piece)"
    return "split into per-phase pieces (setup / run / report)"


def load_cost_table():
    """Load cost-table.json beside this script. Returns (table, error)."""
    path = Path(__file__).resolve().parent / COST_TABLE_NAME
    try:
        return json.loads(path.read_text()), None
    except Exception as e:  # noqa: BLE001 — degraded mode, never block authoring
        return None, f"{path}: {e}"


def estimate_class(title, text):
    """Gate (d): work class from family prefix first, then title keywords."""
    t = (title or "").strip().lower()
    fam = next((f for f in FAMILY_PREFIXES if t.startswith(f + "-") or t.startswith(f + " ")), None)
    if fam in BUILD_FAMILIES:
        return "build"
    if re.search(RESEARCH_KEYWORDS, t):
        return "research"
    if re.search(BUILD_KEYWORDS, t):
        return "build"
    return "default"


def verify_stored_cap(task_id, stated_seconds, db_path):
    """Gate (a): read the created row back and compare max_runtime_seconds
    against the cap the body states. Returns (level, message)."""
    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        row = con.execute("SELECT max_runtime_seconds FROM tasks WHERE id = ?",
                          (task_id,)).fetchone()
    finally:
        con.close()
    if row is None:
        return ("FAIL", f"stored-cap read-back: no task row for {task_id} in {db_path}")
    stored = row[0]
    if stored == stated_seconds:
        return ("OK", f"stored cap read-back: task {task_id} stores {stored}s = stated {stated_seconds}s")
    return ("FAIL", f"stored cap read-back: task {task_id} stores {stored}s but the body states {stated_seconds}s "
                    f"(<task-id> shape — bodies stated 2h, stored cap was 120s; runs died at ~122s)")


def parse_body_cap_seconds(low):
    """Cap in seconds as stated in the body, else None."""
    m = re.search(r"max[- ]runtime\s*:\s*(\d+)\s*(?:seconds?|s\b)", low)
    if m:
        return int(m.group(1))
    m = re.search(r"max-runtime\s+(\d+)", low)
    if m:
        return int(m.group(1))
    m = re.search(r"(\d+)\s*(?:h|hr|hours?)\s+cap\b", low)
    if m:
        return int(m.group(1)) * 3600
    m = re.search(r"(\d+)\s*(?:m|min|minutes)\s+cap\b", low)
    if m:
        return int(m.group(1)) * 60
    return None


def main():
    global STRICT_MODE
    ap = argparse.ArgumentParser(description="Validate a kanban task body against the sizing standard.")
    ap.add_argument("body", nargs="?", default=None)
    ap.add_argument("--cap-minutes", type=int, default=None)
    ap.add_argument("--title", default=None, help="task title to check for a registered family prefix")
    ap.add_argument("--assignee", default=None, help="profile the task will be assigned to (audit-routing gate, Nov 9 2026)")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--strict", action="store_true",
                    help="post-window enforcement: WARN-first v2 gates become FAIL")
    ap.add_argument("--check-stored-cap", default=None, metavar="TASK_ID:SECONDS",
                    help="gate (a): read the created task row back and verify its stored "
                         "max_runtime_seconds equals the stated cap (seconds)")
    ap.add_argument("--db-path",
                    default=os.path.expanduser(os.environ.get("KANBAN_DB", "~/.hermes/kanban.db")),
                    help="kanban DB for --check-stored-cap (read-only)")
    a = ap.parse_args()
    STRICT_MODE = a.strict
    if a.check_stored_cap is not None:
        try:
            tid, stated = a.check_stored_cap.rsplit(":", 1)
            stated = int(stated)
        except ValueError:
            print("usage: --check-stored-cap TASK_ID:SECONDS (seconds as an integer)")
            return 2
        level, msg = verify_stored_cap(tid, stated, a.db_path)
        print(f"# check-task-size --check-stored-cap {tid}:{stated}")
        print(f"[{level}] {msg}")
        print(f"\n{'PASS' if level != 'FAIL' else 'FAIL'}")
        return 1 if level == "FAIL" else 0
    if a.body is None:
        print("usage: check-task-size.py <body-file> [--cap-minutes N] [--title ...] [--assignee ...]")
        return 2
    text = Path(a.body).read_text()
    low = text.lower()
    results = []

    # Family-title gate (Nov 3, 2026): the title must start with a registered
    # family prefix (`verify-`, `port `, …) — that prefix is what the weekly
    # cost report classifies on. Untagged tasks fall into `unclassified`,
    # which is exactly the hiding place that decision abolishes.
    title = a.title
    if title is None:
        tm = re.search(r"^title:\s*(.+)$", text, re.M | re.I)
        title = tm.group(1).strip() if tm else None
    if title is None:
        results.append(("FAIL", "no task title supplied — pass --title \"<family>- ...\" or start the body with a 'Title:' line; every fleet task carries its family prefix (registered: " + ", ".join(FAMILY_PREFIXES) + ")"))
    else:
        t = title.strip().lower()
        fam = next((f for f in FAMILY_PREFIXES if t.startswith(f + "-") or t.startswith(f + " ")), None)
        if fam:
            results.append(("OK", f"family prefix '{fam}'"))
        else:
            results.append(("FAIL", f"title {title!r} has no registered family prefix — start it with one of: " + ", ".join(f + "-" for f in FAMILY_PREFIXES) + " (the prefix is the cost-report family tag; no tag, no dispatch)"))

    found = [name for name, pat in ARTIFACTS.items() if re.search(pat, low)]
    chained = re.search(CHAIN_MARKERS, low) is not None

    # Audit-routing gate (Nov 9, 2026 — kanban audit Decision 4; rule from
    # Nov 4): audit / verification-type work is assigned to `muse`
    # (reviewer-direct), never to the fleet profiles. The Nov 9 audit counted
    # 10 clear violations in 5 days (~12h burned on the citation baselines
    # alone). Building a verification SKILL is build work, not checking,
    # and stays fleet-shaped; the operator's explicit override recorded in the
    # body also passes (standing override convention).
    audit_hits = [name for name, pat in AUDIT_PATTERNS.items()
                  if re.search(pat, low) or (title and re.search(pat, title.lower()))]
    # Judgment patterns scan the task-defining lines only — title, the
    # Deliverable: line, and the Task: line. A build body may CITE research
    # in its context section without BEING research; the defining lines are
    # where the work type is actually stated.
    dlv_m = re.search(r"deliverable:\s*(.+)", low)
    task_m = re.search(r"^task:\s*(.+)", low, re.M)
    defining = " ".join(x for x in [(title or "").lower(),
                                    dlv_m.group(1) if dlv_m else "",
                                    task_m.group(1) if task_m else ""] if x)
    judgment_hits = [name for name, pat in JUDGMENT_PATTERNS.items()
                     if re.search(pat, defining)]
    assignee = (a.assignee or "").strip().lower() or None
    skill_build = re.search(r"skill\.md", low) and re.search(r"\b(build|create|generate|author|write)\b", low)
    declared_build = re.search(r"work type:\s*(build|code change)", low) is not None
    operator_override = "operator" in low and "override" in low
    routed = FLEET_ASSIGNEES + FREE_TIER_ASSIGNEES  # gate (f):
    # the audit/judgment FAIL extends to the free-tier assignees (evidence
    # §5.12 — they silently passed it before; they have the LEAST capacity
    # for judgment work).
    dlv = re.search(r"deliverable:\s*(.+)", low)
    artifact_deliverable = bool(dlv and re.search(r"\.(py|js|ts|mjs|sh)\b|pull request|\bpr\b|branch|commit", dlv.group(1)))
    if assignee is None:
        results.append(("FAIL", "no --assignee supplied — the audit-routing gate (Decision 4) cannot run without an assignee; pass --assignee on every authoring check (Nov 22, 2026: the old WARN became a hard FAIL after 65 audit-type tasks reached the fleet post-gate)"))
    elif assignee in routed and judgment_hits and operator_override:
        results.append(("WARN", f"judgment-deliverable task ({', '.join(judgment_hits)}) assigned to '{assignee}' under the operator's recorded override"))
    elif assignee in routed and judgment_hits and declared_build and artifact_deliverable:
        results.append(("OK", f"judgment-type words ({', '.join(judgment_hits)}) but the declared build's deliverable is an artifact (code/PR), not a judgment document — build work stays fleet-shaped"))
    elif assignee in routed and judgment_hits:
        results.append(("FAIL", f"judgment-deliverable task ({', '.join(judgment_hits)}) assigned to '{assignee}' — the deliverable is research/a census/a spec/a plan, not a changed system, so no build declaration applies; this work goes to `muse` (reviewer-direct) every time (Nov 4 rule; widened Nov 22, 2026 on the operator's go)"))
    elif assignee in routed and audit_hits and declared_build and not ("probe" in audit_hits and not artifact_deliverable):
        results.append(("OK", f"audit-type words ({', '.join(audit_hits)}) but the body declares 'Work type: build' — the deliverable is a changed system, not a judgment; build work stays fleet-shaped"))
    elif assignee in routed and audit_hits and skill_build:
        results.append(("OK", f"audit-type words ({', '.join(audit_hits)}) but the task BUILDS a verification skill — build work stays fleet-shaped"))
    elif assignee in routed and audit_hits and operator_override:
        results.append(("WARN", f"audit-type task ({', '.join(audit_hits)}) assigned to '{assignee}' under the operator's recorded override"))
    elif assignee in routed and audit_hits:
        results.append(("FAIL", f"audit-type task ({', '.join(audit_hits)}) assigned to '{assignee}' — audit/verification work goes to `muse` (reviewer-direct) every time (Nov 4 rule; audit Decision 4, Nov 9 2026)"))
    elif audit_hits or judgment_hits:
        results.append(("OK", f"audit/judgment-type task ({', '.join(audit_hits + judgment_hits)}) assigned to '{assignee}' — audit routing satisfied"))
    else:
        results.append(("OK", f"assignee '{assignee}' — no audit-type markers"))
    # Gate (f), second half: gemini's no-confidential-content rule as a
    # keyword WARN (free-tier prompts are not a place for secrets).
    if assignee == "gemini":
        conf = sorted(set(re.findall(CONFIDENTIAL_RE, low, re.I)))
        if conf:
            results.append(("WARN", f"gemini assignee + confidential-content keywords ({', '.join(conf)}) — free-tier rule: no secrets, credentials, tokens, or personal data in the body"))
    if len(found) >= 3 and not chained:
        results.append(("FAIL", f"multi-artifact task ({len(found)} deliverables: {', '.join(found)}) with no chain marker — decompose into chained single-artifact pieces (A/B/C shape) before creating"))
    elif len(found) >= 3 and chained:
        results.append(("OK", f"{len(found)} artifacts named but body declares itself one chained piece"))
    else:
        results.append(("OK", f"deliverable count {len(found)} ({', '.join(found) or 'none named'})"))

    # Build+proof bundle check (added Oct 25, 2026, evening): the original
    # chain rule defined piece A as "core artifact + its proof" and this
    # checker's chain-marker escape let it pass. Result: chain A went 0-for-3
    # on worker completions across the Wave 1 verify builds (engine A finished
    # reviewer-direct; the other two chains all timed out) — building a
    # program from scratch AND proving it live are two session-sized pieces.
    # A chained piece that both builds code and runs its proof must split.
    build_present = "control CLI / script" in found and re.search(r"\b(build|write|create|implement|author)\b", low)
    proof_present = "evidence set" in found or "doctor" in low or "adversarial" in low
    subpiece = re.search(SUBPIECE_MARKERS, low) is not None
    if build_present and proof_present and not subpiece:
        results.append(("FAIL", "build+proof bundled in one piece — building the artifact and proving it are separate pieces: split into A1 (build only: artifact exists + smoke check) and A2 (proof only: live run + adversarial + evidence)"))
    elif build_present and proof_present and subpiece:
        results.append(("OK", "build+proof named but body declares a build-only/proof-only sub-piece"))

    # Human-equivalent estimate (added Oct 25, 2026, evening — evidence
    # review): every body carries one; it is the x-axis of the fleet's own
    # success-vs-length curve. Bands updated to TASK-STANDARD v2 (Nov 7,
    # 2026): S ≤5 / M 5–15; there is no L bucket — over 15 splits before
    # authoring; 15–30 is an absolute ceiling allowed only when the body
    # names a mechanical verifier AND checkpointing (the ceiling exception).
    em = re.search(r"human[- ]equivalent[^.\n]{0,50}?(\d+)\s*(?:min|minute)", low)
    est = None
    est_factor = None
    est_class = None
    if not em:
        results.append(("FAIL", "no human-equivalent estimate — add a line like 'Human-equivalent estimate: ~15 min' (the fleet's own success-vs-length curve is fitted from these)"))
    else:
        est = int(em.group(1))
        # Gate (d): per-class estimate factor replaces the flat x3 (evidence
        # §3: build 3.71x, research 4.14x, overall 3.70x; H-2026-03).
        est_class = estimate_class(title, text)
        est_factor = PER_CLASS_FACTORS[est_class]
        ceiling_ok = re.search(r"mechanical verifier|external verifier", low) and "checkpoint" in low
        if est > 30:
            results.append(("FAIL", f"human-equivalent estimate {est} min — above the 30 min absolute ceiling (TASK-STANDARD v2 §2); decompose"))
        elif est > 15 and ceiling_ok:
            results.append(("WARN", f"human-equivalent estimate {est} min — ceiling-exception band (15–30); fleet-adjusted x{est_factor} ({est_class}) = {est_factor * est:.1f} min agent time; allowed only with the named mechanical verifier + checkpointing; split is preferred"))
        elif est > 15:
            results.append(("FAIL", f"human-equivalent estimate {est} min — v2 has no L bucket: anything over 15 human-minutes splits before authoring (the 15–30 ceiling exception requires a named mechanical verifier + checkpointing in the body)"))
        else:
            results.append(("OK", f"human-equivalent estimate {est} min (bucket {'S' if est <= 5 else 'M'}); fleet-adjusted x{est_factor} ({est_class}) = {est_factor * est:.1f} min agent time (gate (d): per-class factor, Nov 27 2026 — size and cap against the adjusted figure)"))

    # Regression command (same evidence pass): code-editing tasks name a
    # pass-to-pass regression command alongside the success command; the
    # reviewer re-runs both. Warning only — some scripts have no suite yet.
    edits_code = "control CLI / script" in found or "test suite" in found
    if edits_code and not re.search(r"regression|pass[- ]to[- ]pass", low):
        results.append(("WARN", "code task names no regression (pass-to-pass) command — add one beside the success command; criteria are pre-registered and not worker-editable"))

    m = re.search(r"acceptance criteria(.*?)(?:\n## |\Z)", text, re.S | re.I)
    crit = 0
    if m:
        crit = len(re.findall(r"^\s*(?:\d+\.|[-*])\s", m.group(1), re.M))
    if crit == 0:
        results.append(("FAIL", "no acceptance criteria found — 3–5 binary, machine-checkable criteria are required"))
    elif crit > 7:
        results.append(("FAIL", f"{crit} acceptance criteria — hard max is 7 (TASK-STANDARD v2 T2); this is more than one task"))
    elif crit > 5:
        results.append(("WARN", f"{crit} acceptance criteria — the standard is 3–5 (v2 hard max 7); trim toward 5"))
    elif crit < 3:
        results.append(("WARN", f"{crit} acceptance criteria — the standard is 3–5 binary criteria"))
    else:
        results.append(("OK", f"{crit} acceptance criteria"))

    # Gate (g): binary acceptance criteria. A criterion carrying an
    # aspiration word SKILL.md §3 names as a bad criterion FAILs unless it
    # also carries a measurable assertion (a number, a path, a command, a
    # count). "Comprehensive research" fails; "report lists all 42 items"
    # passes — the word is harmless next to a measurement.
    if m:
        ac_lines = [ln.strip("-* \t") for ln in m.group(1).splitlines()
                    if re.match(r"^\s*(?:\d+\.|[-*])\s", ln)]
        vague = []
        for ln in ac_lines:
            ll = ln.lower()
            hit = next((w for w in ASPIRATION_WORDS if w in ll), None)
            if hit and not re.search(MEASURABLE_RE, ll):
                vague.append(f"{hit!r} in: {ln[:90]}")
        if vague:
            results.append(("FAIL", "acceptance criteria use aspiration words without a measurable assertion (gate (g), SKILL.md §3 — write checkable statements): " + "; ".join(vague)))
        elif ac_lines:
            results.append(("OK", "acceptance criteria are binary (no aspiration words without a measurement)"))

    # Verifier-first authoring gate (Nov 15, 2026 — arming/activation
    # plan item 4, the operator's approval): three HARD checks. A task with no
    # landing path has no movement signal; a task with no named verifier
    # cannot be judged mechanically; a timed task without the two
    # standing clauses loses its findings when the run dies (Oct 21,
    # 2026 origin). All three FAIL, no override path.
    path_re = r"(?:~|\.)?/[\w.\-]+(?:/[\w.\-]+)*\.[A-Za-z0-9]{1,8}\b"
    file_re = r"\b[\w\-]+\.[A-Za-z0-9]{1,8}\b"
    deliverable_hit = None
    # Prefer the explicit `Deliverable:` line: the old any-line scan took the
    # FIRST path-looking line, so a plan/reference path cited in the Objective
    # (e.g. the Task Shape v2 plan) was misread as the
    # deliverable — P-03's wrong-path shape hiding inside the gate itself.
    dlv_line = re.search(r"^\s*deliverable\s*:\s*(.+)$", text, re.M | re.I)
    if dlv_line:
        pm = re.search(path_re, dlv_line.group(1))
        if pm:
            deliverable_hit = pm.group(0)
        else:
            fm = re.search(file_re, dlv_line.group(1))
            if fm:
                deliverable_hit = fm.group(0)
    if deliverable_hit is None:
        for line in text.splitlines():
            ll = line.lower().lstrip("-*0123456789. ")
            if ll.startswith("verifier:"):
                continue  # the verifier's own path is not the deliverable
            pm = re.search(path_re, line)
            if pm:
                deliverable_hit = pm.group(0)
                break
            if "deliverable" in ll or "save to" in ll or "lands at" in ll:
                fm = re.search(file_re, line)
                if fm:
                    deliverable_hit = fm.group(0)
                    break
    if deliverable_hit:
        results.append(("OK", f"deliverable path named: {deliverable_hit}"))
    else:
        results.append(("FAIL", "no deliverable path — name the concrete file path the deliverable lands at (a 'Deliverable: <path>' line); a task without a landing path has no movement signal and cannot be verified (verifier-first gate, Nov 15 2026)"))

    # Gate (e): durable deliverable path. /tmp and task-workspace/scratch
    # paths FAIL (evidence §5.6 — deliverables stranded in /tmp and scratch
    # workspaces); the path must sit under a durable root. A bare filename
    # has no root and FAILs as undurable.
    if deliverable_hit:
        rooted = any(deliverable_hit.startswith(r) or deliverable_hit.startswith(r.rstrip("/"))
                     for r in DURABLE_ROOTS)
        if re.search(NON_DURABLE_RE, deliverable_hit) or not rooted:
            results.append(("FAIL", f"deliverable path {deliverable_hit!r} is not durable (gate (e)) — put it under ~/workspace/ (or a DURABLE_ROOTS root); /tmp, task-workspace, and bare filenames are cleaned or unfindable (evidence §5.6)"))
        else:
            results.append(("OK", f"deliverable path is durable: {deliverable_hit}"))

    # (b) Named verifier: an explicit `Verifier:` line whose value is a
    # runnable file path or command. This is the one findable convention
    # the reviewer (and the kill rule's movement signal) rely on.
    vm = re.search(r"^\s*verifier\s*:\s*(.+)$", text, re.M | re.I)
    vval = None
    if not vm:
        results.append(("FAIL", "no named verifier — add a 'Verifier: <file path or command>' line naming what the reviewer runs to check the deliverable (verifier-first gate, Nov 15 2026)"))
    else:
        vval = vm.group(1).strip()
        if re.search(r"[\w.\-/]+\.[A-Za-z0-9]{1,8}\b", vval) or re.search(r"\b(python3?|pytest|bash|sh|grep|curl|node|hermes|jq|diff|md5sum|sha256sum)\b", vval):
            results.append(("OK", f"named verifier: {vval[:80]}"))
        else:
            results.append(("FAIL", f"Verifier: line names {vval!r} — not a runnable file path or command; name the script or command the reviewer runs (verifier-first gate, Nov 15 2026)"))

    # Gate (b): verifier quality, not just presence (SKILL.md §3d, P-01/02/03).
    if vval:
        # (i) Assert the completed state — reject a bare existence/substring
        # one-liner (test -f, ls, grep -q) with no assertion token. A named
        # script (.py/.sh) asserts by construction: its own checks encode it.
        is_script = bool(re.search(r"\.(py|sh|mjs)\b", vval))
        if not is_script and re.search(BARE_EXISTENCE_RE, vval) and not re.search(ASSERTION_RE, vval):
            results.append(("FAIL", f"verifier is a bare existence/substring check ({vval[:100]!r}) — it false-passes on skeletons (P-01: 3x in a week); assert the completed state (a check script, a count, a diff, --expect)"))
        elif not is_script and re.search(BARE_EXISTENCE_RE, vval):
            results.append(("OK", "verifier is a shell check carrying an assertion token"))
        # (ii) Check the exact deliverable path and filename (P-03: 18
        # wrong-path FAILs in one week). A verifier referencing a different
        # deliverable-shaped path FAILs; one referencing no path WARNs in
        # v2.0 (strict: FAIL). Paths named elsewhere in the body as secondary
        # artifacts (e.g. a worked example the verifier is meant to check)
        # are not wrong paths.
        if deliverable_hit:
            vpaths = re.findall(DELIVERABLE_SHAPED_RE, vval)
            dlv_base = deliverable_hit.rsplit("/", 1)[-1]
            body_wo_verifier = "\n".join(ln for ln in text.splitlines()
                                         if not ln.lower().lstrip("-*0123456789. ").startswith("verifier:"))
            wrong = [p for p in vpaths
                     if p.rsplit("/", 1)[-1] != dlv_base
                     and p.rsplit("/", 1)[-1] not in body_wo_verifier]
            if wrong:
                results.append(("FAIL", f"verifier checks {wrong[0]!r} but the deliverable is {deliverable_hit!r} — the verifier must check the exact deliverable path and filename (P-03)"))
            elif any(p.rsplit("/", 1)[-1] == dlv_base for p in vpaths):
                results.append(("OK", "verifier references the exact deliverable path"))
            else:
                level, msg = warn_first("verifier does not reference the deliverable path — it cannot catch a wrong-path write (P-03); name the deliverable in the verifier (WARN-first in v2.0, FAIL after one window)")
                results.append((level, msg))
        # (iii) A commit/PR acceptance criterion needs a git-state check in
        # the verifier (P-02: commit-as-AC was the unexecuted step 19x).
        ac_text = m.group(1) if m else ""
        if re.search(r"\bcommit\b|pull request|\bPR\b", ac_text):
            if re.search(GIT_STATE_RE, vval):
                results.append(("OK", "commit/PR acceptance criterion carries a git-state check in the verifier"))
            else:
                level, msg = warn_first("an acceptance criterion names a commit/PR but the verifier has no git-state check (rev-parse / git log / gh) — a file-exists check never satisfies a commit AC (P-02; WARN-first in v2.0, FAIL after one window)")
                results.append((level, msg))

    # (c) Timed tasks carry both standing clauses (Oct 21, 2026 hard
    # rules). A task is timed when --cap-minutes is passed or the body
    # states a cap.
    cap_in_body = re.search(r"--max-runtime|max_runtime|runtime cap|\bcap(?:ped)?\s+(?:at|of)\s*\d|\bcap:\s*\d|\d+\s*(?:h|hr|hours?|m|min|minutes|s|sec|seconds)\s+cap\b", low)
    if a.cap_minutes is not None or cap_in_body:
        missing_clauses = [name for name, pat in
                           (("DELIVERABLE-FIRST", r"deliverable[- ]first"),
                            ("REPORT-BEFORE-TIMEOUT", r"report[- ]before[- ]timeout"))
                           if not re.search(pat, low)]
        if missing_clauses:
            results.append(("FAIL", f"timed task is missing standing clause(s): {', '.join(missing_clauses)} — every timed body carries both clauses with the cap's numbers filled in (Oct 21 2026 hard rules; verifier-first gate, Nov 15 2026)"))
        else:
            results.append(("OK", "timed task carries both standing clauses (DELIVERABLE-FIRST + REPORT-BEFORE-TIMEOUT)"))
    else:
        results.append(("OK", "no cap stated (body or --cap-minutes) — standing-clause check not applied"))

    # Runtime cap (Nov 9, 2026 — kanban audit Decisions 1 + 3, superseding
    # the v2 cap rules): the floor is 2h everywhere — a stated cap under
    # 120 minutes FAILs (measured: 40–45m caps completed 11%, 1h caps
    # 8–9% for fleet profiles; the 2h floor roughly triples completion). A cap
    # must also cover the x3 fleet-adjusted estimate (Decision 3).
    if a.cap_minutes is not None:
        if a.cap_minutes < CAP_FLOOR_MINUTES and operator_override:
            results.append(("WARN", f"cap is {a.cap_minutes}m — below the 2h floor (120m), proceeding only under the operator's explicit override recorded in the task body (audit Decision 1 escape hatch, Nov 15 2026)"))
        elif a.cap_minutes < CAP_FLOOR_MINUTES:
            results.append(("FAIL", f"cap is {a.cap_minutes}m — below the 2h floor (120m) that binds every fleet task (audit Decision 1, Nov 9 2026); the only way below is the operator's explicit call recorded in the task body"))
        elif est is not None and a.cap_minutes < est_factor * est:
            results.append(("FAIL", f"cap {a.cap_minutes}m is below the fleet-adjusted estimate (x{est_factor} {est_class} of {est} min = {est_factor * est:.1f} min; gate (d), Nov 27 2026) — raise the cap or split the task"))
        else:
            results.append(("OK", f"cap {a.cap_minutes}m (2h floor met)"))

    # Gate (c): turn-budget feasibility (F2 — evidence §4 ex. 4, <task-id>:
    # a 120s budget against a ~201s first turn was arithmetically impossible
    # before it started). Expected turns x per-turn latency must fit the cap,
    # and expected turns must stay at or under 60 of the 90-turn budget.
    cap_seconds = (a.cap_minutes * 60 if a.cap_minutes is not None
                   else parse_body_cap_seconds(low))
    tm = re.search(r"expected turns?\s*[:=]?\s*(\d+)", low)
    if tm:
        turns = int(tm.group(1))
        latency = TURN_LATENCY_SECONDS  # measured anchor; Task C refines per profile
        if turns > TURN_SOFT_CAP:
            results.append(("FAIL", f"expected turns {turns} exceeds {TURN_SOFT_CAP} of the {TURN_BUDGET}-turn budget — split the task (gate (c))"))
        elif cap_seconds is not None and turns * latency > cap_seconds:
            results.append(("FAIL", f"turn-budget infeasible: {turns} expected turns x {latency}s/turn = {turns * latency}s exceeds the {cap_seconds}s cap (gate (c); <task-id> shape) — raise the cap or split the task"))
        elif cap_seconds is not None:
            results.append(("OK", f"turn budget feasible: {turns} expected turns x {latency}s/turn = {turns * latency}s within the {cap_seconds}s cap"))
        else:
            results.append(("OK", f"expected turns {turns} within the {TURN_SOFT_CAP}-turn soft cap (no cap stated to check the arithmetic against)"))
    else:
        level, msg = warn_first("no expected-turns line — state 'Expected turns: N' (effort budget) so the turn-budget arithmetic can run; the gate cannot catch F2 impossibility without it (WARN-first in v2.0, FAIL after one window)")
        results.append((level, msg))

    # Task-text length (v2 C2): goal + steps + criteria ≤1,000 words. The
    # checker sees the whole body, so this is a warn-level proxy only.
    words = len(text.split())
    if words > 1000:
        results.append(("WARN", f"body is {words} words — v2 caps task text (goal + steps + criteria) at 1,000 words; if the excess is quoted reference material it belongs in a file the task points to"))

    if "and also" in low:
        results.append(("WARN", "body joins work with 'and also' — the classic bundle tell; check it is not two deliverables"))

    # P2 cost gate (Dec 9, 2026 — task <task-id>): predict the turn cost
    # from the body's shape using the banked cost table; FAIL when the
    # predicted p75 reaches the turn budget, with the split named.
    # Additive: it advises splits, never rewrites bodies.
    table, table_err = load_cost_table()
    if table is None:
        results.append(("WARN", f"cost gate: cost table unreadable ({table_err}) — prediction unavailable; the gate cannot run (degraded mode)"))
    else:
        features = cost_gate_features(text)
        predicted, base_class, base_p75, notes = cost_gate_predict(features, table)
        if predicted is None:
            results.append(("WARN", "cost gate: no usable p75 in the cost table — " + "; ".join(notes)))
        else:
            rec = cost_gate_recommendation(features)
            detail = (f"predicted p75 {predicted:.0f} turns ({base_class} p75 {base_p75}"
                      + (f"; {'; '.join(notes)}" if notes else "") + ")")
            if predicted >= TURN_BUDGET:
                results.append(("FAIL", f"cost gate: {detail} reaches the {TURN_BUDGET}-turn budget — split first: {rec} (P2 cost gate; table {COST_TABLE_NAME})"))
            elif predicted >= COST_WARN_BAND:
                results.append(("WARN", f"cost gate: {detail} is near the {TURN_BUDGET}-turn budget — consider splitting: {rec}"))
            else:
                results.append(("OK", f"cost gate: {detail} within the {TURN_BUDGET}-turn budget"))

    fails = [r for r in results if r[0] == "FAIL"]
    if a.json:
        print(json.dumps({"body": a.body, "ok": not fails, "checks": [{"level": l, "msg": m} for l, m in results]}, indent=2))
    else:
        print(f"# check-task-size: {a.body}")
        for level, msg in results:
            print(f"[{level}] {msg}")
        print(f"\n{'PASS' if not fails else 'FAIL'} — decompose before creating" if fails else "\nPASS")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
