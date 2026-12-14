Title: ops- Nightly widget count export

Goal: Produce the nightly widget count table the pricing page refresh reads.

Deliverable: ~/workspace/fixture-v2/b3.md
Verifier: python3 ~/workspace/fixture-v2/verify_b3.py --file ~/workspace/fixture-v2/other-report.md

Human-equivalent estimate: ~10 min
Expected turns: 10

Cap: 120 minutes (--max-runtime 7200).

DELIVERABLE-FIRST: your first action creates the deliverable file at the path above with its full skeleton, before anything else.
REPORT-BEFORE-TIMEOUT: by 80% of the cap (96 minutes in), the deliverable is in its final state for this attempt and a summary comment is posted, finished or not.

Acceptance criteria:
- The deliverable file exists at ~/workspace/fixture-v2/b3.md with 42 rows
- The verifier command exits 0 against the produced file
- A summary comment is posted on this task naming the row count
