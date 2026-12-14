Title: ops- Research the failure modes of the nightly export

Goal: Research why the nightly export fails on weekends and name the failure modes.

Deliverable: ~/workspace/fixture-v2/d-bad.md
Verifier: python3 ~/workspace/fixture-v2/verify_d.py --expect-rows 5
The verifier above is the mechanical verifier for this task.

Human-equivalent estimate: ~30 min
Expected turns: 10

Cap: 120 minutes (--max-runtime 7200).

DELIVERABLE-FIRST: your first action creates the deliverable file at the path above with its full skeleton, before anything else.
REPORT-BEFORE-TIMEOUT: by 80% of the cap (96 minutes in), the deliverable is in its final state for this attempt and a summary comment is posted, finished or not.
Checkpointing: post a checkpoint comment at 50% of the cap.

Acceptance criteria:
- The deliverable file exists at ~/workspace/fixture-v2/d-bad.md with 5 rows
- The verifier command exits 0 against the produced file
- A summary comment is posted on this task naming the row count
