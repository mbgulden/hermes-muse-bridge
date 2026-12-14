---
name: hermes-kanban-tasks
description: "The manager side of Hermes kanban — how to write, scope, and review tasks that get good results from one-shot agent workers. Use when creating or managing kanban tasks for Hermes worker profiles, or reviewing their work."
---

# hermes-kanban-tasks

This is the **task authoring** skill — how to create tasks that one-shot workers complete well. For the worker side (claiming and executing tasks), see the worker skill (`pstack-kanban-worker` in muse-pstack, or `muse-kanban-worker` in this repo).

Kanban workers get **one prompt and no mid-task steering**. They run `work kanban task <id>` and go until done or blocked. Everything they need must be in the task. If they need a decision you didn't pre-make, they block and wait.

## The Golden Rule

**Write the task so a smart stranger with no context could complete it in one sitting.** The worker does not share your conversation history, your plans, or your assumptions. The task body is its entire world.

**The bar rule (Nov 23, 2026 — adopted from upstream pstack's `poteto-mode/worker.md`, operator approval):** the task's stated bar — its acceptance criteria and named verifier — is the whole bar. A worker adds no check, gate, sign-off, or review round above it, and the reviewer judges against that bar, not a higher one invented at review time. With no bar stated, the fallback bar is: the change is no worse than its base and passes its own tests. If the bar itself looks wrong, that is a finding to report, never a reason to silently raise it mid-task.

## Task Anatomy

Every task needs all five parts:

### 1. Title — the next concrete action

Not a topic, an action. Verb-first, specific.

```
Good: "Draft pricing page copy in positive voice"
Good: "Research 10 Boise ITAD competitors and price their pickup fees"
Bad:  "Pricing page"
Bad:  "Look into competitors"
```

### 2. Body — context the worker needs

The worker knows nothing about your project. Include:
- **Background**: what this is for, in 2-3 sentences
- **Constraints**: voice rules, technical limits, things to avoid
- **References**: links, file paths, or prior task IDs they should read first
- **Playbook routing (Oct 23, 2026)**: when the work type matches a pstack playbook deployed on the fleet, name it in the body as a Method line — measurement (Oct 23) showed the passive SOUL.md mention produced ~0 loads in 289 sessions; the task body is the routing surface that works. Map: defect fix → `pstack-bug-fix`; review / investigation / verdict → `pstack-interrogate`. Write it as: "Method: work this under the pstack-bug-fix playbook — load that skill first." One playbook per task; when none matches, no line. (Parked Nov 23, 2026 on operator approval: `pstack-perf-issue`, `pstack-arena`, `pstack-swarm`, `pstack-tdd`, and the formal-verification pair were removed from all fleet profiles — never route a task to them; the parked copies live on the box under `<box-hermes-home>/parked-skills/<profile>/` and the canonical sources stay in `~/workspace/custom-skills/`.) **Reviewer-side reference playbooks (installed Oct 25, 2026):** two ported Pt. 2 playbooks live on Reviewer's side as reference files, not fleet skills — prototype/spike work → `~/workspace/procedures/playbooks/prototype.md`; multi-phase program planning → `~/workspace/procedures/playbooks/multi-phase-plan.md` (its plan template is `~/workspace/plan-templates/full-plan.md`). Reviewer loads these directly when doing that work himself; fleet tasks reach the same shapes through the kanban chains above.
- **Restate-first routing (Oct 24, 2026)**: for investigation, bug-fix, and report-driven tasks (a forwarded message, a user report, an ambiguous failure), the body MUST require the worker to load `pstack-in-your-own-words` and post its restatement of the problem — goal, underlying issue, what done looks like, no hypotheses smuggled in — as its first comment before any other work. Reviewer reads the restatement at review; a wrong restatement is a finding about the task, not just the worker.
- **Audit-type routing (operator decision, Nov 4, 2026)**: audit and verification-type tasks — corpus/data verification, compute audits, check-suite builds, independent verifications — are assigned to `muse` (reviewer-direct) every time, never to the fleet profiles. The fleet models grind on transcription-and-cross-check work (2h cap timeouts, quota deaths); the one domain-corpus vector that finished clean did so as a muse task. If a task's core work is checking, auditing, or verifying rather than building, its assignee is `muse` at authoring time. **Enforced mechanically (Nov 9, 2026 — kanban audit Decision 4): `check-task-size.py --assignee <profile>` FAILs an audit-type body (audit / baseline / independent verification / fact-check / cross-check phrasing) assigned to a fleet profile; the Nov 9 audit counted 10 clear violations since Nov 4, ~12h burned on the citation baselines alone. Building a verification skill (skillforge-/verify- chains) is build work and stays fleet-shaped; checking is not. A build task whose background references an audit declares `Work type: build` in its body — the checker honors the declaration (the deliverable is a changed system, not a judgment). **Widened Nov 22, 2026 (the operator's go, after a board-wide sweep pulled 18 audit/research tasks back to muse and the stats pull showed fleet audit-type tasks at 65% any-failed-run vs 5% on muse; 65 audit-type tasks had reached the fleet after the Nov 9 gate): the checker now also (1) FAILs judgment-deliverable work for fleet/other-profile assignees — research / census / diagnosis / survey / blueprint / spec / plan patterns scanned on the task-defining lines (title, Deliverable:, Task:) — and no `Work type: build` declaration saves those unless the deliverable is an artifact (code file or PR); a probe with a document deliverable likewise fails, while a probe that builds a tool passes; (2) treats a missing `--assignee` as a hard FAIL, not a WARN; (3) counts the `verify-` family title and crawl/observe phrasing as soft audit markers. A weekly routing scan (cron kanban-routing-scan, Mondays) re-runs the sweep and pulls back anything that still slips through.**
- **Verify-first routing (Oct 24, 2026)**: for any task that tests, audits, reproduces, or reviews a project's behavior, check the verify-skill registry (`~/workspace/procedures/verify-rollout/REGISTRY.md`) before writing the body. If the project has a proven verify skill, the body MUST name it and its doctor command, and require: doctor runs first (a red doctor is the first finding), driving happens through the project's control CLI, and the report quotes the doctor output + evidence paths. If the project has no verify skill yet, the body states that plainly and the gap is a finding in the report — never silently improvise a one-off harness when a rollout task for that project already exists in `rollout/manifest.tsv`. Full standard: `~/workspace/procedures/verify-rollout/HANDBOOK.md`.

### 2b. Body template v2 — the standard skeleton (Nov 28, 2026 — Task Shape v2 C2, operator-approved Nov 27, 2026)

The standard body skeleton is `templates/body-v2.md` beside this skill — author
every new task from it, not from memory. A v2 body carries, as required
sections:
- **The four fields:** Objective / Output format / Tools & sources /
  Boundaries.
- **An Effort budget line:** expected turns + expected tool calls, well under
  the cap (expected turns ≤60 of the 90-turn budget; turns × 201s must fit
  the cap — checker gate (c)).
- **An INPUTS section:** artifacts that already exist, by path, with an
  explicit do-not-re-derive line for any census, map, or audit a prior run
  produced. The worker reads them instead of redoing them. Missing INPUTS
  section = checker WARN in v2.0, FAIL after one window.
- **Write-cadence checkpoints:** the deliverable split into named evidence
  artifacts, with the turn count by which each must exist on disk. This
  replaces reliance on the DELIVERABLE-FIRST clause alone.
- **FAIL_TO_PASS / PASS_TO_PASS framing** for the verifier: assertions that
  must become true + invariants that must not break.
- **ON-COMPLETE (required, Nov 27, 2026 — graph-layer plan item 1):** every
  task body declares what its completion spawns — a named successor task
  spec, a bench item, or a graph-node state change — or the explicit form
  `ON-COMPLETE: none — <why>`. Audit and research tasks must name the build
  tasks their findings generate (the supply-generator pattern).
- **CHARTER (Nov 28, 2026 — autonomy-gap plan):** a task spawned under a
  weekly charter names its charter file and its graph node id on that line
  (`CHARTER: <charter file> / node <id>`); tasks not under a charter write
  `CHARTER: none`.
