#!/usr/bin/env python3
"""Fixture runner for checker v2 (Task Shape v2, C1 — Nov 27, 2026).

Runs check-task-size.py against each v2 fixture body and asserts the expected
exit code; for the failure fixtures it also asserts the failure output names
the gate. Gate (a) is exercised against synthetic kanban DBs (the stored-cap
read-back). The regression section runs the checker over the six
shape-20261127 bench bodies and asserts the three Task Shape v2 program
bodies (checker-v2, template-v2, horizon-measurement) still PASS; the other
three are recorded, and the ops-pile body is EXPECTED to fail gate (d) by 3
minutes (30 min research estimate x4.1 = 123 > 120 cap) — the gate working as
designed on a body authored the same night. The v1 fixture suite is re-run
as a subprocess and must stay green.

Usage: python3 tests/run-checker-v2-fixtures.py
Exit 0 = every expectation met.
"""
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
CHECKER = HERE.parent / "check-task-size.py"
FIX = HERE / "fixtures-v2"
# Optional local regression bodies (not shipped): set BENCH_BODIES_DIR to a
# directory holding the shape-20261127-*.md bodies; absent = section skipped.
import os
SHAPE_DIR = Path(os.environ["BENCH_BODIES_DIR"]) if os.environ.get("BENCH_BODIES_DIR") else None

# (fixture, extra args, expected exit, substrings the output must contain)
CASES = [
    # Gate (b)(i) P-01: bare existence/substring verifier.
    ("b1-bad-body.md", ["--cap-minutes", "120", "--assignee", "muse"], 1,
     ["bare existence"]),
    ("b1-good-body.md", ["--cap-minutes", "120", "--assignee", "muse"], 0,
     ["named verifier"]),
    # Gate (b)(iii) P-02: commit AC without a git-state verifier.
    # WARN-first in v2.0 (exit 0), FAIL under --strict.
    ("b2-bad-body.md", ["--cap-minutes", "120", "--assignee", "muse"], 0,
     ["no git-state check"]),
    ("b2-bad-body.md", ["--cap-minutes", "120", "--assignee", "muse", "--strict"], 1,
     ["no git-state check"]),
    ("b2-good-body.md", ["--cap-minutes", "120", "--assignee", "muse"], 0,
     ["git-state check in the verifier"]),
    # Gate (b)(ii) P-03: verifier checks the wrong path.
    ("b3-bad-body.md", ["--cap-minutes", "120", "--assignee", "muse"], 1,
     ["verifier checks", "other-report.md"]),
    ("b3-good-body.md", ["--cap-minutes", "120", "--assignee", "muse"], 0,
     ["exact deliverable path"]),
    # Gate (c): the short-cap shape — 120s budget vs a 201s first turn.
    ("c-bad-body.md", ["--assignee", "muse"], 1,
     ["turn-budget infeasible", "201s exceeds the 120s cap"]),
    ("c-good-body.md", ["--assignee", "muse"], 0,
     ["turn budget feasible"]),
    # Gate (d): research x4.1 vs the old flat x3.
    ("d-bad-body.md", ["--cap-minutes", "120", "--assignee", "muse"], 1,
     ["fleet-adjusted estimate", "123.0 min"]),
    ("d-good-body.md", ["--cap-minutes", "180", "--assignee", "muse"], 0,
     ["x4.1 (research)"]),
    # Gate (e): durable deliverable path.
    ("e-bad-body.md", ["--cap-minutes", "120", "--assignee", "muse"], 1,
     ["not durable"]),
    ("e-good-body.md", ["--cap-minutes", "120", "--assignee", "muse"], 0,
     ["deliverable path is durable"]),
    # Gate (f): free-tier routing + gemini confidential-content WARN.
    ("f-bad-body.md", ["--cap-minutes", "120", "--assignee", "gemini"], 1,
     ["audit-type task", "gemini"]),
    ("f-good-body.md", ["--cap-minutes", "120", "--assignee", "gemini"], 0,
     ["no audit-type markers"]),
    ("f-warn-body.md", ["--cap-minutes", "120", "--assignee", "gemini"], 0,
     ["confidential-content keywords"]),
    # Gate (g): aspiration words without a measurement.
    ("g-bad-body.md", ["--cap-minutes", "120", "--assignee", "muse"], 1,
     ["aspiration words", "comprehensive"]),
    ("g-good-body.md", ["--cap-minutes", "120", "--assignee", "muse"], 0,
     ["binary (no aspiration words"]),
]

