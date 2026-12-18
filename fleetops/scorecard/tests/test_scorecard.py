"""Tests for fleetops.scorecard.

Fixture snapshots are plain row dicts in the classifier's shapes.
The main fixture is hand-computed: every expected number below was
derived from the fixture rows by hand, not from the code. A separate
consistency test pins the scorecard's classifier-backed sections to
the classifier's own output on the same fixture, so the packaged
definitions cannot drift apart.
"""
import json

from fleetops.classifier.classifier import (
    TASK_EXECUTION,
    TASK_SHAPE,
    UNCLASSIFIED,
    classify_failures,
    first_run_value_success,
)
from fleetops.scorecard.scorecard import build_scorecard, render_markdown, task_class

NOW = 1_800_000_000
DAY = 86400


def task(tid, assignee="kai", status="done", completed_at=None, **kw):
    row = {"id": tid, "title": f"fixture {tid}", "assignee": assignee,
           "status": status, "created_at": NOW - 900000,
           "completed_at": completed_at, "body": "fixture body"}
    row.update(kw)
    return row


def run(tid, outcome="completed", profile="kai", rid=1, started_at=NOW - 2000,
        ended_at=NOW - 1000, **kw):
    row = {"id": rid, "task_id": tid, "profile": profile, "status": "finished",
           "outcome": outcome, "started_at": started_at, "ended_at": ended_at,
           "max_runtime_seconds": 7200, "metadata": None}
    row.update(kw)
    return row


def comment(tid, author="orchestrator", body="", cid=1, created_at=NOW - 500):
    return {"id": cid, "task_id": tid, "author": author, "body": body,
            "created_at": created_at}


def md(**kw):
    return json.dumps(kw)


def main_snapshot():
    tasks = [
        task("t_pass", completed_at=NOW - 1000),
        task("t_fail", assignee="george", completed_at=NOW - 1000),
        task("t_nov", assignee="ned", completed_at=NOW - 1000),
        task("t_timeout", assignee="kai", status="blocked"),
        task("t_unclass", assignee="george", status="blocked"),
        task("t_old", assignee="ned", status="blocked"),
    ]
    runs = [
        run("t_pass", rid=1, started_at=NOW - 2000, ended_at=NOW - 1000,
            metadata=md(input_tokens=1_000_000, output_tokens=100_000,
                        total_tokens=1_100_000)),
        run("t_fail", profile="george", rid=2, started_at=NOW - 3000,
            ended_at=NOW - 2000),
        run("t_nov", profile="ned", rid=3, started_at=NOW - 5000,
            ended_at=NOW - 4000),
        run("t_timeout", outcome="timed_out", rid=4, started_at=NOW - 4000,
            ended_at=NOW - 1000, metadata=md(error="run exceeded its 2h cap")),
        run("t_unclass", outcome="crashed", profile="george", rid=5,
            started_at=NOW - 2000, ended_at=NOW - 1500,
            metadata=md(note="no usable evidence")),
        run("t_old", outcome="timed_out", profile="ned", rid=6,
            started_at=NOW - 700000, ended_at=NOW - 696400,
            metadata=md(error="run exceeded its 2h cap")),
    ]
    comments = [
        comment("t_pass", body="VERDICT: PASS", cid=1),
        comment("t_fail", author="muse", body="VERDICT: FAIL", cid=2),
    ]
    return {"tasks": tasks, "runs": runs, "comments": comments}


def build(snapshot, **config):
    config.setdefault("now", NOW)
    return build_scorecard(snapshot, config)


# --- value success + coverage ------------------------------------------------

def test_value_success_and_coverage_on_main_fixture():
    extract = build(main_snapshot())
    value = extract["first_run_value_success"]["all_time"]
    assert value["numerator"] == 1
    assert value["denominator"] == 2
    assert value["covered_tasks"] == 2
    assert value["rate"] == 50.0
    assert value["done_tasks"] == 3
    assert value["total_done"] == 3
    assert value["verdict_tasks"] == 2
    assert value["verdict_coverage"] == 66.7
    coverage = extract["verdict_coverage"]
    assert coverage == {"rate": 66.7, "verdict_tasks": 2, "done_tasks": 3}


