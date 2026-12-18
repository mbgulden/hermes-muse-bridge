"""Tests for the fleetops failure-cause classifier (fleetops/classifier).

Run (pristine leg — the verifier runs both legs from the neutral cwd
/home/ubuntu/work/.verify-cwd with PYTHONPATH set; the import below resolves
the module under test from PYTHONPATH, so the same file tests the pristine
copy and the mutant copy):
    cd /home/ubuntu/work/.verify-cwd && PYTHONPATH=/home/ubuntu/work \
        python3 -m pytest /home/ubuntu/work/fleetops/classifier/tests/test_classifier.py -q
Run (mutant leg):
    cd /home/ubuntu/work/.verify-cwd && PYTHONPATH=/home/ubuntu/work/trace-farming/shape3-classifier/mutant \
        python3 -m pytest /home/ubuntu/work/fleetops/classifier/tests/test_classifier.py -q

Import mechanism (t_399e9b36): the module is imported as a package,
`fleetops.classifier`, resolved from PYTHONPATH — never from a hardcoded
sys.path insert. The old insert pointed at the pristine fleetops dir and
shadowed every PYTHONPATH, so the mutant leg always loaded the pristine
module. fleetops/ and classifier/ both carry __init__.py in the pristine
tree and in the mutant tree, and tests/ has no __init__.py, so pytest's
basedir insertion (tests/) cannot shadow either package.

Coverage:
  - is_failed_run: failed outcomes vs non-failed, reviewer-FAIL-completed,
    blocked-task-latest, reclaimed
  - classify_run: None for a non-failed run
  - classify_run: infrastructure via reclaimed, dead worker, heartbeat gap,
    and infra text
  - classify_run: task shape via timed-out (no infra text) and blocked cap
  - classify_run: task execution via gave_up, completed-with-FAIL-verdict,
    protocol-violation-with-short-gap
  - classify_run: external dependency via blocked + waiting text, negated
  - classify_run: unclassified via blocked (no signal)
  - classify_failures: split counts over a mixed population
  - first_run_value_success: first-run completion + reviewer PASS counts;
    completion with no verdict counts in neither
"""
import pytest

from fleetops.classifier import classifier as clf


# --- fixtures: synthetic kanban rows (from the module's own shape) -------

def run(run_id, task_id, outcome, **kw):
    row = {
        "id": run_id,
        "task_id": task_id,
        "outcome": outcome,
        "profile": "ned",
        "started_at": kw.pop("started_at", 100),
        "ended_at": kw.pop("ended_at", 200),
        "metadata": kw.pop("metadata", {}),
    }
    row.update(kw)
    return row


def task(task_id, status="done", assignee="ned"):
    return {"id": task_id, "status": status, "assignee": assignee}


def comment(cm_id, task_id, author, body, created_at):
    return {"id": cm_id, "task_id": task_id, "author": author, "body": body, "created_at": created_at}


R1 = run("r1", "t1", "crashed")
T1 = task("t1")


# --- is_failed_run --------------------------------------------------------

def test_is_failed_run_crashed_is_failed():
    # crashed outcome: a failed run on its own.
    assert clf.is_failed_run(R1, T1, [R1], []) is True


def test_is_failed_run_timed_out_is_failed():
    r = run("r1", "t1", "timed_out")
    assert clf.is_failed_run(r, T1, [r], []) is True


def test_is_failed_run_gave_up_is_failed():
    r = run("r1", "t1", "gave_up")
    assert clf.is_failed_run(r, T1, [r], []) is True


def test_is_failed_run_blocked_outcome_failed():
    r = run("r1", "t1", "blocked")
    assert clf.is_failed_run(r, T1, [r], []) is True


def test_is_failed_run_reclaimed_is_failed():
    r = run("r1", "t1", "reclaimed")
    assert clf.is_failed_run(r, T1, [r], []) is True


def test_is_failed_run_completed_without_verdict_not_failed():
    r = run("r1", "t1", "completed")
    assert clf.is_failed_run(r, T1, [r], []) is False


def test_is_failed_run_completed_with_reviewer_fail_is_failed():
    # A completed run whose deliverable earned a reviewer FAIL is failed.
    r = run("r1", "t1", "completed")
    cm = comment("c1", "t1", "jimmy", "VERDICT: FAIL -- missing output", 300)
    assert clf.is_failed_run(r, T1, [r], [cm]) is True


def test_is_failed_run_completed_with_worker_fail_claim_not_failed():
    # A FAIL verdict authored by the task's own worker never counts.
    r = run("r1", "t1", "completed")
    cm = comment("c1", "t1", "ned", "VERDICT: FAIL -- self check", 300)
    assert clf.is_failed_run(r, T1, [r], [cm]) is False


