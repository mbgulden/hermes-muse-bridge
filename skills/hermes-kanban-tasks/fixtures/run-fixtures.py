#!/usr/bin/env python3
"""Fixture runner for the verifier-first authoring gate (Nov 15, 2026).

Runs check-task-size.py (beside this skill) against each fixture body and
asserts the expected exit code; for the failure fixtures it also asserts
the failure output names the missing element. Exit 0 = every expectation
met. Usage: python3 fixtures/run-fixtures.py
"""
import subprocess, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
CHECKER = HERE.parent / "check-task-size.py"

# (fixture, extra args, expected exit, substrings the output must contain)
CASES = [
    ("pass-body.txt", ["--cap-minutes", "120", "--assignee", "muse"], 0,
     ["deliverable path named", "named verifier", "both standing clauses"]),
    ("fail-no-deliverable.txt", ["--cap-minutes", "120", "--assignee", "muse"], 1,
     ["no deliverable path"]),
    ("fail-no-verifier.txt", ["--cap-minutes", "120", "--assignee", "muse"], 1,
     ["no named verifier"]),
    ("fail-no-clauses.txt", ["--cap-minutes", "120", "--assignee", "muse"], 1,
     ["DELIVERABLE-FIRST", "REPORT-BEFORE-TIMEOUT"]),
    # The adversarial shape: fully compliant under the pre-Nov-15 checker
    # (it passed with exit 0), now FAILs on the missing Verifier: line.
    ("legacy-body-no-verifier.txt", ["--assignee", "muse"], 1,
     ["no named verifier"]),
]


def main():
    failures = 0
    for name, args, want_exit, needles in CASES:
        proc = subprocess.run(
            [sys.executable, str(CHECKER), str(HERE / name), *args],
            capture_output=True, text=True)
        out = proc.stdout + proc.stderr
        problems = []
        if proc.returncode != want_exit:
            problems.append(f"exit {proc.returncode}, expected {want_exit}")
        for n in needles:
            if n not in out:
                problems.append(f"output does not name {n!r}")
        status = "PASS" if not problems else "FAIL"
        if problems:
            failures += 1
        print(f"[{status}] {name}: exit={proc.returncode} (expected {want_exit})"
              + ("" if not problems else " — " + "; ".join(problems)))
    print(f"\n{'ALL FIXTURES OK' if not failures else f'{failures} FIXTURE(S) FAILED'} "
          f"({len(CASES) - failures}/{len(CASES)})")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