def test_board_with_no_verdicts_has_null_rate_and_zero_coverage():
    snapshot = {
        "tasks": [task("t1", completed_at=NOW - 1000)],
        "runs": [run("t1", rid=1)],
        "comments": [],
    }
    extract = build(snapshot)
    value = extract["first_run_value_success"]["all_time"]
    assert value["rate"] is None
    assert value["denominator"] == 0
    assert value["done_tasks"] == 1
    assert value["verdict_coverage"] == 0.0


# --- failure-cause split -------------------------------------------------------

def test_failure_split_counts_shares_and_task_caused():
    extract = build(main_snapshot())
    first = extract["failure_causes"]["all_time"]["first_runs"]
    assert first["total_failed"] == 4
    assert first["counts"][TASK_SHAPE] == 2
    assert first["counts"][TASK_EXECUTION] == 1
    assert first["counts"][UNCLASSIFIED] == 1
    assert sum(first["counts"].values()) == first["total_failed"]
    assert first["shares"][TASK_SHAPE] == 50.0
    assert first["shares"][UNCLASSIFIED] == 25.0
    assert first["task_caused_share"] == 75.0
    all_runs = extract["failure_causes"]["all_time"]["all_runs"]
    assert all_runs["total_failed"] == 4
    assert sum(all_runs["counts"].values()) == 4


def test_window_split_excludes_runs_that_started_before_the_window():
    extract = build(main_snapshot())
    first = extract["failure_causes"]["window"]["first_runs"]
    assert first["total_failed"] == 3  # t_old's first run predates the window
    assert first["counts"][TASK_SHAPE] == 1
    all_runs = extract["failure_causes"]["window"]["all_runs"]
    assert all_runs["total_failed"] == 3


def test_unclassified_stays_its_own_slice():
    snapshot = {
        "tasks": [task("t1", status="blocked")],
        "runs": [run("t1", outcome="crashed", rid=1,
                     metadata=md(total_tokens=0))],
        "comments": [],
    }
    extract = build(snapshot)
    first = extract["failure_causes"]["all_time"]["first_runs"]
    assert first["total_failed"] == 1
    assert first["counts"][UNCLASSIFIED] == 1
    assert first["shares"][UNCLASSIFIED] == 100.0
    assert first["task_caused_share"] == 0.0


def test_classifier_overlap_consistency_on_shared_fixture():
    snapshot = main_snapshot()
    extract = build(snapshot)
    expected_failures = classify_failures(
        snapshot["tasks"], snapshot["runs"], snapshot["comments"], profiles=None)
    for scope in ("first_runs", "all_runs"):
        got = extract["failure_causes"]["all_time"][scope]
        want = expected_failures[scope]
        assert got["total_failed"] == want["total_failed"]
        assert got["counts"] == want["counts"]
        assert got["task_caused_share"] == want["task_caused_share"]
    expected_value = first_run_value_success(
        snapshot["tasks"], snapshot["runs"], snapshot["comments"], profiles=None)
    got_value = extract["first_run_value_success"]["all_time"]
    assert got_value["rate"] == expected_value["rate"]
    assert got_value["numerator"] == expected_value["numerator"]
    assert got_value["denominator"] == expected_value["denominator"]
    assert got_value["verdict_coverage"] == expected_value["verdict_coverage"]
    assert got_value["done_tasks"] == expected_value["done_tasks"]


# --- timed-out hours + completions ----------------------------------------------

