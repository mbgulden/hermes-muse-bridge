#!/usr/bin/env python3
"""Body/verifier pairing gate (gap fix 3, <task-id>).

Cross-checks a kanban task body against the named verifier's declared
required outputs: every artifact the verifier will demand must be asked for
in the body. Mismatch fails authoring.

Usage:
  check-body-verifier.py --body <body-file> [--verifier <path-or-command>]

With no --verifier, the `Verifier:` line is read from the body (the same
line check-task-size.py gates on). The verifier script path is the first
`.py` token of that line. Requirements come from the verifier itself
(`<verifier> --requirements` JSON); a verifier that declares none is NOT
gated — the gate prints SKIP and exits 0. The gate reads declarations; it
never edits a body or a verifier to force agreement.

Marker matching is case-insensitive substring on the body with the
`Verifier:` line removed (the invocation names paths/sections but is not an
instruction to the worker). A requirement passes only when ALL its markers
appear. This catches omissions, not lip service: a body can mention a phrase
without requiring the artifact — the gate is a floor, not a proof.

Exit 0: PASS (or SKIP — no named verifier / no declared requirements).
Exit 1: FAIL — lists each missing requirement with its missing markers.
Exit 2: usage error.
"""
import argparse
import json
import os
import re
import subprocess
import sys

# Optional: a helper that runs a command on the worker box over SSH
# (BOX_SSH_HELPER), used only for verifier paths under BOX_PATH_PREFIX
# (e.g. the box work dir). Unset prefix = local verifiers only.
MWH = os.path.expanduser(os.environ.get("BOX_SSH_HELPER", "~/workspace/bin/mwh.sh"))
BOX_PATH_PREFIX = os.environ.get("BOX_PATH_PREFIX", "")


def find_verifier_path(verifier_value):
    """First .py token of a Verifier: value (handles `python3 /path/x.py ...`)."""
    for tok in re.split(r"\s+", verifier_value.strip()):
        tok = tok.strip("\"'")
        if tok.endswith(".py"):
            return tok
    return None


def fetch_requirements(verifier_path):
    """Run <verifier> --requirements and return the parsed JSON, or None."""
    if os.path.exists(verifier_path):
        cmd = ["python3", verifier_path, "--requirements"]
        try:
            out = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        except Exception as e:
            print(f"SKIP: could not run {verifier_path} --requirements: {e}")
            return None
        raw = out.stdout
    elif BOX_PATH_PREFIX and verifier_path.startswith(BOX_PATH_PREFIX) and os.path.exists(MWH):
        cmd = [MWH, f"python3 {verifier_path} --requirements"]
        try:
            out = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        except Exception as e:
            print(f"SKIP: could not run {verifier_path} --requirements via box helper: {e}")
            return None
        raw = out.stdout
    else:
        print(f"SKIP: verifier not found locally or on the box: {verifier_path}")
        return None
    start = raw.find("{")
    if start < 0:
        print(f"SKIP: verifier {verifier_path} printed no JSON for --requirements")
        return None
    try:
        return json.loads(raw[start:])
    except json.JSONDecodeError as e:
        print(f"SKIP: verifier {verifier_path} --requirements is not JSON: {e}")
        return None


def body_without_verifier_line(text):
    lines = []
    for ln in text.splitlines():
        stripped = ln.strip().lower()
        # drop the Verifier: line in any bullet/numbered form
        core = re.sub(r"^[-*\d. ]+", "", stripped)
        if core.startswith("verifier:"):
            continue
        lines.append(ln)
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--body", required=True, help="task body file to check")
    ap.add_argument("--verifier", default=None,
                    help="verifier path/command (default: read the Verifier: line)")
    args = ap.parse_args()

    with open(args.body, encoding="utf-8", errors="replace") as f:
        body = f.read()

    verifier_value = args.verifier
    if not verifier_value:
        m = re.search(r"^\s*verifier\s*:\s*(.+)$", body, re.M | re.I)
        if not m:
            print("SKIP: body names no verifier (no `Verifier:` line) — nothing to pair")
            return 0
        verifier_value = m.group(1).strip()

    verifier_path = find_verifier_path(verifier_value)
    if not verifier_path:
        print(f"SKIP: Verifier: line names no .py script to read requirements from: "
              f"{verifier_value[:120]!r}")
        return 0

    reqs_doc = fetch_requirements(verifier_path)
    if reqs_doc is None:
        return 0
    reqs = reqs_doc.get("requirements") or []
    if not reqs:
        print(f"SKIP: verifier {verifier_path} declares no requirements")
        return 0

    scanned = body_without_verifier_line(body)
    low = scanned.lower()
    missing = []
    for req in reqs:
        markers = req.get("body_markers") or []
        absent = [mk for mk in markers if mk.lower() not in low]
        if absent:
            missing.append((req, absent))

    sha = reqs_doc.get("sha256", "?")[:12]
    if missing:
        print(f"FAIL: body does not ask for {len(missing)} of {len(reqs)} "
              f"requirement(s) the verifier {verifier_path} (sha {sha}) demands:")
        for req, absent in missing:
            print(f"  - {req['id']}: {req.get('description', '')}")
            print(f"    missing from body: {absent}")
        print("Fix the body to ask for each missing artifact, then re-run this gate.")
        return 1
    print(f"PASS: body asks for all {len(reqs)} requirement(s) declared by "
          f"{verifier_path} (sha {sha})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