def test_is_failed_run_blocked_task_latest_run_failed():
    # Task sits blocked and this run is the latest non-completed one.
    r_old = run("r0", "t1", "reclaimed", started_at=50, ended_at=60)
    r = run("r1", "t1", "review_requested", started_at=100, ended_at=200)
    assert clf.is_failed_run(r, task("t1", status="blocked"), [r_old, r], []) is True


# --- classify_run: None for a non-failed run ------------------------------

def test_classify_run_non_failed_returns_none():
    r = run("r1", "t1", "completed")
    assert clf.classify_run(r, T1, [r], []) is None


# --- classify_run: infrastructure -----------------------------------------

def test_classify_run_infrastructure_reclaimed():
    # A reclaimed run is an infrastructure failure, whatever follows.
    r = run("r1", "t1", "reclaimed")
    assert clf.classify_run(r, T1, [r], []) == clf.INFRASTRUCTURE


def test_classify_run_infrastructure_crashed_dead_worker():
    r = run("r1", "t1", "crashed", metadata={"worker_dead": True})
    assert clf.classify_run(r, T1, [r], []) == clf.INFRASTRUCTURE


def test_classify_run_infrastructure_crashed_heartbeat_gap():
    # Crash with a long final heartbeat gap: dead/unreachable worker.
    r = run("r1", "t1", "crashed", metadata={"heartbeat_gap_seconds": 1800})
    assert clf.classify_run(r, T1, [r], []) == clf.INFRASTRUCTURE


def test_classify_run_infrastructure_timed_out_infra_text_wins():
    # Timed-out run whose record names an infrastructure cause: infra wins
    # over the default task-shape class.
    r = run("r1", "t1", "timed_out", error="connection refused by endpoint")
    assert clf.classify_run(r, T1, [r], []) == clf.INFRASTRUCTURE


def test_classify_run_infrastructure_crashed_protocol_with_gap():
    # Protocol violation plus a >900s final heartbeat gap: infrastructure.
    r = run(
        "r1",
        "t1",
        "crashed",
        error="protocol violation",
        metadata={"heartbeat_gap_seconds": 1200},
    )
    assert clf.classify_run(r, T1, [r], []) == clf.INFRASTRUCTURE


# --- classify_run: task shape ----------------------------------------------

def test_classify_run_task_shape_timed_out_default():
    # A plain timed-out run with no infra cause in its record: task shape.
    # This is the line the shape-3 mutation plants against.
    r = run("r1", "t1", "timed_out", error="exceeded turn budget")
    assert clf.classify_run(r, T1, [r], []) == clf.TASK_SHAPE


def test_classify_run_task_shape_blocked_cap_burn():
    # Blocked run whose record burns the cap: task shape (no external wait).
    r = run("r1", "t1", "blocked", error="cap exceeded on turn budget")
    assert clf.classify_run(r, T1, [r], []) == clf.TASK_SHAPE


# --- classify_run: task execution -------------------------------------------

def test_classify_run_task_execution_gave_up_default():
    # A gave-up run with no infra cause: the worker ran and failed.
    r = run("r1", "t1", "gave_up", error="could not resolve the issue")
    assert clf.classify_run(r, T1, [r], []) == clf.TASK_EXECUTION


def test_classify_run_task_execution_completed_with_fail_verdict():
    r = run("r1", "t1", "completed")
    cm = comment("c1", "t1", "jimmy", "VERDICT: FAIL", 300)
    assert clf.classify_run(r, T1, [r], [cm]) == clf.TASK_EXECUTION


def test_classify_run_task_execution_crashed_protocol_short_gap():
    # Protocol violation with a small heartbeat gap: task execution.
    r = run(
        "r1",
        "t1",
        "crashed",
        error="protocol violation",
        metadata={"heartbeat_gap_seconds": 60},
    )
    assert clf.classify_run(r, T1, [r], []) == clf.TASK_EXECUTION


# --- classify_run: external dependency --------------------------------------

def test_classify_run_external_dependency_blocked_waiting():
    # A blocked task whose own text waits on an outside reply.
    r = run("r1", "t1", "blocked", error="waiting on Michael's decision")
    assert clf.classify_run(r, task("t1", status="blocked"), [r], []) == clf.EXTERNAL_DEPENDENCY


def test_classify_run_external_dependency_negated_not_external():
    # A record that rules the credential wait out stays blocked/unclassified.
    r = run(
        "r1",
        "t1",
        "blocked",
        error="credentials check: not a credentials issue, cap hit",
    )
    assert clf.classify_run(r, task("t1", status="blocked"), [r], []) == clf.TASK_SHAPE