def test_timed_out_hours_share_window_and_all_time():
    extract = build(main_snapshot())
    window = extract["timed_out"]["window"]
    # finished in window: 1000+1000+1000+3000+500 = 6500s; timed out 3000s
    assert window["finished_runs"] == 5
    assert window["timed_out_hours"] == 0.83
    assert window["share_pct"] == 46.2
    all_time = extract["timed_out"]["all_time"]
    assert all_time["share_pct"] == 65.3  # +3600s timed out on t_old
    assert extract["completions"]["window_tasks_done"] == 3
    assert extract["completions"]["window_completed_runs"] == 3


# --- estimate calibration ---------------------------------------------------------

def estimate_snapshot():
    def est_task(tid, title, body, rid, seconds):
        return (
            task(tid, title=title, body=body, completed_at=NOW - 100),
            run(tid, rid=rid, started_at=NOW - 10000, ended_at=NOW - 10000 + seconds),
        )

    pairs = [
        est_task("e_build", "port-thing: build the widget",
                 "Human-equivalent estimate: ~30 min", 1, 3600),   # 60/30 = 2.0
        est_task("e_drafts", "Draft the launch email",
                 "Human-equivalent estimate: ~20 min", 2, 1800),   # 30/20 = 1.5
        est_task("e_research", "Research competitor pricing",
                 "Human-equivalent estimate: ~10 min", 3, 1800),   # 30/10 = 3.0
        est_task("e_explicit", "Misc thing",
                 "Work type: build\nHuman-equivalent estimate: ~15 min",
                 4, 900),                                          # 15/15 = 1.0
        est_task("e_other", "ops- check the thing",
                 "Human-equivalent estimate: ~40 min", 5, 2400),   # 40/40 = 1.0
    ]
    tasks = [p[0] for p in pairs] + [task("e_none", completed_at=NOW - 100)]
    runs = [p[1] for p in pairs] + [run("e_none", rid=6)]
    return {"tasks": tasks, "runs": runs, "comments": []}


def test_estimate_calibration_per_class():
    extract = build(estimate_snapshot())
    est = extract["estimate_calibration"]
    assert est["tasks_with_estimate"] == 5
    assert est["classes"]["build"] == {"n": 2, "median_overrun": 1.5}
    assert est["classes"]["drafts"] == {"n": 1, "median_overrun": 1.5}
    assert est["classes"]["research"] == {"n": 1, "median_overrun": 3.0}
    assert est["classes"]["other"] == {"n": 1, "median_overrun": 1.0}
    assert est["overall"] == {"n": 5, "median_overrun": 1.5}


def test_task_class_derivation():
    assert task_class({"title": "port-x: thing", "body": ""}) == "build"
    assert task_class({"title": "Draft the note", "body": ""}) == "drafts"
    assert task_class({"title": "Survey the market", "body": ""}) == "research"
    assert task_class({"title": "ops- routine check", "body": ""}) == "other"
    # an explicit declaration beats title signals
    assert task_class({"title": "Draft the note",
                       "body": "Work type: research"}) == "research"


# --- token accounting --------------------------------------------------------------

def token_snapshot():
    tasks = [task("k1", completed_at=NOW - 100), task("k2", completed_at=NOW - 100)]
    runs = [
        run("k1", rid=1, started_at=NOW - 2000, ended_at=NOW - 1000,
            metadata=md(input_tokens=1_800_000, output_tokens=200_000,
                        total_tokens=2_000_000)),
        run("k2", rid=2, started_at=NOW - 2000, ended_at=NOW - 1000),
    ]
    return {"tasks": tasks, "runs": runs, "comments": []}


RATES = {"reference_model": "test-model", "input_per_million": 2.0,
         "output_per_million": 10.0}