# Gate (a): (db rows, task id, stated seconds, expected exit, needles)
STORED_CAP_CASES = [
    ([("t_example1", 120)], "t_example1", 7200, 1,
     ["stores 120s but the body states 7200s"]),
    ([("t_example1", 7200)], "t_example1", 7200, 0,
     ["stores 7200s = stated 7200s"]),
]

# Regression: (bench body, expected exit, needles). The three program bodies
# must PASS; ops-pile is the documented gate-(d) catch (see module docstring).
REGRESSION = [
    ("shape-20261127-checker-v2.md", 0, []),
    ("shape-20261127-template-v2.md", 0, []),
    ("shape-20261127-horizon-measurement.md", 0, []),
    ("shape-20261127-classifier-patch.md", 0, []),
    ("shape-20261127-spawn-diagnostic.md", 0, []),
    ("shape-20261127-ops-pile-audit.md", 1, ["fleet-adjusted estimate"]),
]


def run_checker(args):
    proc = subprocess.run([sys.executable, str(CHECKER), *args],
                          capture_output=True, text=True)
    return proc.returncode, proc.stdout + proc.stderr


def check(name, args, want_exit, needles):
    code, out = run_checker(args)
    problems = []
    if code != want_exit:
        problems.append(f"exit {code}, expected {want_exit}")
    for n in needles:
        if n not in out:
            problems.append(f"output does not name {n!r}")
    status = "PASS" if not problems else "FAIL"
    print(f"[{status}] {name}: exit={code} (expected {want_exit})"
          + ("" if not problems else " — " + "; ".join(problems)))
    if problems:
        print("  output was:\n" + "\n".join("    " + ln for ln in out.splitlines()))
    return not problems


def main():
    failures = 0
    total = 0
    for name, args, want_exit, needles in CASES:
        total += 1
        if not check(name, [str(FIX / name), *args], want_exit, needles):
            failures += 1
    for rows, tid, stated, want_exit, needles in STORED_CAP_CASES:
        total += 1
        with tempfile.TemporaryDirectory() as td:
            db = str(Path(td) / "kanban.db")
            con = sqlite3.connect(db)
            con.execute("CREATE TABLE tasks (id TEXT PRIMARY KEY, max_runtime_seconds INTEGER)")
            con.executemany("INSERT INTO tasks VALUES (?, ?)", rows)
            con.commit()
            con.close()
            label = f"stored-cap {tid} stored={rows[0][1]}s stated={stated}s"
            if not check(label, ["--check-stored-cap", f"{tid}:{stated}",
                                 "--db-path", db], want_exit, needles):
                failures += 1
    print("\n-- regression: shape-20261127 bench bodies --")
    if SHAPE_DIR is None or not SHAPE_DIR.is_dir():
        print("[SKIP] BENCH_BODIES_DIR not set/found — regression bodies are local-only")
        REGRESSION_CASES = []
    else:
        REGRESSION_CASES = REGRESSION
    for name, want_exit, needles in REGRESSION_CASES:
        total += 1
        path = SHAPE_DIR / name
        code, out = run_checker([str(path), "--cap-minutes", "120", "--assignee", "muse"])
        problems = []
        if code != want_exit:
            problems.append(f"exit {code}, expected {want_exit}")
        for n in needles:
            if n not in out:
                problems.append(f"output does not name {n!r}")
        warns = [ln for ln in out.splitlines() if ln.startswith("[WARN]")]
        fails = [ln for ln in out.splitlines() if ln.startswith("[FAIL]")]
        print(f"[{'PASS' if not problems else 'FAIL'}] {name}: exit={code} "
              f"(expected {want_exit}) — {len(warns)} WARN, {len(fails)} FAIL")
        for ln in warns + fails:
            print(f"    {ln}")
        if problems:
            failures += 1
            print("  full output:\n" + "\n".join("    " + ln for ln in out.splitlines()))
    print("\n-- v1 fixture suite (must stay green) --")
    total += 1
    proc = subprocess.run([sys.executable, str(HERE.parent / "fixtures" / "run-fixtures.py")],
                          capture_output=True, text=True)
    print(proc.stdout.strip())
    if proc.returncode != 0:
        failures += 1
        print("[FAIL] v1 fixture suite regressed")
    print(f"\n{'ALL FIXTURES OK' if not failures else f'{failures} FIXTURE(S) FAILED'} "
          f"({total - failures}/{total})")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