# --- classify_run: unclassified ---------------------------------------------

def test_classify_run_unclassified_crashed_no_signal():
    # A crash the record cannot support any class for stays unclassified.
    r = run("r1", "t1", "crashed", error="stopped")
    assert clf.classify_run(r, T1, [r], []) == clf.UNCLASSIFIED


def test_classify_run_unclassified_blocked_no_signal():
    r = run("r1", "t1", "blocked", error="stuck")
    assert clf.classify_run(r, task("t1", status="blocked"), [r], []) == clf.UNCLASSIFIED


# --- classify_failures: split counts ----------------------------------------

def test_classify_failures_mixed_population_split():
    # Mixed population: one task per cause class, plus a non-failed task.
    tasks = [
        task("t_infra"),
        task("t_shape"),
        task("t_exec"),
        task("t_ext"),
        task("t_uncl"),
        task("t_ok"),
    ]
    runs = [
        run("r_infra", "t_infra", "reclaimed"),
        run("r_shape", "t_shape", "timed_out", error="turn budget exceeded"),
        run("r_exec", "t_exec", "gave_up", error="no progress"),
        run("r_ext", "t_ext", "blocked", error="waiting on reply"),
        run("r_uncl", "t_uncl", "blocked", error="stuck"),
        run("r_ok", "t_ok", "completed"),
    ]
    comments = []
    # The "waiting on reply" text rides on the blocked task's own run
    # record (the blocked-context read), so no comments are needed.
    out = clf.classify_failures(tasks, runs, comments)
    all_split = out["all_runs"]
    assert all_split["total_failed"] == 5
    assert all_split["counts"][clf.INFRASTRUCTURE] == 1
    assert all_split["counts"][clf.TASK_SHAPE] == 1
    assert all_split["counts"][clf.TASK_EXECUTION] == 1
    assert all_split["counts"][clf.EXTERNAL_DEPENDENCY] == 1
    assert all_split["counts"][clf.UNCLASSIFIED] == 1
    # Five class counts sum exactly to total_failed.
    assert sum(all_split["counts"].values()) == all_split["total_failed"]
    # task-caused share = 2 of 5 failed runs.
    assert all_split["task_caused_share"] == 40.0
    # Every failed run here is a first run.
    assert out["first_runs"]["total_failed"] == 5


def test_classify_failures_first_runs_only_first_attempt():
    # A task that fails twice: only the first run lands in first_runs.
    tasks = [task("t1")]
    runs = [
        run("r0", "t1", "reclaimed", started_at=10, ended_at=20),
        run("r1", "t1", "reclaimed", started_at=100, ended_at=200),
    ]
    out = clf.classify_failures(tasks, runs, [])
    assert out["all_runs"]["total_failed"] == 2
    assert out["all_runs"]["counts"][clf.INFRASTRUCTURE] == 2
    assert out["first_runs"]["total_failed"] == 1
    assert out["first_runs"]["counts"][clf.INFRASTRUCTURE] == 1


def test_classify_failures_empty_population():
    out = clf.classify_failures([], [], [])
    assert out["all_runs"]["total_failed"] == 0
    assert out["all_runs"]["task_caused_share"] is None
    assert out["first_runs"]["counts"] == {c: 0 for c in clf.CLASSES}


def test_classify_failures_profiles_filter():
    tasks = [task("t1", assignee="orchestrator"), task("t2", assignee="sage")]
    runs = [
        run("r1", "t1", "reclaimed"),
        run("r2", "t2", "reclaimed"),
    ]
    # orchestrator folds into fred; filtering on fred keeps only t1.
    out = clf.classify_failures(tasks, runs, [], profiles=["fred"])
    assert out["all_runs"]["total_failed"] == 1
    assert out["all_runs"]["counts"][clf.INFRASTRUCTURE] == 1


# --- first_run_value_success --------------------------------------------------

def test_first_run_value_success_pass_counts():
    # First run completed AND a reviewer PASS verdict: numerator counts it.
    tasks = [task("t1", status="done")]
    runs = [run("r1", "t1", "completed")]
    comments = [comment("c1", "t1", "jimmy", "VERDICT: PASS -- all checks green", 300)]
    out = clf.first_run_value_success(tasks, runs, comments)
    assert out["numerator"] == 1
    assert out["denominator"] == 1
    assert out["rate"] == 100.0
    assert out["done_tasks"] == 1
    assert out["verdict_tasks"] == 1
    assert out["verdict_coverage"] == 100.0