A worked example body that passes the checker lives beside the template
(`templates/example-body-v2.md` — run `check-task-size.py --assignee muse`
on it; exit 0 is the template's own verifier).

```bash
HERMES_HOME=<box-hermes-home> hermes kanban create "Draft pricing page copy" \
  --assignee generalist profile \
  --priority 5 \
  --body "Background: Acme ITAD is an IT asset disposal business. We need a pricing page. (Worked example — substitute your own business and decisions.)

Constraints:
- Positive voice only: state what things ARE, active voice, no 'not'/'no'/'never'/'without'
- Real numbers only, no invented prices or certifications
- Pricing decisions (from the owner): free pickup 10+ computers or any server/networking load; \$75 flat smaller loads (waived with buyback value); CRTs \$25 each; local area free with qualifying load, \$50 trip fee beyond; loose lithium declined

Reference: read the FAQ page at <box-hermes-home>/kanban/workspaces/t_xxx/faq.md for tone.

ACCEPTANCE CRITERIA:
- Markdown file covering all pricing decisions above
- Every price stated as a positive ('Free pickup for 10+ units', not 'No charge for...')
- Zero banned words: not, no, never, without, don't
- File saved to the task workspace as pricing.md"
```

### 3. Acceptance Criteria — REQUIRED

**Every task must have acceptance criteria.** This is the test for "done." Without them, the worker decides what done means, and you'll disagree. (Made default Oct 19, 2026.)

Write them as checkable statements, not aspirations:

```
Good:
- File exists at <path> with all 15 FAQ questions answered
- Each answer is 2-4 sentences in positive voice
- Zero instances of banned words (grep-verified)

Bad:
- "Good quality copy"
- "Comprehensive research"
- "Looks professional"
```

Put acceptance criteria **in the task body** (the worker reads the body; there's no separate AC field). Mark them clearly with an `ACCEPTANCE CRITERIA:` header so they're unmissable.

### 3b. Copy tasks — the brief comes first (Nov 3, 2026)

A task whose deliverable is substantial copy (site page, campaign email,
long post) must attach or link a filled copy brief
(`~/workspace/plan-templates/copy-brief.md`, the enforcement form of
rubric §8 in `~/workspace/standards/authentic-copy-rubric.md`). The
worker drafts from the brief only: the brief's source lines and named
position are the material; the worker does not invent a position,
quotes, or stories beyond it. The task's acceptance criteria for a copy
deliverable include the checker's counts (check-copy.py FAIL/WARN on the
finished draft), quoted in the worker's report. No brief, no drafting —
the worker blocks the task and says the brief is what's missing.

### 3c. Iterative work — name the loop in the body (Nov 4, 2026)

A task whose deliverable is built iteratively — several versions converging
on a reference, a spec, or an approved baseline (renders, ports, migrations,
generated artifacts, reconstructions) — carries four extra named items in its
body, next to the acceptance criteria:

1. **The frozen spec** — the one file that is the source of truth for what
   the deliverable must be (path). Builders and checkers reference it; no
   second copy of its values lives in the task body or the code.
2. **The fixture/coverage set** — the fixtures the loop runs against, with
   the coverage argument (which element classes and states appear where) and
   the step that verifies fixture data against its source before the first
   build.
3. **The standing category checks** — where the work's category-check list
   lives (audit script, check list, verification skill). Every defect the
   loop or a reviewer finds gets classified; a class-level find becomes a
   named check there, not only a fix.
4. **The version-metrics file** — path of the file that gets one row per
   version: diff items found/fixed, the trend number where one exists, and
   who caught each defect (worker / reviewer / the operator).

The body also points the worker at `pstack-loop-discipline` (installed in
every fleet profile) as the method. A body missing any of the four is
under-specified the same way a copy task without a brief is (§3b).
Reviewers judge iterative work against the metrics file as well as the
deliverable: versions-to-clean and the who-caught split are part of the
verdict.

### 3d. Verifier rules — assert the completed state (Nov 27, 2026 — The operator approved P-2026-11-27-01/02/03 from the Friday improvement loop)

- **A verifier must assert the completed state, never a bare string the
  skeleton already contains:** check for the PASS marker AND the absence
  of template residue — no `(fill:)` placeholders, no PENDING sections,
  no zero-row tables. If the skeleton template contains the marker
  string, the verifier must check a second completed-state signal (a
  filled section, a non-zero count, or a changed file hash).
- **When a task requires a commit or a PR, the commit is its own
  acceptance criterion** with a git-state verifier (commit hash on the
  named branch, or `git status` clean on the deliverable path). A
  file-exists or content check never satisfies a commit AC.
- **The verifier checks the exact deliverable path and filename named
  in the task,** not merely that some file with matching content exists.
  A run that writes the right content to the wrong path, or edits
  outside the named scope, FAILs.

### 4. Deliverable location

Say exactly where the output goes — a file path, a URL, a repo commit:

```
- Save to the task workspace as pricing.md
- Deploy to example.com/pricing via GitHub
- Post result as a comment on this task
```

If you don't say where, the worker improvises and you hunt for it later.

**Verifier-first gate (Nov 15, 2026 — operator approval of the agent-checkpoint arming/activation plan, item 4).** Two of the three new HARD checks in `check-task-size.py` live here, and both FAIL the authoring run (nonzero exit, no override):

- **Deliverable path:** the body must name a concrete file path the deliverable lands at — a `Deliverable: <path>` line, a save-to/lands-at cue line carrying a path, or a path on any line other than the `Verifier:` line. "Post it as a comment" is not a landing path: no path, no movement signal, no dispatch.
- **Named verifier:** the body must carry an explicit `Verifier:` line naming the file path or command the reviewer runs to check the deliverable, e.g. `Verifier: python3 ~/workspace/checks/verify_widget_count.py --expect-rows 42`. Prose like "Reviewer will check it" does not count — the value must be a runnable path or command. This is the one convention the reviewer and the checkpoint movement signal rely on, so it is a line of its own, never buried in a paragraph.

### 5. Timed runs — deliverable-first standard + report-before-timeout (HARD RULE, operator decision, Oct 21, 2026)

Two layers. The primary defense is the SHAPE of the work: a run loses its
findings only when they live in the worker's context until the end. The report
deadline is the backstop, not the main mechanism. (Origin: a signal-hang
diagnosis was reaped at the 2h cap with nothing written down. Same-day
evidence: a checkout task died twice with zero output, then completed
on the attempt told to write the skeleton first; another task's PR-body work
survived a dead run untouched because it lived on GitHub, not in his head.)

**Enforced mechanically (Nov 15, 2026 — verifier-first gate, same approval as §4):** on a timed task (a cap stated in the body, or `--cap-minutes` passed to the checker), `check-task-size.py` FAILs the authoring run when either clause is missing — the failure names the missing clause(s). Together with the §4 deliverable-path and named-verifier checks, these are the three hard authoring gates added Nov 15, 2026; fixtures and the runner live in `fixtures/` beside the checker (`python3 fixtures/run-fixtures.py`).

Every timed task body MUST carry both clauses, numbers filled in:

```
DELIVERABLE-FIRST (hard rule): Your FIRST action is to create the deliverable
file at <PATH> with its full skeleton — every section heading plus what is
already known — and save it. Then write each finding into the file as you
find it. The file is the report at every moment; if this run dies, the file
is what survives. Never hold findings in your head until the end.

REPORT-BEFORE-TIMEOUT (hard rule): This run is capped at <CAP>. Post a brief
progress comment at the halfway point (<H> into this attempt). By 80% of the
cap (<X> into this attempt), the deliverable file must be in its final state
for this attempt AND a summary comment posted here — whether you are
finished or not. If not finished, the file's status line says INCOMPLETE and
states exactly what the next attempt must do first. Use the remaining time
only to extend the file. A run that hits the cap with no report on file is a
failed run, no matter how much work it did.
```

**RECORD-FIRST ordering for migration/record templates (Dec 4, 2026 —
The operator approved the Friday failure-ledger review proposal).** Tasks whose
deliverable is a set of record files written alongside code changes — the
split-first migration template (migration.md, report.md, write-history.json)
is the standing example — carry this third clause IN ADDITION to the two
above, verbatim:

```
RECORD-FIRST (hard rule): Before you touch any call site, create ALL the
record files — migration.md, report.md, and write-history.json — stating
the planned write order (which sites, in which order). Then, immediately
after each site you migrate, append its write-history entry before moving
to the next site. No migration step may run while any record file is
missing. The record is written as the work happens, never reconstructed
at the end.
```

Authoring notes:
- Compute the halfway and 80% points in absolute terms the worker can use
  ("progress comment by 1h, final report by 1h36m into this attempt" for a
  2h cap; "by 2h / by 3h12m" for a 4h cap).
- **Migration/record templates carry RECORD-FIRST too.** Any task whose
  deliverable is a set of record files written alongside code changes
  (the split-first migration shape is the standing example) includes the
  RECORD-FIRST clause below the two standard clauses. The write-order
  leg of its verifier reads write-history.json, so the planned order
  stated up front is what the run is judged against.
- The deliverable must live at a DURABLE path (`<box-work>/...`), never
  only in the task workspace — scratch workspaces are cleaned.
- **Size tasks to their budgets.** The worker turn budget is `agent.max_turns`
  in the worker's profile (all four workers 90 since Oct 21, 2026 — research profile and
  writing profile raised from 60): author tasks that fit in ~2/3 of it (~60 steps).
  If the honest time estimate exceeds ~60% of the cap you would set, the task
  is too big — split it into chained tasks and let the board be the checkpoint.
- **Cap floor: nothing substantive under 2h (HARD RULE, operator decision, Oct 21, 2026).**
  Every substantive task gets an explicit `--max-runtime`: 2h minimum, 4h for
  diagnoses and long builds. Measured on the board (Oct 19–21, 213 runs): runs
  capped at ≤30 min timed out 71–80% of the time; runs capped ≥1h timed out
  10%. Median honest run is ~30 min and p90 is ~2h — a small cap doesn't make
  work faster, it just kills it at its median. Baseline + audit trail:
  `~/workspace/procedures/fleet-reliability-plan-2026-10-21.md`.
- **Floor confirmed everywhere + small-cap regimes ended (Nov 9, 2026 —
  kanban audit Decision 1, approved by the operator).** The Nov 9 audit re-measured
  the floor on 1,890 runs: 1h caps complete 8–9% for research profile/writing profile, the SEO
  program's 40–45m caps completed 11%, and the 2h floor roughly triples
  research profile/writing profile completion. The floor now binds EVERY fleet task with no
  program or proof-class exception — the §5b 1h proof exception and the SEO
  TASK-STANDARD small-cap regime are both retired. The only way below 2h is
  the operator's explicit call recorded in the task body. `check-task-size.py`
  FAILs any stated cap under 120 minutes.
- **Always set the cap explicitly (HARD RULE, operator decision, Nov 10, 2026).**
  Every authored task carries its own `--max-runtime`. The core's 4h
  default (14400s) is a backstop for tasks created outside this process —
  raw inserts, other tools, other people's scripts — never a substitute
  for authoring one. The number is part of the task's design: it drives
  the halfway/80% report points above, the checkpoint fires, and the
  review math. A create command without `--max-runtime` is an authoring
  error; if you find one of ours on the board with no cap, comment the
  cap it should have had and name it in the run report. This is also
  the practice we publish for other Hermes users (agent-checkpoint
  README): the plugin detects and surfaces uncapped tasks — setting
  the cap is the author's job.
- **The stored cap must match the body's stated cap (Nov 27, 2026 —
  The operator approved P-2026-11-27-04).** Caps are stored in seconds. The
  authoring checker verifies the stored max_runtime_seconds equals the
  cap the body states (2h = 7200). A task whose stored cap disagrees
  with its body is not dispatched.
- **50%-cap rule is REPORT-ONLY (Nov 9, 2026 — audit Decision 2).**
  (Superseded in part Nov 15, 2026: the plugin-side kill rule is ACTIVE
  fleet-wide via agent-checkpoint 0.5.0 — report-mode at 50% of cap with
  no deliverable movement, wrap-up-only at 65%, any movement exits and
  disarms. The board-side rule below still binds the sweep: it never
  kills or re-scopes on worker comments alone.) No task
  body, sweep, or hook kills or re-scopes a run for lack of deliverable
  movement at 50% of cap. The board does not record deliverable movement;
  on the only recorded signal (worker comments) the kill rule would have
  falsely killed 69% of eventual completions (audit §10). At 50% the worker
  posts the progress comment already required by REPORT-BEFORE-TIMEOUT;
  the review machinery records the state and judges at landing. Enforcement
  waits on the Decision 5 instrumentation (deliverable mtime/size snapshot
  at the checkpoint) plus a 2-week report-only run on that signal.
- When re-queueing or extending a timed task, restate both clauses with the
  new cap's numbers in a comment; the worker reads comments on claim.

### 5b. Lessons from the Oct 22 last-mile deaths (Reviewer, Oct 22, 2026)

Four runs in two days (249, 259, 260, 271) burned their full budgets and filed
nothing or skeletons — despite carrying both §5 clauses. The clauses are
necessary but not sufficient. Three additions, now standing practice:

- **Proof tasks split by evidence artifact.** An integration proof whose
  deliverable is a handful of evidence files gets split into one task per
  artifact (baseline/no-fire, firing, report assembly), each sized to finish
  in ~30–45 min of work. (Origin: Checkpoint B1's 2h single-proof shape
  repeated the monolith failure — baseline evidence landed, the firing proof
  never got filed.) **The 1h cap exception this paragraph originally carried
  is RETIRED (Nov 9, 2026 — kanban audit Decision 1): proof pieces carry the
  same 2h floor as everything else; the split-by-artifact shape stands, the
  small cap does not.**
