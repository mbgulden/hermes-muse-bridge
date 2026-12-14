# Task body template v2 — Task Shape v2 (Nov 27, 2026)

Standard skeleton for every authored kanban task. All sections are required
unless marked optional. The authoring checker (`check-task-size.py`) enforces
the hard gates; a body that FAILs the checker is decomposed before creating,
no exceptions. Source: plan `the Task Shape v2 plan`
(components C2/C3); skill: `~/workspace/custom-skills/hermes-kanban-tasks/SKILL.md`.

```text
Title: <family>- <verb-first next concrete action>

Objective: <one paragraph: what this task produces and why it matters.
The worker reads this first; it is the goal, not the method.>

Output format: <exact shape of the deliverable — file type, path, sections,
counts. A report names its sections; a code change names the files and the
test command; a PR names the repo and branch.>

Tools & sources: <the tools, commands, and sources the worker must use —
named paths, commands, and accounts. Name the skill or playbook when one
applies (Method: line, SKILL.md §2).>

Boundaries: <what is out of scope — no-go areas, hard limits, things the
worker must NOT touch, change, send, or decide. Money, sends, deletions,
and credentials are the operator's call unless the body says otherwise. Never
run `git stash` / `git stash pop` / `git stash drop` in a shared clone —
commit on a branch or copy files out instead (rule:
SHARED-CLONE-STASH-POLICY.md in the repo; incident 2026-11-27 stash
f8d6f2b).>

Effort budget: Expected turns: <N> (≤60 of the 90-turn budget; N × 201s must
fit the cap). Expected tool calls: <M>. Human-equivalent estimate: ~<X> min
(≤15 for a standard task; 15–30 only in the ceiling-exception band with a
named mechanical verifier + checkpointing). Cap: <120+> minutes
(--max-runtime <seconds>; the stored cap must equal the cap the body states).

INPUTS: <artifacts that already exist, by path — the worker uses them, never
re-derives them. One per line with a one-line note on what each is.>
- <path>: <what it is>
- <path>: <what it is>
Do not re-derive: <any census, map, audit, or count a prior run already
produced — name it and its path; the worker reads it instead of redoing it.>
(If no prior artifact exists, write: INPUTS: none — this task creates the
first artifact. Missing INPUTS section = checker WARN in v2.0, FAIL after
one window.)

Write-cadence checkpoints: <the deliverable split into named evidence
artifacts, with the turn count by which each must exist on disk.>
- By turn <N>: <artifact path or section> exists on disk.
- By turn <N>: <artifact path or section> exists on disk.
(This replaces reliance on the DELIVERABLE-FIRST clause alone.)

ON-COMPLETE: <what this task's completion spawns — a named successor task
spec, a bench item, or a graph-node state change — or the explicit form:
ON-COMPLETE: none — <why>. Audit and research tasks must name the build
tasks their findings generate (the supply-generator pattern).>

CHARTER: <charter file> / node <id> — for tasks spawned under a weekly
charter; tasks not under a charter write: CHARTER: none.

Deliverable: <exact durable path — ~/workspace/... or a configured durable root (DURABLE_ROOTS)
— plus what lands there. /tmp, task-workspace, and bare filenames are not
durable and FAIL the authoring gate.>

Verifier: <runnable command or script path the reviewer runs to check the
deliverable, asserting the completed state (a count, a diff, --expect, an
exit code) and referencing the exact deliverable path. A bare existence or
substring check false-passes on skeletons and FAILs the gate. If any
acceptance criterion names a commit or PR, the verifier carries a git-state
check (rev-parse / git log / gh).>

DELIVERABLE-FIRST (hard rule): Your FIRST action is to create the
deliverable file at <PATH> with its full skeleton — every section heading
plus what is already known — and save it. Then write each finding into the
file as you find it. The file is the report at every moment; if this run
dies, the file is what survives. Never hold findings in your head until
the end.

REPORT-BEFORE-TIMEOUT (hard rule): This run is capped at <CAP>. Post a
brief progress comment at the halfway point (<H> into this attempt). By
80% of the cap (<X> into this attempt), the deliverable file must be in
its final state for this attempt AND a summary comment posted here —
whether you are finished or not. If not finished, the file's status line
says INCOMPLETE and states exactly what the next attempt must do first.
Use the remaining time only to extend the file. A run that hits the cap
with no report on file is a failed run, no matter how much work it did.

<RECORD-FIRST — include ONLY for migration/record templates, i.e. tasks
whose deliverable is a set of record files written alongside code
changes (the split-first migration shape is the standing example);
omit for every other shape:>
RECORD-FIRST (hard rule): Before you touch any call site, create ALL the
record files — migration.md, report.md, and write-history.json — stating
the planned write order (which sites, in which order). Then, immediately
after each site you migrate, append its write-history entry before moving
to the next site. No migration step may run while any record file is
missing. The record is written as the work happens, never reconstructed
at the end.

ACCEPTANCE CRITERIA:
- <binary, machine-checkable criterion 1 — number, path, command, or count>
- <binary, machine-checkable criterion 2>
- <binary, machine-checkable criterion 3>
(3–5 criteria, hard max 7. No aspiration words — comprehensive,
professional, thorough, appropriate, robust, polished, seamless, elegant,
detailed, extensive — unless the criterion also carries a measurable
assertion. Verifier framing: FAIL_TO_PASS — the assertions above that must
become true; PASS_TO_PASS — the invariants that must not break, e.g. no
other file changed, no historical entry edited.)
```

## Worked example

`example-body-v2.md` beside this template — a full v2 body that passes
`check-task-size.py --assignee muse` with exit 0. Run it as the verifier
for this template:

```bash
python3 ~/workspace/custom-skills/hermes-kanban-tasks/check-task-size.py \
  --assignee muse \
  ~/workspace/custom-skills/hermes-kanban-tasks/templates/example-body-v2.md
```
