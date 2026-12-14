#!/usr/bin/env python3
"""Fixture verifier for the body/verifier pairing gate.

Declares (via --requirements) the outputs a doc-from-code task body must
ask for, so fixtures/run-pair-fixtures.py is self-contained: the
historical body never asks for the verification-table format and FAILs
the pairing gate; the fixed and agreeing bodies ask for it and PASS.

Normal mode checks a produced doc carries the table header/separator:
  pair-verifier.py --doc <doc.md> [--source <script.py>] [--sections a,b]
"""
import argparse, hashlib, json, pathlib, sys

REQUIREMENTS = [
    {"id": "verification-table",
     "description": "body asks for a verification table mapping claims to source lines",
     "body_markers": ["verification table"]},
    {"id": "verification-table-format",
     "description": "body names the exact verification-table header and separator rows",
     "body_markers": ["| Fact | Document Line | Source Line |",
                      "| :--- | :--- | :--- |"]},
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--requirements", action="store_true")
    ap.add_argument("--doc")
    ap.add_argument("--source")
    ap.add_argument("--sections")
    a = ap.parse_args()
    if a.requirements:
        sha = hashlib.sha256(pathlib.Path(__file__).read_bytes()).hexdigest()
        print(json.dumps({"sha256": sha, "requirements": REQUIREMENTS}))
        return 0
    if not a.doc:
        print("usage: pair-verifier.py --doc <doc.md> | --requirements")
        return 2
    text = pathlib.Path(a.doc).read_text(encoding="utf-8", errors="replace")
    missing = [m for req in REQUIREMENTS for m in req["body_markers"]
               if m.lower() not in text.lower()]
    if a.sections:
        missing += [f"## {s}" for s in a.sections.split(",")
                    if f"## {s}".lower() not in text.lower()]
    if missing:
        print(f"FAIL: doc is missing {missing}")
        return 1
    print("PASS: Verification successful")
    return 0


if __name__ == "__main__":
    sys.exit(main())