- **Salvage-first review (Reviewer's step, before any run is written off).**
  A dead run's product often exists outside the deliverable: the task's
  scratch workspace (uncommitted implementation — t_xxx's complete fix
  was salvaged and shipped as PR #655), its progress comments (run 252's
  signal findings lived only in a comment; salvaged into the report), the
  evidence dir. Review order: deliverable → workspace → comments → evidence.
  Declare "nothing filed" only after all four are checked, and say which.
- **Intervention ladder (Reviewer-side, until agent-checkpoint is live on the
  worker profiles).** Detection without intervention failed three times —
  the stalls were flagged and the runs died anyway. The `prismatic-stall-nudge`
  cron (30m, goal prismatic-engine-hardening-and-portability) posts the nudge
  itself: at ≥50% of cap with no worker comment on the run, a halfway nudge;
  at ≥80% with no summary comment and a stale deliverable, the final call
  (file what you have, INCOMPLETE + next step). One nudge per run per
  threshold, deduped in its state file. When the checkpoint plugin is enabled
  on all four worker profiles, retire this cron — the plugin owns the job.
- **Record-first ordering for split-first migrations (Dec 4, 2026 —
  The operator approved the Friday failure-ledger review proposal).** In the
  Nov 28–Dec 4 ledger week, 35 of 92 new entries were one repeated
  shape — the QLoRA round-2 shape-9 split-first migration — all F1:
  the migration itself was done and green, but the worker migrated
  first and recorded last, so the 2h cap (or the agent-checkpoint kill
  rule: stage 1 fired on a recon-first pass with no deliverable
  movement, then stage 2 froze the record-writing calls) killed the run
  before migration.md / report.md / write-history.json existed. The fix
  is ordering, not effort: the §5 RECORD-FIRST clause — record files
  created with the planned write order before any call site is touched,
  one write-history entry appended immediately after each migrated
  site, no migration step running while a record file is missing. It
  also gives kill-rule stage 1 deliverable movement to see, so stage 2
  never freezes the record writes. Measure at the next Friday ledger
  review: F1 share among new shape-9 entries (baseline 35/35) and
  overall F1 share (baseline 77/92 = 84%).

### 5c. The automatic review sweep — standing procedure (moved from the fleet-review-sweep cron body, Oct 23, 2026)

The fleet-review-sweep cron (30m safety net) and the fleet-review-trigger
hook (event path) both execute this procedure; their bodies/prompts carry
only the trigger and reporting rules and point here for the standing detail.

**Access.** `<ssh-helper> 'remote command'` reaches
the Hermes box (user/host hardcoded inside — never pass user@host). Kanban
DB: `<box-hermes-home>/kanban.db` (python3 sqlite3; no sqlite3 CLI).
CLI: `HERMES_HOME=<box-hermes-home> hermes kanban`. Comments need
`--max-len 6000`; put full verdict text in a comment, keep `--result` short
(result text has been mangled before). Remote heredocs/inline python break
on quoting: write scripts to a local file, base64 -w0, decode on the box,
run. GitHub is REST API only — credential pattern in

**Version shim (Dec 11, 2026, Hermes 1.0 plan §7):** board addressing,
creation routing, and unknown kind/status handling go through
`~/workspace/bin/kanban_compat.py`. Rules: default board DB path is
`<box-hermes-home>/kanban.db` on v0.17 and 1.0 alike; named boards
(1.0 only) live at `<box-hermes-home>/kanban/boards/<slug>/kanban.db`
and creation passes `--board <slug>` only on 1.0. Block-as-record always
via `hermes kanban block` so the sticky blocked event exists. Unknown
event kinds log and pass through; unknown statuses are parked (never
dispatch, never count as failure).
`~/workspace/procedures/check-pr.py` (read it, copy the pattern; do not edit it).

**State file.** `~/workspace/procedures/review-sweep-state.json`
maps task_id → {reviewed_status, reviewed_at, action, strikes,
lineage_root, escalation_task_id, successor_task_id, hangs,
recoveries[]} and holds a `board_snapshot` (task status counts, per-task
statuses, open PRs for <owner>/<engine-repo> and <owner>/<agent-repo>,
engine main head). Read it first; rewrite it at the end of every run with
the fresh snapshot. STATE-FILE WRITE DISCIPLINE (learned Oct 23, 2026,
after a concurrent in-place rewrite dropped ~39 entries): never write it in
place — copy to a `.bak-<YYYYMMDD-HHMM>` sibling first, write the new state
to a temp file in the same directory, rename over the original, read back
and verify the key count did not shrink without an explicit reason.

**Immediate recovery — runs FIRST, before finding review work (Nov 2,
2026; BRIDGE-NO-LIMBO-PLAN Component 2).** Each pass scans for four stall
classes and RESOLVES each in-pass; naming a stall in the report is not an
outcome for any of them. Every recovery writes a kanban comment naming
the rung + evidence, and a state-file entry under the task's `recoveries[]`
(rung, run ids, timestamp). Per-pass caps: rungs (a) and (d) — all
instances; rungs (b) and (c) — at most 2 per pass. Recoveries are reported
as outcomes ("checker resumed, run N live") or not at all — never as ages
or staleness (operator decision, Nov 2, 2026).
- **(a) Transient self-block:** `blocked` + `block_kind=transient` +
  `consecutive_failures=0` + a resume step recorded in the worker's
  checkpoint file (`~/.hermes/profiles/<assignee>/agent-checkpoints/
  <task_id>.md`). Post the ground-truth comment, `hermes kanban unblock
  --reason "recovery: transient self-block, resume step on file"`, one
  `hermes kanban dispatch` pass, verify worker PID alive + heartbeat
  fresh. Decision/credential blocks are never `transient` checkpoint
  blocks and are excluded by construction; any task with failures > 0 is
  excluded. EXCLUSIONS (Nov 22, 2026 — t_xxx race): never unblock a
  task whose state-file record already carries a `successor_task_id` /
  `escalation_task_id` or an action containing `successor_authored` /
  `escalated_reviewer_direct` for the current run — it is blocked-as-record,
  not a self-block; and never unblock a kill-rule block (latest run ended
  blocked at ≥95% of cap with no acceptance criterion met) — that is a
  failed run for review, and the checkpoint file's "next attempt" section
  is the INCOMPLETE report's handoff, not a resume step. Check the state
  file BEFORE unblocking; when in doubt, leave blocked and let the review
  step judge.
- **(b) Orphaned claim / dead worker:** task `running`, run row open
  (`ended_at` NULL), worker PID confirmed dead via `ps` (checked BEFORE
  any DB write — a heartbeat race never gets its row closed under it).
  Live claim (gateway-restart shape): native `hermes kanban reclaim
  <task>` first. Otherwise the proven Oct 22 procedure (scripts in
  `~/workspace/fleet-recovery/`): DB backup → close the orphan run row
  as `crashed` with `ended_at` set and claim fields/`worker_pid` nulled
  → null `tasks.current_run_id` → audit comment → one dispatch → PID/
  heartbeat verify.
- **(c) Hung run:** run `running`, heartbeat stale OR heartbeat fresh
  but zero progress signals (deliverable mtime unchanged, no worker
  comment) for ~30 min wall / ~15–20 turns. First hang on a task:
  checkpoint-resume redispatch — comment carrying the checkpoint file's
  state (what's proven, exact next step), then reclaim/redispatch per
  rung (b) mechanics; record `hangs` += 1 in the state file (hangs are
  infrastructure events, recorded separately — they do not consume or
  reset the lineage's strike count). SECOND consecutive hang on the same
  task: escalate immediately via Component 1 (muse-assigned task, body
  includes both hang records) — never a third fleet attempt. A run that
  produces a proven deliverable clears the task's hang count at review.
- **(d) Orphaned children:** resolved by the chain-integrity step below,
  same pass.
- **(e) Ready-starvation (Nov 4, 2026 — Nov 4 board audit):** a task in
  `ready` for >2h with no claim is a stall even when the fleet is busy —
  the per-profile serial queue starves new work behind cap-burning
  retries (evidence: HD interactive T1/T2 sat ready 3.2h unclaimed,
  board diagnostic "critical", no rung acted; 10 ready tasks aged
  3–7h the same night). The sweep ACTS in-pass: audit/verification-type
  tasks are reassigned to `muse` (standing audit-routing rule, §2);
  build tasks whose assignee's endpoint is dead or whose queue is
  blocked behind a running cap-burn are reassigned to a profile that
  can start them, or commented with the named blocker and carried in
  the sweep report as an outcome. Detection without action is the
  failure this rung exists to end.

**Chain integrity (Nov 2, 2026; Component 3).** Invariant: after any
review/recovery pass, no non-terminal task remains parented solely to
terminal-blocked tasks. A parent is terminal-blocked iff `status=blocked`
AND its state record shows the lineage moved on (action contains
`escalated_reviewer_direct` or `successor_authored`, or the record carries
`escalation_task_id` / `successor_task_id`). Mechanics: run
`python3 ~/workspace/checkers/chain-integrity.py` (box copy
`<box-work>/chain-integrity.py`; sync the current
`review-sweep-state.json` to the box first) after reviews/recoveries.
For each violation WITH a target: `kanban unlink <old-parent> <child>`
+ `kanban link <target> <child>`, verified by DB read-back, comment on
the child naming the repoint. Target-less violations are recorded in the
state file only — never guessed, never surfaced to the operator.

**Finding review work.** (a) tasks in `review`; (b) tasks in `blocked`
whose latest run ended timed_out/crashed/gave_up with no Reviewer review
recorded for their current run count; (c) tasks Reviewer blocked under the
retry-ladder gate with no successor yet; (d) transient self-blocks not
already resolved by recovery rung (a) — recovery is the primary path;
this category is its backstop. Review at most 2 per run, oldest
first, salvage-first per §5b (deliverable → workspace → comments →
evidence), verified mechanically.

**TRACE CAP — ABSOLUTE, SUCCESSOR PATH INCLUDED (Dec 14, 2026).** The
stocking cap binds every route that would create or restart trace work,
not only fresh stocking. Before authoring ANY successor for a failed
trace run — distilled, strike-2 pin or parallel attempts, Generalist profile
decompose-smaller, infrastructure re-run-as-is, re-decomposition, or
3-strike muse escalation — apply this gate first; it overrides each of
those routes below. A task is a trace task if its title/body/deliverable
names shape-9, trace-farming, bench-trace, or a QLoRA trace target
(F1–F6), or its deliverable path is under `shape9-*/` or
`trace-farming/`. Context, measured Dec 14, 2026: QLoRA manifest
500/500, F3 280/80 (over quota), F6 0/120 the only remaining trace need.
A failed trace run gets a successor ONLY IF both hold, checked live in
the same pass: (1) the successor is explicitly F6-targeted (its body
names the F6 quota as its target; a shape-9/F3 successor, or one that
merely inherits a trace parent, never qualifies while F3 ≥ 80) and the
manifest (`<box-work>/fleet-evals/qlora-sft-v2/manifest.json`)
still shows F6 below 120; AND (2) live trace tasks board-wide in
`ready` + `running` number fewer than 8 before authoring, and the
authoring itself does not push that count past 8 (parallel attempts
count as two). Otherwise: NO successor, NO re-run, NO escalation task.
Leave the failed task blocked-as-record, post the verdict comment with
a `TRACE CAP STOP — no successor` line naming which condition failed
and the live ready+running trace count, record the strike and action
`trace_cap_stopped_no_successor` in the state file (no
`successor_task_id` / `escalation_task_id`), and let any salvaged
deliverable go to the dataset pool / manifest consideration as-is —
never as a new task. Existing ready/running trace tasks drain
naturally. Non-trace successors are unaffected by this gate.

**Acting on the verdict.**
- **Kanban handoff verification — advisory (Nov 15, 2026 — Prismatic Option A wired live on the operator's go).** For every task under review that has a completion result, FIRST run `~/workspace/bin/kanban-verify.sh <task_id>`. It runs the engine's kanban adapter (`prismatic/review_factory/adapters/kanban.py`, deployed checkout on the box) read-only against kanban.db: the adapter posts its own one-line verdict comment on the task and appends a receipt to `<box-home>/.prismatic/audit/review-verdicts.jsonl`. Reviewer's review comment then quotes the adapter line under his VERDICT line, labeled advisory, and records agreement or the one-line reason for disagreement; the Friday scorecard tallies agreement. The adapter NEVER changes a task's status and NEVER overrides Reviewer's verdict. Evidence base: SOAK-3 clean test (Oct 21, 2026) 6/6 agree, 0 false approves; known noise = over-flagged REPAIR on `criteria_present` when a body has no AC section — discount that one flag when the result attests the criteria. An adapter REJECT (hash mismatch) is never noise: re-verify the hash claim by hand before completing the task. **Automation (Nov 15, 2026):** the adapter now runs automatically on every task completion, event-driven — the muse-inbox listener (v1.1.0) spawns the check the moment a completion event is POSTed to it, no polling. If the adapter fails 3 times on one completion (20s apart) it files an incident to the muse inbox, which surfaces in the main chat (fail-loud). Reviewer's in-review run above stays as the second pass — the adapter is idempotent, so overlap never double-posts. (The first driver was a 30s polling hook, `kanban-verify-trigger`; the operator directed the event-based switch the same evening. The hook is disabled, its script + watermark kept on disk as the revert path.) Plan: `procedures/option-a-completion-hook-plan-2026-11-15.md`. **Review passes are event-triggered too (Nov 15, 2026):** the listener (v1.2.0) captures significant events (completed/blocked/crashed/failed/gave_up/timed_out, or status review) at POST time and, after a 45s quiet window, writes `~/workspace/.flags/kanban-review-needed`; the hermes-inbox-trigger wakes an agent on the flag, which runs ONE pass per `procedures/review-pass-procedure.md` (the retired fleet-review-trigger hook's procedure, extracted verbatim) and deletes the flag. The 20s polling hook is disabled (definition + script + watermark kept as the revert path); the 30-minute sweep cron remains the floor.
- Complete and criteria met: full findings as a comment, then complete
  with a one-line `--result`.
- **VERDICT LINE ON EVERY REVIEW (Nov 9, 2026 — audit Decision 6).** Every
  review comment opens with the fixed-form line `VERDICT: PASS — <one
  line>` or `VERDICT: FAIL — <failed criteria ids>` (a strike review is a
  FAIL verdict). Only 63 of 860 tasks carried any Reviewer verdict at the
  audit; a task that reaches `done` with no verdict line is a
  review-coverage defect, counted weekly by the scorecard (audit §14).
- Incomplete, or the run failed on process/timing: apply the 3-STRIKE RULE
  before authoring anything. A failed run with no proven deliverable is one
  strike against the lineage; successors inherit the count (record
  lineage_root + strikes in the state file for every task touched).
  **STRIKES COUNT PER RUN (settled Nov 9, 2026 — audit Decision 7).** One
  failed run = one strike. A dispatcher auto-retry is a new run: if it
  fails with no proven deliverable it is another strike, at the moment it
  lands. The recent sweep practice of counting an auto-retry pair as one
  strike is retired — it understated failure by up to 2× and delayed
  escalation by a full retry cycle.
  Failures caused by a pending the operator decision or a missing credential are
  NOT strikes — route those to the decision list (and create NO task for
  them; see below). At 3 strikes: no fourth successor; comment "ESCALATED
  TO REVIEWER-DIRECT — 3 failed attempts across this lineage (name the run
  ids). No fourth retry will be queued; Reviewer executes this personally."
  and record action `escalated_reviewer_direct`. ESCALATION-AS-ASSIGNMENT
  (Nov 2, 2026 — BRIDGE-NO-LIMBO-PLAN Component 1): the escalation is not
  complete at the comment. In the SAME pass, create the follow-up as a
  board task: `hermes kanban create "Reviewer-direct: <original title>"
  --assignee muse --priority 10 --idempotency-key
  "escalation-<lineage_root>"`. Its body carries (i) the deliverable
  path(s) from the blocked task's body, (ii) the failure-ledger entry
  number, (iii) the acceptance criteria copied from the original task,
  (iv) the §5b salvage pointers (deliverable → workspace → comments →
  evidence), and (v) the DELIVERABLE-FIRST + REPORT-BEFORE-TIMEOUT
  clauses from §5 when the work is timed. Add the created task's id to
  the escalation comment, and record `escalation_task_id` alongside
  `escalated_reviewer_direct` in the state file. The bridge claim loop picks
  the task up like any other muse task; the daily reviewer-direct-queue
  cron's ledger scan is the backstop and dedupes on the idempotency key /
  state-file record. An escalation recorded only as prose is a failed
  escalation — the pass's checklist ends at the created task id.
  TWO-FULL-CAP SHAPE RULE (Nov 4, 2026 — Nov 4 board audit): when a
  lineage's last 2 runs each burned ≥80% of their runtime cap with no
  proven deliverable, the shape is the failure, not the worker — no
  same-shape successor at any strike count. The successor must be
  split smaller or routed to `muse`. (Evidence: 111 of 290 failed
  runs board-wide burned ≥110 min = 335 of 461 failed hours; the
  deliverable in those lineages came from a re-scoped successor or a
  Reviewer-direct salvage, not from the burned runs.) The sweep records
  failed run-hours per lineage in the state-file record, and the
  Friday ledger review reports them.
  **STRIKE-2 MODEL ESCALATION (Nov 22, 2026 — top-5 adoption plan
  item 3; probe t_xxx, report
  <box-work>/fleet-top5/model-pin/REPORT.md).** At strike 2,
  the distilled successor ALSO escalates execution strength, not just
  authorship. Two variants; the sweep picks ONE per lineage and
  records the choice:
  - **(a) Model pin (default).** Create the successor with
    `--model qwen3.8-27b-build profile --provider qwen27b-build profile-local`, or
    `hermes kanban set-model <id> qwen3.8-27b-build profile --provider
    qwen27b-build profile-local` on an existing card. Probe-validated: run 3105
    served `qwen3.8-27b-build profile`, identical to the pin in its run-record
    metadata; the pin lives in the task row, so it survives
    reclaim/retry by construction (reclaim never writes the pin
    columns; every spawn re-reads the row). Name the pin in the
    successor comment as the material change ("strike-2: pinned to
    qwen3.8-27b-build profile per probe t_xxx"). Use when the failure shape
    is context-bound (drift, lost thread late in long runs) or the
    lineage has no mechanical checker decisive enough to pick a
    winner.
  - **(b) Parallel attempts.** Where the task shape suits it — the
    task carries a mechanical checker (§4 verifier) that can judge a
    deliverable — create TWO successor attempts of the same distilled
    body and pick the winner by the task's own checker; archive the
    loser with the checker result named. Use only when the checker is
    decisive and two runs cost less than the expected cost of another
    strike.
  - **Selection rule.** Pin is the default; parallel attempts only
    when the checker is mechanical and decisive AND the sweep judges
    two attempts cheaper than another strike. Never both variants on
    one lineage.
  - **Context-bound alternate.** Where the lineage needs the largest
    context headroom, the generalist profile pin `--model local-qwen-27b-q8-generalist profile
    --provider custom:qwen27b-generalist profile-local` is the alternate (see §5d
    goal-mode note). Name which pin and why in the successor comment.
  - **Paid models are operator decision, never the sweep's.** The
    rule names local defaults only. Where the failure shape would
    benefit from a paid/API model, the sweep records it as a decision
    item and pins the local default.
  - **Recording.** State-file record carries `strike2_escalation:
    pin | parallel` plus the pin target, or the two attempt ids and
    the winner's checker result; the distiller's decision-log line
    carries the same. Probe caveat, stated plainly: the pinned card
    itself was never reclaimed empirically — survival rests on the
    code path + column persistence. If a pinned successor ever loses
    its pin on reclaim, that is an infrastructure finding: record it,
    re-pin, and flag it in the run report.
  **GENERALIST-PROFILE LINEAGES — DECOMPOSE, DON'T ESCALATE (Dec 4, 2026 — the operator's
  adaptive-routing decision; shape v1 in skill §5f).** A Generalist profile task that
  fails or times out does NOT take the 3-strike path: its successor is
  authored smaller along a named axis, stays on `generalist profile`, and names the
  shape version + what changed in its body ("v2: sites 6 → 3, cap 2700 →
  1800, because v1 timed out at step 4"). Strike counting on Generalist profile
  lineages counts shape versions attempted, not raw failures — a
  v1→v2→v3 lineage is the method working, not a 3-strike escalation.
  The ONLY Generalist profile path to muse is the floor rule: a task already at the
  floor (single step, cap ≤15 min) that fails twice escalates to muse
  with its full shape history (ESCALATION-AS-ASSIGNMENT flow, body
  carrying the shape history). Never author a Generalist profile successor that
  re-scopes AWAY from Generalist profile, and never count a Generalist profile shape iteration as
  a strike in the state file — record `shape_version` instead.
  Under 3: author the successor under the smaller-tasks rules — and
  record `successor_task_id` in the blocked task's state-file record
  (the chain-integrity checker's repoint target; added Nov 2, 2026).
  One deliverable per task, **2h cap for every successor** (the 1h
  narrow-proof cap is retired — Nov 9, 2026, audit Decision 1), the
  DELIVERABLE-FIRST + REPORT-BEFORE-TIMEOUT clauses from §5 verbatim,
  binary acceptance criteria, assignee = the original worker. Playbook
  routing per §2: add the Method line when the work type matches (defect →
  pstack-bug-fix; performance → pstack-perf-issue; review/investigation →
  pstack-interrogate). Comment on the blocked task naming the successor
  id(s), the strike count, and the named material change; leave the blocked
  task blocked as the record. DISPATCH RULE: never set a parent link from
  the successor to the blocked task — a todo child of a blocked-as-record
  parent never dispatches (observed twice: t_xxx, t_xxx); the
  lineage record lives in the task body and the state file.
- Superseded/duplicate: comment naming what supersedes it, then archive.
- Needs operator decision: comment with the exact decision needed, leave
  it, and surface it in the run report.

**Improvement-loop duties (Nov 20, 2026 — packaged fleetops; H-2026-04
live on the operator's go).** The sweep calls the packaged modules from
hermes-muse-bridge (`fleetops/`, box copy at `<box-work>/fleetops/`,
PYTHONPATH=<box-work>). No private copy of these rules lives in
this skill or in any cron body; the packaged code is the only definition.

- **Label every failure at review time.** For every failed run a review
  touches (timed_out / crashed / gave_up / blocked / reclaimed, and
  completed runs earning a FAIL verdict), run the classifier
  (`fleetops.classifier.classify_failures` over the task's rows) and
  record the cause — infrastructure / task shape / task execution /
  external dependency / unclassified — in the task's state-file record
  (`failure_cause`, from the FIRST failure onward) and, when a ledger
  entry exists or opens, in the ledger entry beside its F-class. A
  cause the record cannot support stays `unclassified`; it is never
  redistributed into another class.
- **Reviewer label is the cause of record (Nov 27, 2026 — the operator
  approved P-2026-11-27-05 / D-2026-11-27-01).** If the packaged
  classifier returns unclassified for a failed run, the sweep records
  the reviewer's cause label from the verdict comment as the cause of
  record. A failure is never left without a cause label when a reviewer
  has named one; the classifier's unclassified is a missing-pattern
  signal, not a verdict.
- **The cause routes the response (distill policy).** After the strike
  count is applied (strikes still count per run, above):
  - `infrastructure` → the task re-runs as-is. This is the sole
    exception to the never-re-dispatch-unchanged rule: the task was
    not wrong. Record `distill_action: rerun_as_is` and the cause in
    the state file; the re-dispatch comment names the infrastructure
    evidence.
  - `task shape` / `task execution` → the successor is authored from
    `fleetops.distiller` output, never hand-rolled and never a repeat:
    `distill()` returns the successor title/body/assignee (scope cut
    to the single primary deliverable, the failure's lesson written
    in, both hard clauses preserved, original superseded). Every
    task-caused failure's successor carries three attachments (Task
    Shape v2 C3, Nov 28, 2026): the verifier's failing output, the
    failing trace excerpt, and a one-paragraph diagnosis written by the
    reviewer/distiller — a successor without them is under-specified
    the same way a body without acceptance criteria is. Append the
    distiller's decision to the distillation log
    (`~/workspace/procedures/distillation-log.jsonl`,
    one JSON line per decision, the module's documented format).
    Rotation (research profile→writing profile→build profile) is applied only when the distiller is
    called with rotate_profile for a context-bound failure shape; an
    explicit reassignment always wins.
  - `external dependency` → decision list, no task, no strike (the
    standing rule; the classifier label is recorded so the Friday
    split counts it).
  - `unclassified` → no successor, no re-run. Flag the state record
    `needs_labeling: true`; Reviewer labels it at his next review pass.
  - Strike count ≥ 3 → the distiller returns `escalate` and the
    standing ESCALATION-AS-ASSIGNMENT flow above runs unchanged. The
    distiller never authors past the cap.
  - **Two distilled retries maximum per lineage (Task Shape v2 C3,
    Nov 28, 2026).** A lineage gets at most two distilled retries;
    the third failure routes to re-decomposition (split the work
    smaller under the §5b proof-splitting shape) or muse escalation —
    never a third retry of the same shape. The strike-≥3 escalation
    above is the escalation half of this rule; re-decomposition is the
    other half, chosen when the failure is a shape problem the
    distiller cannot cut around.
  - The TWO-FULL-CAP SHAPE RULE still binds: a distilled successor is
    by construction a re-scope, which satisfies the material-change
    requirement; the sweep names the distillation as the material
    change in the successor comment.
- **Parallel attempts only where the checker is decisive (Task Shape
  v2 C3, Nov 28, 2026 — general form of the strike-2 selection rule
  above).** Parallel attempts are created only where a named
  mechanical verifier exists that can judge a deliverable; otherwise
  the single attempt escalates (re-decomposition or muse escalation
  per the two-retry rule) instead of multiplying the same failure.
- **Stocking check (every pass, after the dispatch check).** Run
  `fleetops.stocking` over the fresh board snapshot + the bench file
  (`~/workspace/procedures/doc-gap-audit.md` until the bench moves;
  the module reads the documented bench format). For a profile flagged
  IDLE or BELOW FLOOR with QUEUED bench items: author at most ONE
  bench item per pass for that profile, under the standing authoring
  rules (§2 routing, §5 clauses, check-task-size gate, 2h floor cap).
  Never author while 2+ completed tasks for that line await Reviewer's
  verification (WIP rule). Record `stocked: <task_id>` in the state
  file and name it in the run report as an outcome.

**Playbook-load verification (Oct 23, 2026 — The operator approved the full
pstack adoption set).** When a reviewed task's body carried a `Method:`
line naming a pstack playbook, verify the load actually happened — never
assume it. Evidence: the worker profile's `state.db` `messages` table,
rows for the run's session (session id in `task_runs.metadata`) whose
`tool_calls` contain a `skill_view` call naming that `pstack-<name>`.
Load found → note it in the review comment. No load → the verdict still
stands on the deliverable's merits, but the review comment flags
"Method line present, no playbook load in run evidence" and the miss is
counted for the load-rate metric in the fleet reliability audit
(Method-line tasks reviewed vs loads verified).

**Dispatch check, endpoint probe first.** From the box:
probe each worker group's model endpoint:
`curl -s -m 5 http://<vllm-endpoint>/v1/models` (one endpoint per worker
group). Endpoint
down → do not dispatch for its assignees; report the escalation with the
probe result. Endpoint up + a task in `ready` >15m with no running run =
dispatch failure: one `hermes kanban dispatch` pass, then verify a worker
PID alive with a fresh heartbeat.

**Live production-service probe (added Nov 12, 2026).** Same pass: probe
each production service the fleet depends on (e.g.
`curl -s -o /dev/null -w "%{http_code}" -m 10 https://<service-host>/api/health`)
and require 200. Anything else means the production service is down and
live requests are failing with it — report it in the run report as a
dead-endpoint hold that same pass, never silent. (Origin: a production
service sat stopped for two days while every check watched a preview
instance instead.) IDLE-FLEET ESCALATION: after the pass, a
task in `ready` >30m AND zero runs running board-wide = escalate in the run
report as a Reviewer action item with the evidence (ready ids + ages, dispatch
output, running count) — never a log-only note.

**Method-line backstop (Oct 23, 2026).** During the same dispatch pass,
check every `ready` task: if its body matches a playbook work type (defect
fix, performance, review/investigation, contested design, fan-out
research — the §2 map) but carries no `Method:` line, post a kanban
comment on it carrying the Method line for the matching playbook. There
is no body-edit command; workers read comments on claim, so the comment
is the routing surface. One backstop comment per task — check the task's
comments first and never duplicate it.

**Cap-overrun check (resolution, amended Nov 2, 2026).** For every
running run, compare elapsed against the task's max_runtime_seconds. A
run past cap whose deliverable has no final report is handled under the
recovery ladder: dead worker → rung (b); alive but no progress → rung
(c). It is named in the run report only as the recovery outcome; its
review happens under the blocked-task step once it lands. **The 50%-of-cap
checkpoint is report-only (Nov 9, 2026 — audit Decision 2): a run is
never killed or re-scoped at 50% for lack of deliverable movement; the
pass records the deliverable state (mtime/size snapshot once the
Decision 5 instrumentation lands) and the run continues. Kills happen
only at the cap, or under rungs (b)/(c) on dead/hung evidence.**

**Compliance pack (Oct 25, 2026).** Once per sweep day (not every run),
run `python3 <box-work>/fleet-compliance.py --days 1` on the box
(source: `~/workspace/checkers/fleet-compliance.py`). It flags SILENT EXITs
(finished runs with no close-out acknowledgment — calibrated definition:
no comment at/after run end by any author and no result on the task; the
Wave 1 failure shape), restate-first misses, and deliverable-first
timing. Name new silent exits in the run report; the weekly count goes
to the fleet-reliability audit. Calibrated baseline (Oct 25): 5 silent
exits in 126 finished runs over 3 days. Checkers flag, Reviewer judges —
a flag is a prompt to verify, never a verdict by itself.

**Board-change digest.** Diff the fresh snapshot against the stored one —
status transitions, board counts, new open PRs (number, title, branch) on
either repo, engine main head changes. Real transitions fold into the run
report; a digest with no transitions and no actions is a silent run.

**Failure ledger.** `~/workspace/procedures/failure-ledger.md`
— read its header for the recording rule and F1–F7 classes before editing.
A review that brings a lineage to 2 strikes opens an entry (lineage + task
ids; run ids, outcomes, caps; failure-mode class; root cause if the
evidence names it, otherwise "unknown" plus the probe that would find it;
the corrective change made). When a lineage with an open entry resolves —
successor completes, escalation closes, the operator kills it — close the entry
with root cause, corrective change, outcome. A strike requires no proven
deliverable: check first whether the run actually finished (a reaping
artifact is F6, not a strike). Keep the ledger's counts section current.
Ledger edits ride along with the review; they are not a separate report.
Every entry also carries the classifier cause class (from the
improvement-loop duties above) beside its F-class: F-class says how it
failed, cause class says whose move it is next.

**Hard limits.** Never merge anything (PR reviews are verdicts posted as
comments only, and only when a task asks for one); never delete branches,
listings, or data; never modify live profile configs; never re-dispatch a
blocked task unchanged — sole exception: a classifier `infrastructure`
verdict re-runs the task as-is under the improvement-loop duties, with
the cause recorded; never author a successor that would be a lineage's
4th attempt; max 2 reviews per run.

**Bookkeeping.** Append a short entry to `~/memory/YYYY-MM-DD.md` (daily
log). Never edit MEMORY.md.

### 5d. Reliability-stack authoring rules (Nov 15, 2026 — operator approval of the community-shortlist program, plan: `~/workspace/procedures/fleet-reliability-stack-plan-2026-11-15.md`)

- **Goal-mode for open-ended cards.** A card whose work is open-ended — research, investigation, multi-step builds without a single mechanical deliverable — is created with `--goal` and an explicit `--goal-max-turns` (default 20 is a floor, not a target; size it like a cap). The goal judge loop checks the run against the card body after each turn and blocks the card instead of letting it exit silently. The judge slots (`auxiliary.goal_judge`, `auxiliary.goal_judge`) are routed to generalist profile's big-context endpoint (local-qwen-27b-q8-generalist profile) in every profile config since Nov 15, 2026 — never leave a goal card's judge on the worker's own model. Small mechanical cards stay plain: the §4 verifier-first gate already covers them, and a judge adds nothing there.
- **Strike-2 model override.** Canonical policy lives in §5c
  ("STRIKE-2 MODEL ESCALATION"); this bullet is the goal-mode
  application. At strike 2, the successor's material change may be a
  model pin instead of (or alongside) a re-scope: `--model
  local-qwen-27b-q8-generalist profile --provider custom:qwen27b-generalist profile-local` at
  creation, or `hermes kanban set-model <id>` on an existing card.
  Name the pin in the successor comment as the material change
  ("strike-2: pinned to generalist profile endpoint for context headroom"). The
  override buys context and a cleaner quant, not a smarter model —
  reach for it when the failure shape is context-bound (drift, lost
  thread late in long runs), not for scope failures. The §5c default
  pin is `qwen3.8-27b-build profile` (probe-validated, t_xxx); the generalist profile pin
  here is the context-bound alternate — name which pin and why.
- **Completion contracts on PR cards (mechanized Nov 15, 2026 — agent-checkpoint 0.6.0 contract gate ARMED fleet-wide).** Every card whose deliverable is a pull request carries a `Contract:` line in its body: `Contract: <owner/repo> PR #<n or "on creation">; required checks: <names>`. The plugin now refuses `kanban_complete` itself while the named PR's required checks are not all green on the current head (red, pending, or no result on the current head all refuse; any gh error fails open with a "not verified" comment on the task). Proofs on checkpoint-test Nov 15, 2026: RED (PR #661, signal FAILED) refused with the check named; GREEN (PR #656, both named checks SUCCESS) completed clean. Reviewer's review still enforces the same rule as the second witness: a PR card is never completed on red, pending, or stale head evidence, and a green sibling PR never substitutes. This authoring half is what makes the gate work — a PR card without a `Contract:` line gets no gate, so the line is required, not optional.
- **Tool-menu trimming trial (scheduled, not yet live).** A 7-day trial trims build profile's profile toolsets to a named subset, starting after the endpoint grammar probe (fleet-reliability plan WS4) lands. The exact trim list gets recorded in this section BEFORE the config change, and the trial is measured at the weekly scorecard (build profile first-run success + tool-call failure flags vs the fleet). Do not trim any profile's toolsets outside this trial until it reads out.
- **Plan-review gate for large tasks (Nov 22, 2026 — top-5 adoption plan item 5; research G2/G3).** For tasks above the large threshold, the author first creates a **plan card**; **muse** reviews the plan before the build card is created. Today review happens only after completion — this adds the cheap gate before the expensive run. Evidence: the best-documented community fleet inserts a plan reviewer from a different model family to break correlated errors; BOBA-Bench's cheapest measured win was one feedback round naming the failing check (chain completion 51% → 59%).
  - **Threshold (named in the existing size terms):** a task is "large" when its human-equivalent estimate **exceeds 15 minutes** — the lower edge of the 15–30-minute ceiling-exception band that `check-task-size.py` already gates on. No new threshold: the band is the signal. A task estimated at 15 minutes or under skips the gate.
  - **Plan-card shape (the card body carries these five, in order):** (1) **finding** — the finding, audit line, or failure-ledger entry the work answers, quoted or linked; a plan with no finding gets sent back; (2) **approach** — the steps, in order, with the deliverable named first (deliverable-first applies to the plan card too); (3) **files** — every file the build will create or touch, by path; (4) **risks** — what could go wrong and what the fallback is; (5) **checker** — the mechanical verifier command, written out, that the build card will carry on its `Verifier:` line.
  - **Who reviews:** **muse** — a different model family from the Qwen workers, so the review breaks correlated errors rather than repeating them. The review is a muse-direct (Reviewer) pass: the plan card is assigned to muse, the review lands as a comment on the plan card, and the plan card is completed only on APPROVED. The sweep never reviews a plan card; review-before-build is muse's lane.
  - **What the review checks (all three, in the comment):** (a) does the plan answer the finding — the approach's steps must trace to the finding, not to a neighbouring problem; (b) is the checker real — the named verifier must be a runnable command against the named deliverable (a grep over a file that will exist, a script that exists or that the plan creates, a pytest invocation — not a vague "verify manually"); (c) is the size honest — the estimate must fit the steps (a 5-step plan with a 2-hour estimate, or a 20-file change estimated at 15 minutes, gets sent back with the size question named). Verdict is one word in the comment — **APPROVED** or **CHANGES** — with the failing check named when it is CHANGES.
  - **How the build card references the approved plan:** the build card's body carries a `Plan:` line — `Plan: t_<plan-card-id> (reviewed by muse, APPROVED)` — and the plan card is linked as the build card's parent (`hermes kanban link <plan-id> <build-id>`), so the chain is visible on the board. No build card is created before its plan card is APPROVED and done. If the build discovers the plan was wrong, the worker reports it in the build card's summary comment (plan defect, not silent deviation) and the plan card is reopened for a re-review rather than edited in place.
  - **Pilot:** the next large task authored after this rule lands goes through the plan-review gate; the pilot is recorded in the adoption plan (item 5 note) as PILOTED with the plan-card id, or ARMED with the trigger if none is authored yet. No sweep or checker-script change in this step — the gate is an authoring rule; mechanical enforcement is a later step if the pilot proves value.

### 5e. Skill routing — name the skill in the brief (Nov 20, 2026; operator approval of the skill-library plan)

Evidence (skill-usage audit, Nov 20, 2026): of the last 300 task bodies, ZERO instructed the worker to load a skill. Kanban workers follow the brief literally; skills load only when the model spontaneously matches an index description, which is weak on 27B models. Result: 72 installed skills never viewed in ~6 months of transcripts while a small core carries the work. Routing fixes the findability problem at the channel workers actually obey — the brief.

Rules:
- Every brief carries at most one routing line, naming 0–2 skills: `SKILL ROUTING: Before starting, load skill <name> via skill_view.` Name a skill only when its method changes how the work is done — never as decoration.
- Name only skills in the assignee's HOT set (indexed in their profile). Cold-tier skills are named by file path instead (see triggers below).
- kanban-task-execution is auto-loaded by the harness at kanban session start — never name it.
- The distiller and any successor authoring inherit the parent brief's routing line unless the failure cause says the skill itself misled the run.

Routing table (family → skill; audit usage in parentheses):
- Bug fix / code repair → `pstack-bug-fix` (73 sessions, all profiles)
- PR-shaped work → `github-pr-workflow`; engine-state work → `engine-operations`
- Verification / audit → `compact-verification-output`; authoring a new checker → `pstack-create-verification-skill`; build-profile contract checks → `ad-hoc-verification-contracts`
- OKF doc drafting → `okf-mcp-hub`; knowledge capture (build profile) → `okf-knowledge-capture`
- Domain-operations work → the domain-operations skill (the research profile's copy is the used one)
- Domain page/report work → the profile's domain build skill
- Long or handoff-shaped work → `session-state-handoff`
- Prose a human will read → `pstack-in-your-own-words`
- Stress-testing a plan or claim → `pstack-interrogate`
- Iterative loop work → `pstack-loop-discipline`

Cold tier (`~/.hermes/skills-cold/<profile>/…`, moved Nov 20, 2026): 72 never-viewed skills sit outside the index, still on the box. A brief names one by path (`read_file` on its SKILL.md) when its trigger fires:
- vLLM endpoint/node trouble → the build profile's `vllm-node-operations` (the three cold variants were merged into this one canonical skill Nov 20, 2026; until that merge task lands, the three sources sit in skills-cold/<profile>/)
- Profile behaving strangely → cold `hermes-profile-audit` / `hermes-profile-audit-and-prune`
- Gateway lifecycle work → `hermes-gateway-lifecycle-ops` stays HOT on orchestrator (insurance, 1 view — the trigger is a dead gateway)
- Hermes TUI problems → cold `debugging-hermes-tui-commands`
- Everything else cold: name by path when a task genuinely matches the skill's title; the monthly audit (cron `skill-library-monthly-audit`) re-checks usage and applies the sunset rule — a skill with zero views 90+ days after minting drops to cold automatically; a cold skill that gets routed and used returns to hot at the next audit.

### 5f. Generalist profile adaptive routing — shape v1 + decomposition loop (Dec 4, 2026 — operator decision, plan: `~/workspace/procedures/plan-generalist-adaptive-routing-2026-12-04.md`)

Generalist profile gets real tasks cut to a tightened shape, and the shape itself is the experiment — every failure produces a smaller, better-cut successor on Generalist profile, not an escalation away from Generalist profile. This supersedes the Generalist profile workload test's Phase 1/2 (head-to-head + batch-leg validation); the Phase 0 census stands as evidence.

- **Generalist profile shape v1 (the starting cut):** one deliverable file per task; runtime cap 45 min (2700s), not the fleet-standard 2h; enumerated step checklist in the body, one write to the deliverable after each step; mechanically checkable (a named verifier/checker the worker runs before closing); no mid-run external dependency (no browser, no merges, no sends, no waiting on another task or service); concurrency one Generalist profile worker at a time. DELIVERABLE-FIRST + REPORT-BEFORE-TIMEOUT (at 80% of cap) + RECORD-FIRST clauses, as standard. Fixture/setup work is staged before the task is authored, never discovered mid-run.
- **Cap exception:** the 2700s cap is the operator's explicit call for this shape (Dec 4, 2026 decision) — the §5 2h floor is explicitly excepted here, and the exception must be recorded in the task body naming the decision + plan, so the authoring checker FAIL on the cap reads as the documented override, not a decompose signal.
- **The decomposition loop:** on a Generalist profile FAIL or timeout, the successor is smaller along a named axis and stays on Generalist profile: fewer work units per task, or a stage split (setup / execute / verify become separate tasks), or a shorter cap with a mid-task checkpoint write. Each successor's body names the shape version and what changed from the parent ("v2: sites 6 → 3, cap 2700 → 1800, because v1 timed out at step 4"). Shape versions are recorded in the plan file's Shape log.
- **Floor rule:** a task already at the floor (single step, cap ≤15 min) that fails twice escalates to `muse` with its full shape history. That escalation is the signal a work class does not fit Generalist profile at any size — data, not defeat.
- **Generalist profile strike accounting:** the sweep counts shape versions attempted, not raw failures, for routing decisions on Generalist profile tasks. A v1→v2→v3 lineage is the method working, not a 3-strike escalation. The floor escalation above is the only Generalist profile path to muse.
- **Guardrail:** Generalist profile's leg is shared with interactive traffic (bounded max-num-seqs). Interactive-leg TTFT p50 sustained above ~2× the 0.85s baseline pauses new generalist-profile task intake (an existing run finishes).
- **First feed:** bounded, verifier-decisive, fixture-staged, single-purpose work (trace/eval authoring, small builds, verify-class pieces) feeds the generalist profile under this shape. When a program-level cap stops a work class (e.g. a trace-manifest ceiling), that stop is recorded here with its date and the feed switches to the next bounded class — never author into a capped class or a paused profile.
- **Variant allocation (collision fix):** generated variant codes are globally unique across ALL profiles — a deliverable dir named only by code carries no profile prefix, so a reused code overwrites another profile's work. Never hand-pick or continue a sequence from a snapshot. Allocate immediately before authoring with the allocator tool (`~/workspace/bin/variant-alloc.py next N`), verify its check command prints OK, and post-create confirm exactly one live task per code (archive duplicates, keep earliest). Successor codes (code + suffix, setup-only) reuse the lineage dir intentionally and are exempt.

### 6. Priority and assignee

```bash
--priority 10    # Urgent, do first
--priority 5     # Normal
--priority 1     # Whenever
```

Claims are processed `ORDER BY priority DESC, created_at ASC`. Assignees are your Hermes profile names (e.g. research, writing, build, generalist, reviewer). Assign `none` to leave unassigned for anyone to claim.

### Diversify assignees — don't default everything to one profile

The dispatcher works each profile's queue serially. Piling tasks on one profile
serializes work that could run in parallel. Pick the assignee by fit:

- **research profile** — research, competitive analysis, market scans, outreach drafts
- **writing profile** — content writing, copy, documentation, FAQ/marketing pages
- **build profile** — technical build, code, forms, infrastructure, debugging
- **generalist profile** — generalist, steering-loop tests, anything cross-cutting; has arena + swarm
- **reviewer** — review/verification passes, research synthesis (via the inbox watcher)

When tasks are independent, spread them across profiles so they run concurrently.
When tasks are a chain (B depends on A's output), assign the same profile or use
`--parents` so the dispatcher orders them.

## Scoping for One-Shot Workers

### Decompose ambiguous work into chained tasks

One-shot workers can't ask "which approach do you want?" mid-task. So don't give them tasks that require mid-task decisions. Break them:

```
Task A (research):  "Survey 3 approaches for X, list pros/cons of each"
Task B (decide):    YOU or Reviewer picks the approach (not a kanban task)
Task C (implement): "Implement approach 2 from task A's findings"
Task D (review):    Reviewer pattern (see below)
```

Use `--parent <id>` at creation or `kanban link <parent_id> <child_id>` to chain. The child won't dispatch until the parent completes.

### What's too big — the sizing standard (Oct 22, 2026; from the task-decomposition research, `~/workspace/procedures/research/report.md`)

the operator's call Oct 22: monolithic tasks are too much for the agents. The research (METR time horizons, Anthropic harness + multi-agent posts, Cognition, Google agent-scaling study, MAST failure taxonomy, HumanLayer 12-Factor) backs him. Author by these rules:

- **One task = one deliverable, one owner, one writer.** Never bundle research + implement + test + report in one task — split into artifact-chained children (parent links). If the body joins two deliverable types with "and also", split it.
- **Size: human-equivalent time is the primary measure (tightened Oct 25, 2026).** Author pieces a competent human could finish in **10–20 minutes**; **hard-split anything over ~30 minutes human-equivalent**. Agent turns stay a backstop: 20–40 turns targeted, progress signal at ~20 turns (deliverable file updated, or a comment), remainder re-scoped if it still looks big at ~60 turns. **The 90-turn agent cap is a safety net, never a budget — never author a task expected to need it.** Why the change: the Oct 25 evidence review (`~/workspace/procedures/research/report.md`) found METR's measured 80%-success horizons for open-weight models are 1–12 minutes of human-equivalent work and no 27B model has a published horizon at all — the old ~45-minute authoring target was a frontier-model extrapolation. The fleet's own curve gets fitted from estimate-vs-actual logging (below) and supersedes these interim numbers when ~100 tasks are on record.
- **Scope guardrails:** ≤~5 files to edit (reads unrestricted); **3–5 acceptance criteria, each binary and machine-checkable, with the exact verification command named in the body** ("`pytest tests/test_x.py -q` passes" — never "tests pass").
- **Done is a gate, not a claim:** the named verification command must actually run inside the task's own run, output attached; code also gets a fresh-context verifier re-run (Reviewer Pattern below). "Wrote code, never ran the tests" is a verification-system failure (MAST), designed out at authoring time.
- **Phasing for anything larger:** Research → Plan → Implement as separate chained tasks, artifact + fresh context per phase. Bug fixes go test-first: the failing test is written and *seen to fail* before any fix code.
- **WIP = 1 task per agent.** Fleet concurrency is set by Reviewer's review capacity, not by open slots: if 2+ tasks are waiting on verification, new implementation work waits — agents pull rework/verification first. Parallelize reads (research, diagnosis) freely; serialize writes — never two agents editing the same item or overlapping files.
- **Stall definition:** no progress signal (diff, test run, deliverable update, criterion completed) for ~15–20 turns = stall → interrupt, snapshot, diagnose: repeated action/error = loop (kill, re-scope); slow-but-real progress = split the remainder. Pairs with §5: the deliverable file IS the signal.
- **Retry ladder:** fix in place (≤3 consecutive errors) → re-scope with something material changed → escalate to Reviewer with artifacts. **Never re-dispatch an unchanged failed task** — failures are mostly task-determined (attempt correlation 0.68–0.87). Max ~3 agent-runs per task, then Reviewer reviews before any further spend. **Advisor consult at the second failure (tightened Oct 25, 2026):** when a task fails its second attempt — or repeats the identical error once — the next step is a Reviewer consult (stronger-model advisor over the worker's artifacts) before any third run is authored; evidence: Anthropic's advisor-strategy eval (small executor + strong advisor roughly doubled browse-task success at lower cost) and the Google/MIT finding that centralised validation cuts error amplification ~4× (17.2× → 4.4×).
- **Calibration (fleet data, Oct 22, 2026):** the fleet's own history now backs the defaults. From 127 first attempts (Oct 19–22, full table: `~/workspace/procedures/fleet-calibration-bootstrap-2026-10-22.md`): short tight specs (≤341 chars) complete first-try **80%**; runs finishing <15 min **78–82%**; everything 15 min–2h sits at 35–46%; 2h+ ~29%. 69% of first-attempt wins finish ≤40 min. **The authoring test (updated Oct 25, 2026): "could a competent human do this piece in 10–20 minutes, and is it one deliverable?" If either answer is no, split it.** (Supersedes the earlier ~45-minute test, which the Oct 25 evidence review showed was calibrated to frontier models, not this fleet.) Caps ≤30 min time out 67–86% — the 2h cap floor stands as headroom, never as the size. Still open: no per-run turn/token counts exist yet (instrumentation tasked to build profile Oct 22, parented on the cap-reap diagnosis); with ~30–50 instrumented tasks the turns curve becomes a one-query re-run of the calibration.

- **Family prefix on every title (Nov 3, 2026; the operator's W44 decision).** Every fleet task title starts with its cost-report family prefix — `verify-`, `port-`, `gardener-`, `skillforge-` (the verification-skill creation chains), or `ops-` (recurring operational checks). The prefix is the tag the weekly cost report classifies on; an untagged title falls into `unclassified`, the hiding place that burned two straight weeks over the 1M tokens/proven line before it was named. No tag, no dispatch: `check-task-size.py --title "<the title>"` FAILs an unprefixed title, and Reviewer does not create one. Chain steps carry the family prefix too, not just the root — classification reads each run's own task title. Registry lives in AGGREGATION.md §1 / ECONOMICS.md §3 (box, pt3-economics) and is mirrored in the checker; keep them in sync. Companion rule, same decision: **child caps at half the parent** — any task decomposed into children gives each child a `max_runtime_seconds` at most half the parent task's cap, in any family (ECONOMICS.md §4 as amended; enforced at Reviewer's review). **Floor override (Nov 9, 2026 — audit Decision 1): the 2h floor wins over the half-parent rule — a child's cap is the greater of half the parent's cap and 2h.**
- **Generation tasks chain by artifact (Oct 25, 2026; origin: the Wave 1 verify-skill builds).** A task that GENERATES a multi-artifact deliverable (a skill, a tool, a package: code + docs + evidence + commit) is never authored as one shot, however clean its criteria look — the Oct 24 verify builds each carried only 4 criteria and still died at the 2h cap twice with no report, because artifact count, not criterion count, was the real size. Default shape: chained pieces, one artifact each (A1: core artifact only, exists + smoke check → A2: its proof, live run + adversarial + evidence → B: docs/map → C: end-to-end drive + assemble + commit), **2h caps** (the 1h piece caps this rule originally carried were retired Nov 9, 2026 — audit Decision 1; the floor binds chained pieces too). **Mechanical gate: run `check-task-size.py` (beside this skill) on every task body before `hermes kanban create` — a FAIL means decompose first.** The only override is the operator's explicit call, recorded in the task body. **Amendment (Oct 25, 2026, evening):** piece A as first defined here ("core artifact + its proof") went 0-for-3 on worker completions across the Wave 1 verify builds — engine A finished Reviewer-direct, console A/A2 and sovereign A all timed out — because writing a program from scratch and proving it live are each a session-sized piece for the fleet models. Build and proof are separate pieces now (A1/A2 above), and the checker FAILs a body that bundles them without a sub-piece marker.

- **Evidence update (Oct 25, 2026 — from the task-sizing evidence review, `~/workspace/procedures/research/report.md`; the operator asked for the standard to be held to published evidence).** The six core practices were each checked against controlled studies and kept; these refinements ride along:
  - **Verify every ~10 dependent steps.** End-to-end success compounds per step (p^n: 80% over 20 unverified steps needs ≥98.9%/step). Splitting alone does not beat the math — it pays only through a verification gate + per-piece retry + fresh context. A body whose plan runs >~10 dependent steps without a named mechanical check is a sizing smell; name the step-boundary verification in the body.
  - **Criteria are pre-registered and not worker-editable.** The author writes the 3–5 binary criteria before the run; the worker may not edit, weaken, or reinterpret them (SWE-ABS: strengthened tests retroactively rejected ~20% of "passing" patches). Code tasks carry **two** named commands: the success command and a **regression (pass-to-pass) command**; the reviewer re-runs both in fresh context and attaches raw output (TDAD: naming exactly which tests a change affects cut regressions 6.08% → 1.82%; generic "write tests first" instructions alone made regressions worse).
  - **Chains stay sequential and short.** ≤~6 verified pieces per parent goal before a Reviewer re-plan checkpoint (0.9^6 ≈ 53% even at strong per-piece reliability). Never parallelise sequential build work into multi-agent fan-out — measured −39…−70% on sequential tasks (Google/MIT scaling study); parallel is for independent reads/research only.
  - **Checkpoints belong at verified boundaries.** The primary state-persist trigger is a verified segment boundary (a piece proven, a check green); the agent-checkpoint plugin's 50%/80%-of-budget fires are the backstop for runs that never reach a boundary. The 50/80 timing itself is unmeasured anywhere in the literature — flagged, not hidden. A checkpoint/state file must carry: what's proven, **failed approaches**, the exact commands run with their last outputs, and the git hash.
  - **Every body carries a human-equivalent estimate** ("Human-equivalent estimate: ~N min") and reviews log actual agent time + turns against it. This log is the raw material for the fleet's own success-vs-length curve — the single highest-value measurement per the review, because no published 27B curve exists to borrow. Fit after ~100 tasks; the fitted curve then replaces the interim 10–20-minute default.
  - **Estimates are multiplied ×3 at authoring (Nov 9, 2026 — kanban audit Decision 3).** The audit fitted the curve from 133 done tasks: median overrun 3.28×, mean 4.22×, p90 8.22× (verify worst at 8.61×). Every body therefore carries a second line: "Fleet-adjusted estimate (×3): ~3N min agent time." Sizing judgments (does this piece fit its cap, should it split) are made against the ADJUSTED figure, never the raw human-equivalent. `check-task-size.py` prints the adjusted figure and FAILs a stated cap below it. Reviewer re-fits the multiplier from the log quarterly (first re-fit Feb 2027).

### Operational gates (Oct 22, 2026 — enforced by Reviewer + the task watch)

The authoring rules above only work if the board is run by them:

- **WIP = 1 per agent, review queue caps dispatch.** If 2+ completed tasks are waiting on Reviewer's verification, no new implementation task is authored or promoted for that line of work — the next task authored is rework or verification. The watch counts tasks in `review` plus completions Reviewer hasn't verified yet.
- **Stall is a progress signal, not a heartbeat.** A run is stalled when its deliverable file hasn't changed, no test/command output has appeared, and no criterion has completed for ~15–20 turns of activity (or ~30 min of wall time on a running task) — even if heartbeats are fresh. Response: snapshot the deliverable + log tail, then diagnose loop vs slow progress before touching the run.
- **Retry ladder is a gate, not advice.** A task at 3 agent runs is done spending: it gets blocked pending Reviewer's review, and any further attempt must name the material change (narrower scope, different evidence, a split) in the task or in Reviewer's unblock comment. The watch flags any ready/running task with ≥3 runs that lacks that gate.
- **Caps are enforced by hand until the dispatcher fix lands.** Runtime caps are not reaped by the dispatcher (defect found Oct 22; diagnosis tasked). Reviewer and the watch track elapsed-vs-cap on every running task; a run past cap with no final report on file is a failed run.

```
Too big:   "Build the quote calculator"
Right:     "Design quote calculator pricing logic (decision doc)"
           "Implement quote calculator frontend"
           "Write quote calculator validation tests"
```

### What's too vague

```
Too vague: "Improve the site"
Too vague: "Research the market"
Scoped:    "Audit example.com homepage for positive-voice violations, list each with suggested rewrite"
Scoped:    "Find 5 Boise-area businesses that dispose of IT equipment, record name + contact + estimated volume"
```

### Chat-first for fuzzy, kanban for crisp

the operator's Oct 19, 2026 decision: **don't force ambiguous work into one-shot tasks.**

- **Fuzzy** ("what should our pricing strategy be?", "which framework should we use?") → talk it through with the agent in Telegram first, *then* write the kanban task with the decided approach baked in.
- **Crisp** ("draft the page", "research these 10 companies", "fix this bug") → straight to kanban.

## Reviewer Pattern (DEFAULT)

Made standard Oct 19, 2026. Every completed task goes through verification before it's truly done.

### The loop

```
Worker completes task → hands to reviewer (reviewer/muse)
  → Reviewer checks deliverable against acceptance criteria
  → PASS: mark done
  → FAIL: request changes with specific feedback
```

### Setting up the handoff

**Option A — Native review flow** (preferred for agent-to-agent):

```bash
# Worker (or you) moves the task to review state
HERMES_HOME=<box-hermes-home> hermes kanban request-review <id> \
  --reviewer muse \
  --summary "Pricing page drafted at <path>. Verified: 0 banned words (grep), all 6 pricing decisions covered."
```

The `--reviewer` flag reassigns to the reviewer profile. Reviewer's inbox watcher picks up tasks assigned to `muse`/`reviewer` and routes them for verification.

**Option B — Direct assignment:**

```bash
HERMES_HOME=<box-hermes-home> hermes kanban assign <id> muse
HERMES_HOME=<box-hermes-home> hermes kanban comment <id> "Ready for review against acceptance criteria in the task body."
```

### What "verified" means

Verification is **mechanical, not vibes**. The reviewer must:

1. Read the acceptance criteria from the task body
2. Check each criterion against the actual deliverable (open the file, run the grep, visit the URL)
3. Confirm or reject with specifics

```bash
# See what the worker actually did
HERMES_HOME=<box-hermes-home> hermes kanban log <id>

# Read the full task with comments
HERMES_HOME=<box-hermes-home> hermes kanban show <id>
```

**Reject with specifics**, not "looks off":

```
Bad:  "Can you improve this?"
Good: "AC #3 fails: found 'don't' on line 14 and 'no hidden fees' on line 31. Rewrite those two sentences in positive voice."
```

Use `request-changes` for the native flow, or comment + reassign for the direct flow.

## CLI Reference

All commands run on the Hermes box. From this VM, prefix with the SSH helper:

```bash
# The pattern for every command below:
<ssh-helper> 'HERMES_HOME=<box-hermes-home> hermes kanban <command>'

# Shorthand used in this skill (assumes you're ON the box):
export HH='HERMES_HOME=<box-hermes-home> hermes kanban'
```

### Create

```bash
$HH create "Task title" \
  --assignee generalist profile \
  --priority 5 \
  --body "Full task body with context, constraints, and ACCEPTANCE CRITERIA." \
  --parent <task_id>          # optional: chain after another task
  --max-runtime 2h            # REQUIRED on every task (Nov 10, 2026): author an explicit cap; the core 4h default is a backstop, never the plan
  --idempotency-key "slug"    # optional: prevent duplicates on retry
```

### Inspect

```bash
$HH list                                    # all tasks, priority-sorted
$HH list --assignee generalist profile                    # one worker's tasks
$HH list --status ready                     # filter by status
$HH list --status blocked                   # what's stuck
$HH show <id>                               # full task + comments + events
$HH log <id>                                # worker's run log (tool calls, output)
$HH log <id> --tail 2000                    # last 2KB of the log
$HH stats                                   # counts by status + assignee
```

### Manage

```bash
$HH comment <id> "Note for the worker or reviewer"
$HH assign <id> generalist profile                        # (re)assign to a profile
$HH assign <id> none                        # unassign
$HH link <parent_id> <child_id>             # child waits for parent
$HH unlink <parent_id> <child_id>           # remove dependency
$HH promote <id>                            # todo/blocked -> ready (recovery)
```

### Finish

```bash
$HH complete <id> --result "Did X, Y, Z"
$HH complete <id> --result "Summary" --metadata '{"files_changed": ["a.md"], "tests_run": 3}'
$HH block <id>                              # stuck, needs human input
$HH request-review <id> --reviewer muse --summary "What was done and how it was verified"
$HH archive <id>                            # done and filed away
```

### Task states

| Status | Meaning |
|--------|---------|
| `todo` | Created, not yet dispatched |
| `ready` | Ready for a worker to claim |
| `running` | Claimed, worker active |
| `review` | Implementation done, awaiting reviewer |
| `done` | Completed and accepted |
| `blocked` | Stuck, needs human input |
| `scheduled` | Parked for later (time-based, not input-based) |
| `triage` | Needs spec work before it's actionable |
| `archived` | Filed away |

## Anti-Patterns

What produces bad results, with fixes:

**1. Vague tasks**
```
Bad:  "Improve the site"
Fix:  "Audit example.com/services for positive-voice violations; list each violation with line number and suggested rewrite"
```

**2. Missing acceptance criteria**
```
Bad:  Body describes the work but never says what "done" looks like
Fix:  Always include an ACCEPTANCE CRITERIA section with checkable statements
```

**3. Mid-task decisions**
```
Bad:  "Pick the best approach and implement it"
Fix:  Split: task 1 researches approaches, YOU pick, task 2 implements the pick.
      (No steering exists yet — workers can't ask mid-run.)
```

**4. Multiple deliverables in one task**
```
Bad:  "Write the pricing page, the FAQ update, and the email announcement"
Fix:  Three tasks, chained with --parent. Each gets its own acceptance criteria.
```

**5. Assuming shared context**
```
Bad:  "Update it with the new numbers" (which file? which numbers?)
Fix:  "Update <box-hermes-home>/kanban/workspaces/t_xxx/pricing.md: change pickup fee from $75 to $100 in all 3 places it appears"
```

**6. No deliverable location**
```
Bad:  "Research competitors" (where does the research go?)
Fix:  "Save findings as competitors.md in the task workspace, one section per company: name, URL, pickup pricing, notes"
```

**7. Timed run with no report deadline**
```
Bad:  "--max-runtime 2h" and a body that only describes the end state — the
      worker goes heads-down, the reaper fires at 2h, and two hours of
      findings vanish unwritten.
Fix:  Every capped task carries both §5 clauses: DELIVERABLE-FIRST (skeleton
      file is the worker's first action, findings written as found) and
      REPORT-BEFORE-TIMEOUT (final report + summary comment by 80% of the
      cap, done or not, INCOMPLETE reports included). Size the task to fit
      ~40 of the worker's ~60 steps, or split it.

## Program instance: the SEO / AI-visibility task standard (Nov 7, 2026)

The multi-site SEO / AI-visibility program runs under a standardized task
shape defined in `~/workspace/procedures/seo-program/TASK-STANDARD.md` — the program
instance of this skill's doctrine. It fixes one field order (objective →
deliverable → context pointers → pre-registered criteria → size → 50%
report checkpoint → the two §5 clauses → Reviewer's verification), two size
buckets in human-equivalent minutes (S = 10–20, M = 20–30 hard ceiling,
split above 30), **the 2h cap floor** (the Nov 7 measurement regime's
40m/60m caps were ended by the Nov 9, 2026 kanban audit, Decision 1 —
measured at 11% completion), a report-only checkpoint at 50% of cap
(audit Decision 2 — the old kill rule is retired), and a PASS/FAIL
first-judgment rubric.
Every program task is logged in `~/workspace/procedures/seo-program/fleet-measurement.csv`,
the audit's dataset. Author program tasks from that standard; this skill's
general rules (one deliverable, copy-brief gate, family prefixes, retry
ladder, review flow) still govern everything the standard does not name.
```