def test_token_accounting_recorded_and_estimated_stay_separate():
    extract = build(token_snapshot(), rate_table=RATES)
    tok = extract["tokens"]["all_time"]
    assert tok["recorded_input_tokens"] == 1_800_000
    assert tok["recorded_output_tokens"] == 200_000
    # unrecorded run estimated from the recorded median (2,000,000 total,
    # split by the recorded 90/10 ratio)
    assert tok["estimated_input_tokens"] == 1_800_000
    assert tok["estimated_output_tokens"] == 200_000
    assert tok["recorded_run_share"] == 50.0
    assert tok["recorded_token_share"] == 50.0
    # recorded cost: 1.8M*$2 + 0.2M*$10 = $5.60; estimated the same
    assert tok["replacement_cost_usd"] == {
        "recorded": 5.6, "estimated": 5.6, "total": 11.2}
    assert extract["tokens"]["rate_table"] == RATES


def test_net_value_only_where_a_cost_figure_is_supplied():
    plain = build(token_snapshot(), rate_table=RATES)
    assert plain["tokens"]["all_time"]["net_value_usd"] is None
    assert plain["tokens"]["window"]["net_value_usd"] is None
    costed = build(token_snapshot(), rate_table=RATES,
                   electricity_usd_all_time=1.2, electricity_usd=0.2)
    assert costed["tokens"]["all_time"]["net_value_usd"] == 10.0
    assert costed["tokens"]["window"]["net_value_usd"] == 11.0


def test_default_rate_table_is_the_labeled_example():
    extract = build(token_snapshot())
    table = extract["tokens"]["rate_table"]
    assert table["reference_model"] == "example-reference-model"


# --- saturation -----------------------------------------------------------------------

def test_saturation_flag_on_when_pinned_at_cap():
    tasks = [task("s1", status="running"), task("s2", status="running")]
    runs = [
        run("s1", rid=1, started_at=NOW - 2 * DAY, ended_at=None, status="running"),
        run("s2", rid=2, started_at=NOW - 2 * DAY, ended_at=None, status="running"),
    ]
    extract = build({"tasks": tasks, "runs": runs, "comments": []},
                    concurrency_cap=2)
    sat = extract["saturation"]
    assert sat["running_runs"] == 2
    assert sat["at_cap_now"] is True
    assert sat["at_cap_share"] == 100.0
    assert sat["sustained_saturation"] is True


def test_saturation_flag_off_below_cap():
    tasks = [task("s1", status="running")]
    runs = [run("s1", rid=1, started_at=NOW - 3600, ended_at=None, status="running")]
    extract = build({"tasks": tasks, "runs": runs, "comments": []},
                    concurrency_cap=2)
    sat = extract["saturation"]
    assert sat["running_runs"] == 1
    assert sat["at_cap_now"] is False
    assert sat["at_cap_share"] == 0.0
    assert sat["sustained_saturation"] is False


def test_saturation_flags_are_null_without_a_cap():
    # Dec 18, 2026: per-profile caps are the default read, so the
    # null shape needs both caps explicitly off.
    extract = build(main_snapshot(), profile_cap=None)
    sat = extract["saturation"]
    assert sat["concurrency_cap"] is None
    assert sat["at_cap_now"] is None
    assert sat["sustained_saturation"] is None
    assert sat["definition"]


# --- empty board + rendering -----------------------------------------------------------

def test_empty_board_extracts_nulls_not_errors():
    extract = build({"tasks": [], "runs": [], "comments": []}, concurrency_cap=8)
    value = extract["first_run_value_success"]["all_time"]
    assert value["rate"] is None and value["verdict_coverage"] is None
    first = extract["failure_causes"]["all_time"]["first_runs"]
    assert first["total_failed"] == 0 and first["task_caused_share"] is None
    assert all(share is None for share in first["shares"].values())
    assert extract["timed_out"]["window"]["share_pct"] is None
    assert extract["estimate_calibration"]["overall"] == {
        "n": 0, "median_overrun": None}
    tok = extract["tokens"]["all_time"]
    assert tok["recorded_input_tokens"] == 0 and tok["net_value_usd"] is None
    assert extract["saturation"]["running_runs"] == 0
    assert extract["completions"]["window_tasks_done"] == 0


