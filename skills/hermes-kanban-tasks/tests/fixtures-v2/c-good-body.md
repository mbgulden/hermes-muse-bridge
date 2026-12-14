Title: ops- Agent-checkpoint B2 chat proof

Goal: Prove the B2 chat step works against the live checkpoint agent.

Deliverable: ~/workspace/fixture-v2/c-good.md
Verifier: python3 ~/workspace/fixture-v2/verify_c.py --expect-rows 1

Human-equivalent estimate: ~10 min
Expected turns: 1

Max runtime: 600 seconds (10m cap).

DELIVERABLE-FIRST: your first action creates the deliverable file at the path above with its full skeleton, before anything else.
REPORT-BEFORE-TIMEOUT: by 80% of the cap, the deliverable is in its final state for this attempt and a summary comment is posted, finished or not.

Acceptance criteria:
- The deliverable file exists at ~/workspace/fixture-v2/c-good.md with 1 row
- The verifier command exits 0 against the produced file
- A summary comment is posted on this task naming the row count
