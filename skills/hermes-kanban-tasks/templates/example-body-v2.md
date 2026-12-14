Title: ops- Build the nightly widget-count export table

Objective: Produce the nightly widget-count table the pricing page refresh
reads, so the refresh stops failing on a missing file. One deliverable: the
table file at the path below, 42 rows, one per widget line.

Output format: a Markdown file with one row per widget line (42 rows),
columns: widget name, count, last-updated date. No other file changes.

Tools & sources: python3; the existing count script at
~/workspace/widget-counts/count_widgets.py; the v1 shape in
fixtures/pass-body.txt. Method: none — no playbook matches this build.

Boundaries: table only — do not edit the pricing page, do not change the
count script, do not invent widget lines. Counts come from the script's
output, never typed by hand. No sends, no deploys, no credentials.

Effort budget: Expected turns: 12. Expected tool calls: 8.
Human-equivalent estimate: ~10 min. Cap: 120 minutes (--max-runtime 7200).

INPUTS:
- ~/workspace/custom-skills/hermes-kanban-tasks/templates/body-v2.md: the v2
  template this body follows.
- ~/workspace/custom-skills/hermes-kanban-tasks/check-task-size.py: the
  authoring gate this body must pass.
- ~/workspace/custom-skills/hermes-kanban-tasks/fixtures/pass-body.txt: the
  v1 shape this replaces.
Do not re-derive: the table format — the v1 fixture names the columns and
row shape; read it instead of re-deriving the format from the site.

Write-cadence checkpoints:
- By turn 4: the deliverable skeleton exists at the path below with all
  section headings.
- By turn 8: the verifier has run once against the file and its output is
  quoted in the task comment.

ON-COMPLETE: none — a one-off nightly export; no successor task follows
from it.

CHARTER: none.

Deliverable: ~/workspace/widget-counts/widget-count-2026-11-27.md

Verifier: python3 ~/workspace/widget-counts/verify_widget_count.py --file ~/workspace/widget-counts/widget-count-2026-11-27.md --expect-rows 42

DELIVERABLE-FIRST (hard rule): Your FIRST action is to create the
deliverable file at ~/workspace/widget-counts/widget-count-2026-11-27.md
with its full skeleton — every section heading plus what is already known
— and save it. Then write each finding into the file as you find it. The
file is the report at every moment; if this run dies, the file is what
survives. Never hold findings in your head until the end.

REPORT-BEFORE-TIMEOUT (hard rule): This run is capped at 120 minutes.
Post a brief progress comment at the halfway point (1h into this attempt).
By 80% of the cap (1h36m into this attempt), the deliverable file must be
in its final state for this attempt AND a summary comment posted here —
whether you are finished or not. If not finished, the file's status line
says INCOMPLETE and states exactly what the next attempt must do first.
Use the remaining time only to extend the file. A run that hits the cap
with no report on file is a failed run, no matter how much work it did.

ACCEPTANCE CRITERIA:
- The deliverable file exists at ~/workspace/widget-counts/widget-count-2026-11-27.md with 42 rows, one per widget line
- The verifier command exits 0 against the produced file
- A summary comment is posted on this task naming the row count 42

FAIL_TO_PASS: the file exists with 42 rows; the verifier exits 0.
PASS_TO_PASS: the count script is unchanged; no file outside the
deliverable path is modified.