def test_extract_is_json_serializable_and_markdown_renders():
    extract = build(main_snapshot(), concurrency_cap=8)
    json.dumps(extract)  # must not raise
    text = render_markdown(extract)
    assert "# Fleet scorecard" in text
    assert "First-run value success" in text
    assert "unclassified" in text
    assert "Verdict coverage" in text


# --- shape-9 tag + stratification (D-2026-12-11-01) ---------------------------

from fleetops.scorecard.scorecard import is_shape9_task


def test_shape9_tag_matches_board_title_forms():
    positives = [
        "ops- QLoRA round 2 shape 9 variant APK: split-first migration of "
        "the courier fixture, planerite-note framing",
        "ops- QLoRA round 2 shape 9 variant AOP (Fred shape v1): split-first "
        "migration of the courier fixture, crandallite-note framing",
        "ops- Finish shape9 AFD migration: apply queue+retry sites and prove green",
        "ops- Finalize shape9-ahi records only: report/migration COMPLETE",
        "ops- Repair the XD shape-9 record: chain-plan + census format",
        "ops- QLoRA round 2 shape 9 variant SG: repair write-history.json so "
        "the shape-9 verifier passes",
        "ops- Re-author t_677dd017 (shape-9 DJ distilled successor)",
        "Jimmy-direct: ops- QLoRA round 2 shape 9 variant AIB: finish "
        "emerald-note migration in existing shape9-aib copy",
    ]
    for title in positives:
        assert is_shape9_task({"title": title}), title


def test_shape9_tag_ignores_subject_matter_and_organic_titles():
    negatives = [
        "ops- QLoRA round 2: shape-9 fixture + trace-verify-shape9.py, "
        "both-ways-proven, first batch spec'd",
        "ops- Document trace-verify-shape9.py as an OKF-style page "
        "(trace-farming shape 7)",
        "ops- Trace-farming shape 2 (F1): extract the table with write history",
        "content/ao-233: kayak rentals FAQ section",
        "ops- shape 7 variant AB: something else entirely",
        "",
    ]
    for title in negatives:
        assert not is_shape9_task({"title": title}), title
    assert not is_shape9_task({})
    assert not is_shape9_task({"title": None})


def stratified_snapshot():
    s9 = "ops- QLoRA round 2 shape 9 variant {}: split-first migration"
    tasks = [
        task("s9_fred", assignee="fred", title=s9.format("AA"), completed_at=NOW - 1000),
        task("s9_kai", assignee="kai", status="blocked", title=s9.format("AB")),
        task("org_fred", assignee="fred", status="blocked",
             title="ops- fix the dispatcher retry"),
        task("org_kai", assignee="kai", title="ops- page wiring", completed_at=NOW - 1000),
        task("org_old", assignee="ned", title="ops- old organic work",
             completed_at=NOW - 699000),
        task("s9_second", assignee="george", status="blocked", title=s9.format("AC")),
    ]
    runs = [
        run("s9_fred", profile="fred", rid=1, started_at=NOW - 2000, ended_at=NOW - 1000),
        run("s9_kai", outcome="timed_out", rid=2, started_at=NOW - 4600,
            ended_at=NOW - 1000, metadata=md(error="run exceeded its cap")),
        run("org_fred", outcome="timed_out", profile="fred", rid=3,
            started_at=NOW - 2800, ended_at=NOW - 1000,
            metadata=md(error="run exceeded its cap")),
        run("org_kai", rid=4, started_at=NOW - 2000, ended_at=NOW - 1000),
        run("org_old", profile="ned", rid=5, started_at=NOW - 700000,
            ended_at=NOW - 699000),
        run("s9_second", profile="george", rid=6, started_at=NOW - 8000,
            ended_at=NOW - 7000),
        run("s9_second", outcome="timed_out", profile="george", rid=7,
            started_at=NOW - 4600, ended_at=NOW - 1000,
            metadata=md(error="run exceeded its cap")),
    ]
    return {"tasks": tasks, "runs": runs, "comments": []}


