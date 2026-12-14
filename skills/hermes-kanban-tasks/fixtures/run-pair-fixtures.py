#!/usr/bin/env python3
"""Both-ways fixtures for the body/verifier pairing gate (gap fix 3).

Runs check-body-verifier.py against three bodies and asserts the outcomes
the task requires:
  1. pair-historical-body.txt (the original body shape) -> FAIL,
     naming the missing verification-table-format requirement.
  2. pair-fixed-body.txt (same body + the three asks) -> PASS.
  3. pair-agreeing-body.txt (a body that already asks for everything its verifier demands) -> PASS untouched.

Usage: python3 fixtures/run-pair-fixtures.py
Exit 0 only when all three assertions hold.
"""
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
GATE = HERE.parent / "check-body-verifier.py"

CASES = [
    ("pair-historical-body.txt", 1, "verification-table-format"),
    ("pair-fixed-body.txt", 0, None),
    ("pair-agreeing-body.txt", 0, None),
]


def main():
    failures = []
    for name, want_exit, must_name in CASES:
        body = HERE / name
        proc = subprocess.run(
            [sys.executable, str(GATE), "--body", str(body)],
            capture_output=True, text=True, timeout=180)
        out = proc.stdout + proc.stderr
        print(f"--- {name} (want exit {want_exit}, got {proc.returncode})")
        print(out.rstrip())
        if proc.returncode != want_exit:
            failures.append(f"{name}: exit {proc.returncode}, want {want_exit}")
        elif must_name and must_name not in out:
            failures.append(f"{name}: exit ok but did not name {must_name}")
        print()
    if failures:
        print("FIXTURES FAILED:")
        for f in failures:
            print(f"  - {f}")
        return 1
    print("FIXTURES PASS: historical FAILs naming the table; fixed + agreeing PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