def test_first_run_value_success_no_verdict_counts_in_neither():
    # A completed first run with no reviewer verdict: neither numerator
    # nor denominator (and no verdict coverage).
    tasks = [task("t1", status="done")]
    runs = [run("r1", "t1", "completed")]
    out = clf.first_run_value_success(tasks, runs, [])
    assert out["numerator"] == 0
    assert out["denominator"] == 0
    assert out["rate"] is None
    assert out["verdict_tasks"] == 0
    assert out["verdict_coverage"] == 0.0


def test_first_run_value_success_worker_verdict_ignored():
    # A PASS authored by the task's own worker is not reviewer-authored.
    tasks = [task("t1", status="done")]
    runs = [run("r1", "t1", "completed", profile="ned")]
    comments = [comment("c1", "t1", "ned", "VERDICT: PASS -- self check", 300)]
    out = clf.first_run_value_success(tasks, runs, comments)
    assert out["numerator"] == 0
    assert out["denominator"] == 0


def test_first_run_value_success_fail_verdict_in_denominator_only():
    tasks = [task("t1", status="done")]
    runs = [run("r1", "t1", "completed")]
    comments = [comment("c1", "t1", "jimmy", "VERDICT: FAIL -- incomplete", 300)]
    out = clf.first_run_value_success(tasks, runs, comments)
    assert out["numerator"] == 0
    assert out["denominator"] == 1
    assert out["rate"] == 0.0


# --- Dec 18, 2026 unclassified audit (128 failed first runs) --------------

def test_crashed_managed_worker_lost_is_infrastructure():
    r = run("r1", "t1", "crashed",
            error="pid 521174 exited with code 130 [managed worker lost: "
                  "managed_worker_failed] Worker's last output: 'Session: local-x'")
    assert clf.classify_run(r, T1, [r], []) == clf.INFRASTRUCTURE


def test_crashed_owner_admission_settled_is_infrastructure():
    for bracket in ("owner admission settled interrupted",
                    "owner admission settled failed"):
        r = run("r1", "t1", "crashed",
                error=f"pid 123 exited with code 1 [{bracket}]")
        assert clf.classify_run(r, T1, [r], []) == clf.INFRASTRUCTURE


def test_crashed_kanban_owner_refused_gateway_is_infrastructure():
    r = run("r1", "t1", "crashed",
            error="pid 123 exited with code 1 Worker's last output: "
                  "'Kanban owner refused: Kanban owner silent for 191s: "
                  "Gateway connection failed; no local fallback'")
    assert clf.classify_run(r, T1, [r], []) == clf.INFRASTRUCTURE


def test_crashed_empty_record_stays_unclassified():
    # Known-bad guard: no signature, no class -- never redistributed.
    r = run("r1", "t1", "crashed", error="")
    assert clf.classify_run(r, T1, [r], []) == clf.UNCLASSIFIED


def test_blocked_duplicate_summary_is_task_shape():
    r = run("r1", "t1", "blocked",
            summary="DUPLICATE of t_abc POOL-AO-11 authored by concurrent "
                    "pass; blocked-as-record by stocking driver, do not run")
    assert clf.classify_run(r, task("t1", status="blocked"), [r], []) == clf.TASK_SHAPE


def test_blocked_unsatisfiable_and_kill_rule_summaries_are_task_shape():
    for summary in (
        "Verifier structurally unsatisfiable: fixture GT has 40 items",
        "RUN 1 stopped by agent-checkpoint kill rule (report mode stage 2)",
    ):
        r = run("r1", "t1", "blocked", summary=summary)
        assert clf.classify_run(r, task("t1", status="blocked"), [r], []) == clf.TASK_SHAPE


def test_blocked_review_required_summary_is_external():
    r = run("r1", "t1", "blocked",
            summary="review-required: Step 1 complete, ready for reviewer")
    assert clf.classify_run(r, task("t1", status="blocked"), [r], []) == clf.EXTERNAL_DEPENDENCY


def test_blocked_lack_access_summary_is_external():
    r = run("r1", "t1", "blocked",
            summary="Task references GRO-1 but I lack Linear access")
    assert clf.classify_run(r, task("t1", status="blocked"), [r], []) == clf.EXTERNAL_DEPENDENCY


def test_completed_fail_summary_duplicate_text_stays_execution():
    # Summary shape patterns apply to blocked runs only.
    r = run("r1", "t1", "completed",
            summary="DUPLICATE of t_abc; blocked-as-record, do not run")
    cm = comment("c1", "t1", "jimmy", "VERDICT: FAIL -- duplicate", 300)
    assert clf.classify_run(r, T1, [r], [cm]) == clf.TASK_EXECUTION