def test_run_outcome_first_run_success_stratified():
    extract = build(stratified_snapshot())
    window = extract["run_outcome_first_run_success"]["window"]
    # first runs ended in window: 5, completed s9_fred/org_kai/s9_second
    assert window["first_runs"] == 5
    assert window["completed"] == 3
    assert window["rate"] == 60.0
    by_workload = window["stratified"]["by_workload"]
    assert by_workload["organic"] == {"first_runs": 2, "completed": 1, "rate": 50.0}
    assert by_workload["shape9"] == {"first_runs": 3, "completed": 2, "rate": 66.7}
    by_profile = window["stratified"]["by_profile"]
    assert by_profile["fred"] == {"first_runs": 2, "completed": 1, "rate": 50.0}
    assert by_profile["non_fred"] == {"first_runs": 3, "completed": 2, "rate": 66.7}
    assert window["profiles"]["fred"]["rate"] == 50.0
    assert window["profiles"]["kai"] == {"first_runs": 2, "completed": 1, "rate": 50.0}
    assert window["profiles"]["george"]["rate"] == 100.0
    # strata partition the headline
    for axis in ("by_workload", "by_profile"):
        strata = window["stratified"][axis].values()
        assert sum(s["first_runs"] for s in strata) == window["first_runs"]
        assert sum(s["completed"] for s in strata) == window["completed"]
    all_time = extract["run_outcome_first_run_success"]["all_time"]
    assert all_time["first_runs"] == 6  # + org_old, ended before the window
    assert all_time["completed"] == 4
    assert all_time["rate"] == 66.7
    assert all_time["profiles"]["ned"]["rate"] == 100.0


def test_failure_split_stratified_partitions_headline():
    extract = build(stratified_snapshot())
    window = extract["failure_causes"]["window"]
    assert window["first_runs"]["total_failed"] == 2
    first = window["first_runs_stratified"]
    assert first["by_workload"]["organic"]["total_failed"] == 1
    assert first["by_workload"]["shape9"]["total_failed"] == 1
    assert first["by_profile"]["fred"]["total_failed"] == 1
    assert first["by_profile"]["non_fred"]["total_failed"] == 1
    assert first["by_workload"]["shape9"]["counts"][TASK_SHAPE] == 1
    # all-runs adds s9_second's timed-out second run
    assert window["all_runs"]["total_failed"] == 3
    all_strat = window["all_runs_stratified"]
    assert all_strat["by_workload"]["organic"]["total_failed"] == 1
    assert all_strat["by_workload"]["shape9"]["total_failed"] == 2
    assert all_strat["by_profile"]["fred"]["total_failed"] == 1
    assert all_strat["by_profile"]["non_fred"]["total_failed"] == 2
    for scope in ("all_time", "window"):
        for kind in ("first_runs", "all_runs"):
            headline = extract["failure_causes"][scope][kind]
            stratified = extract["failure_causes"][scope][f"{kind}_stratified"]
            for axis in ("by_workload", "by_profile"):
                strata = stratified[axis].values()
                assert sum(s["total_failed"] for s in strata) == headline["total_failed"]
                for cls in headline["counts"]:
                    assert sum(s["counts"][cls] for s in strata) == headline["counts"][cls]


def test_timed_out_stratified_partitions_headline():
    extract = build(stratified_snapshot())
    window = extract["timed_out"]["window"]
    # finished started in window: 12000s total, 9000s timed out
    assert window["finished_runs"] == 6
    assert window["share_pct"] == 75.0
    by_workload = window["stratified"]["by_workload"]
    assert by_workload["organic"]["finished_runs"] == 2
    assert by_workload["organic"]["share_pct"] == 64.3   # 1800/2800
    assert by_workload["shape9"]["finished_runs"] == 4
    assert by_workload["shape9"]["share_pct"] == 78.3    # 7200/9200
    by_profile = window["stratified"]["by_profile"]
    assert by_profile["fred"]["share_pct"] == 64.3
    assert by_profile["non_fred"]["share_pct"] == 78.3
    for axis in ("by_workload", "by_profile"):
        strata = window["stratified"][axis].values()
        assert sum(s["finished_runs"] for s in strata) == window["finished_runs"]


def test_stratified_sections_on_empty_board_and_markdown():
    extract = build({"tasks": [], "runs": [], "comments": []})
    outcome = extract["run_outcome_first_run_success"]["window"]
    assert outcome["first_runs"] == 0 and outcome["rate"] is None
    assert outcome["stratified"]["by_workload"]["shape9"]["rate"] is None
    assert extract["timed_out"]["window"]["stratified"]["by_profile"]["fred"][
        "share_pct"] is None
    text = render_markdown(build(stratified_snapshot()))
    assert "Run-outcome first-run success" in text
    assert "shape-9: 66.7% (2/3)" in text
    assert "organic: 50.0% (1/2)" in text
    assert "Failed first runs (window), stratified" in text


# --- Dec 18, 2026: fred-family population + per-profile caps -------------

def test_default_population_includes_fred_family():
    tasks = [task("f3", assignee="fred3", completed_at=NOW - 1000),
             task("f8", assignee="fred8", completed_at=NOW - 1000),
             task("k1", assignee="kai", completed_at=NOW - 1000)]
    runs = [run("f3", profile="fred3", rid=1),
            run("f8", profile="fred8", rid=2),
            run("k1", profile="kai", rid=3)]
    extract = build({"tasks": tasks, "runs": runs, "comments": []})
    assert "fred3" in extract["population_profiles"]
    assert "fred8" in extract["population_profiles"]
    window = extract["run_outcome_first_run_success"]["window"]
    assert window["first_runs"] == 3
    # fred stratum is the whole family; kai is non-fred.
    assert window["stratified"]["by_profile"]["fred"]["first_runs"] == 2
    assert window["stratified"]["by_profile"]["non_fred"]["first_runs"] == 1
    assert window["profiles"]["fred3"]["first_runs"] == 1


def test_per_profile_saturation_judged_per_profile():
    # fred pinned at its cap of 2 for the trailing day; kai idle.
    tasks = [task("s1", assignee="fred", status="running"),
             task("s2", assignee="fred", status="running")]
    runs = [run("s1", profile="fred", rid=1, started_at=NOW - 2 * DAY,
                ended_at=None, status="running"),
            run("s2", profile="fred", rid=2, started_at=NOW - 2 * DAY,
                ended_at=None, status="running")]
    extract = build({"tasks": tasks, "runs": runs, "comments": []},
                    profile_cap=2)
    sat = extract["saturation"]
    assert sat["per_profile"]["fred"]["at_cap_share"] == 100.0
    assert sat["per_profile"]["fred"]["sustained_saturation"] is True
    assert sat["per_profile"]["fred"]["max_concurrency"] == 2
    assert sat["per_profile"]["kai"]["sustained_saturation"] is False
    assert sat["per_profile"]["fred3"]["cap"] == 2
    # No total cap: board sustained = any profile sustained.
    assert sat["concurrency_cap"] is None
    assert sat["sustained_saturation"] is True


def test_per_profile_cap_override_and_disable():
    extract = build(main_snapshot(), profile_caps={"kai": 3})
    assert extract["saturation"]["per_profile"]["kai"]["cap"] == 3
    assert extract["saturation"]["per_profile"]["fred"]["cap"] == 8
    off = build(main_snapshot(), profile_cap=None)
    assert off["saturation"]["per_profile"] == {}
    assert off["saturation"]["sustained_saturation"] is None
