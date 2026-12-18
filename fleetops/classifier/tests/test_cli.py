"""Tests for the fleetops classifier CLI (fleetops.classifier.cli).

Run (pristine leg):
    cd /home/ubuntu/work && PYTHONPATH=/home/ubuntu/work \
        python3 -m pytest /home/ubuntu/work/fleetops/classifier/tests/test_cli.py -q

Coverage:
  - load_rows: returns row dicts under tasks / runs / comments keys
  - load_rows: opens the snapshot read-only (mode=ro URI)
  - load_rows: closes the connection
  - main: default run reports population_profiles [kai, george, ned, fred family]
  - main: --profiles parses a comma list including spaces around names
  - main: empty --profiles string reports population_profiles null (all tasks)
  - main: printed JSON carries population_profiles / failures / first_run_value_success
  - main: exit code 0 on a valid DB
  - main: a missing DB path fails loudly (no empty-result output)
"""
import json
import os
import sqlite3
from unittest import mock

import pytest

# No sys.path manipulation: the test file sits inside the fleetops package
# (tests/ under the package root), so pytest's rootdir-based import puts the
# package root at the front of sys.path. The import must resolve to the
# package on the ambient PYTHONPATH — pristine on the pristine leg, the
# mutant copy on the mutant leg — never to a path this file invents.
from fleetops.classifier import cli  # noqa: E402
from fleetops.classifier.cli import DEFAULT_PROFILES, load_rows, main  # noqa: E402


# --- fixtures: synthetic temp kanban.db snapshots --------------------------

SCHEMA = """
CREATE TABLE tasks (
    id TEXT PRIMARY KEY,
    title TEXT,
    body TEXT,
    assignee TEXT,
    status TEXT,
    priority TEXT,
    created_by TEXT,
    created_at TEXT,
    started_at TEXT,
    completed_at TEXT,
    workspace_kind TEXT,
    workspace_path TEXT,
    claim_lock TEXT,
    claim_expires TEXT,
    tenant TEXT,
    result TEXT,
    idempotency_key TEXT,
    consecutive_failures TEXT,
    worker_pid TEXT,
    last_failure_error TEXT,
    max_runtime_seconds TEXT,
    last_heartbeat_at TEXT,
    current_run_id TEXT,
    workflow_template_id TEXT,
    current_step_key TEXT,
    skills TEXT,
    max_retries TEXT,
    branch_name TEXT,
    model_override TEXT,
    session_id TEXT,
    goal_mode TEXT,
    goal_max_turns TEXT,
    project_id TEXT,
    block_kind TEXT,
    block_recurrences TEXT,
    provider_override TEXT,
    reasoning_effort TEXT,
    acceptance_criteria_count TEXT,
    planned_files_count TEXT
);
CREATE TABLE task_runs (
    id TEXT PRIMARY KEY,
    task_id TEXT,
    profile TEXT,
    step_key TEXT,
    status TEXT,
    claim_lock TEXT,
    claim_expires TEXT,
    worker_pid TEXT,
    max_runtime_seconds TEXT,
    last_heartbeat_at TEXT,
    started_at TEXT,
    ended_at TEXT,
    outcome TEXT,
    summary TEXT,
    metadata TEXT,
    error TEXT
);
CREATE TABLE task_comments (
    id TEXT PRIMARY KEY,
    task_id TEXT,
    author TEXT,
    body TEXT,
    created_at TEXT
);
"""


@pytest.fixture()
def empty_db(tmp_path):
    """A snapshot DB with the three tables, all empty."""
    db_path = tmp_path / "empty-kanban.db"
    conn = sqlite3.connect(db_path)
    try:
        conn.executescript(SCHEMA)
        conn.commit()
    finally:
        conn.close()
    return str(db_path)


@pytest.fixture()
def populated_db(tmp_path):
    """A snapshot DB with one task, one run, one comment."""
    db_path = tmp_path / "populated-kanban.db"
    conn = sqlite3.connect(db_path)
    try:
        conn.executescript(SCHEMA)
        conn.execute(
            "INSERT INTO tasks (id, title, body, assignee, status) "
            "VALUES ('t_1', 'demo task', 'task body', 'ned', 'done')"
        )
        conn.execute(
            "INSERT INTO task_runs (id, task_id, profile, step_key, status, "
            "started_at, ended_at, outcome, summary) "
            "VALUES (1, 't_1', 'ned', NULL, 'done', 100, 200, 'completed', 'ok')"
        )
        conn.execute(
            "INSERT INTO task_comments (id, task_id, author, body, created_at) "
            "VALUES (1, 't_1', 'jimmy', 'VERDICT: PASS all checks', 300)"
        )
        conn.commit()
    finally:
        conn.close()
    return str(db_path)


# --- load_rows -------------------------------------------------------------


def test_load_rows_returns_row_dicts_under_three_keys(populated_db):
    rows = load_rows(populated_db)
    assert set(rows.keys()) == {"tasks", "runs", "comments"}
    assert rows["tasks"] == [
        {
            "id": "t_1",
            "title": "demo task",
            "body": "task body",
            "assignee": "ned",
            "status": "done",
            "priority": None,
            "created_by": None,
            "created_at": None,
            "started_at": None,
            "completed_at": None,
            "workspace_kind": None,
            "workspace_path": None,
            "claim_lock": None,
            "claim_expires": None,
            "tenant": None,
            "result": None,
            "idempotency_key": None,
            "consecutive_failures": None,
            "worker_pid": None,
            "last_failure_error": None,
            "max_runtime_seconds": None,
            "last_heartbeat_at": None,
            "current_run_id": None,
            "workflow_template_id": None,
            "current_step_key": None,
            "skills": None,
            "max_retries": None,
            "branch_name": None,
            "model_override": None,
            "session_id": None,
            "goal_mode": None,
            "goal_max_turns": None,
            "project_id": None,
            "block_kind": None,
            "block_recurrences": None,
            "provider_override": None,
            "reasoning_effort": None,
            "acceptance_criteria_count": None,
            "planned_files_count": None,
        }
    ]
    run = rows["runs"][0]
    assert run["id"] == "1"
    assert run["task_id"] == "t_1"
    assert run["profile"] == "ned"
    assert run["outcome"] == "completed"
    assert run["started_at"] == "100"
    assert run["ended_at"] == "200"
    assert rows["comments"] == [
        {
            "id": "1",
            "task_id": "t_1",
            "author": "jimmy",
            "body": "VERDICT: PASS all checks",
            "created_at": "300",
        }
    ]


def test_load_rows_empty_db_returns_empty_lists(empty_db):
    rows = load_rows(empty_db)
    assert rows == {"tasks": [], "runs": [], "comments": []}


def test_load_rows_opens_db_read_only(populated_db):
    # The module must open the snapshot with the read-only URI form
    # (file:<path>?mode=ro). If the path were passed plain, a missing
    # snapshot would be silently *created* by sqlite instead of failing —
    # which is exactly what the read-only contract is for.
    missing = populated_db + ".definitely-absent"
    try:
        load_rows(missing)
        raise AssertionError("load_rows did not fail on a missing snapshot")
    except sqlite3.OperationalError:
        pass
    assert not os.path.exists(missing), (
        "load_rows created a missing snapshot file: it did not open "
        "the DB in read-only mode"
    )


def test_load_rows_closes_connection(populated_db):
    with mock.patch.object(cli.sqlite3, "connect") as mock_connect:
        mock_conn = mock_connect.return_value
        # every execute returns an empty list of rows
        mock_conn.execute.return_value = []
        load_rows(populated_db)
    assert mock_connect.call_count == 1
    assert mock_conn.close.call_count == 1


# --- main: population profiles --------------------------------------------


def test_main_default_reports_fleet_profiles(empty_db, capsys):
    rc = main([empty_db])
    out = capsys.readouterr().out
    data = json.loads(out)
    assert rc == 0
    assert data["population_profiles"] == [
        "kai", "george", "ned", "fred",
        "fred2", "fred3", "fred4", "fred5", "fred6", "fred7", "fred8",
    ]
    assert data["population_profiles"] == list(DEFAULT_PROFILES)


def test_main_profiles_with_spaces_parses_comma_list(empty_db, capsys):
    rc = main([empty_db, "--profiles", " kai , george , ned , fred "])
    out = capsys.readouterr().out
    data = json.loads(out)
    assert rc == 0
    assert data["population_profiles"] == ["kai", "george", "ned", "fred"]


def test_main_empty_profiles_string_reports_null(empty_db, capsys):
    rc = main([empty_db, "--profiles", ""])
    out = capsys.readouterr().out
    data = json.loads(out)
    assert rc == 0
    # empty string means all tasks: the population filter is None
    assert data["population_profiles"] is None


# --- main: JSON shape ------------------------------------------------------


def test_main_prints_json_with_all_three_keys(populated_db, capsys):
    rc = main([populated_db])
    out = capsys.readouterr().out
    data = json.loads(out)
    assert rc == 0
    assert set(data.keys()) == {
        "population_profiles",
        "failures",
        "first_run_value_success",
    }
    assert set(data["failures"].keys()) == {"all_runs", "first_runs"}
    for bucket in ("all_runs", "first_runs"):
        assert set(data["failures"][bucket].keys()) == {
            "counts",
            "task_caused_share",
            "total_failed",
        }
    for cls in (
        "external dependency",
        "infrastructure",
        "task execution",
        "task shape",
        "unclassified",
    ):
        assert cls in data["failures"]["all_runs"]["counts"]
    assert set(data["first_run_value_success"].keys()) == {
        "denominator",
        "done_tasks",
        "numerator",
        "rate",
        "verdict_coverage",
        "verdict_tasks",
    }


def test_main_json_values_match_classifier_on_synthetic_db(populated_db, capsys):
    # Cross-check the CLI output against calling the classifier directly on
    # the same snapshot: the CLI must print exactly what it computed.
    from fleetops.classifier import classifier as clf

    rows = load_rows(populated_db)
    expected_failures = clf.classify_failures(
        rows["tasks"], rows["runs"], rows["comments"],
        profiles=list(DEFAULT_PROFILES),
    )
    expected_frvs = clf.first_run_value_success(
        rows["tasks"], rows["runs"], rows["comments"],
        profiles=list(DEFAULT_PROFILES),
    )
    rc = main([populated_db])
    out = capsys.readouterr().out
    data = json.loads(out)
    assert rc == 0
    assert data["failures"] == expected_failures
    assert data["first_run_value_success"] == expected_frvs
    # this synthetic task is a first-run value success: completed +
    # reviewer (jimmy) VERDICT: PASS
    assert data["first_run_value_success"]["numerator"] == 1
    assert data["first_run_value_success"]["denominator"] == 1
    assert data["first_run_value_success"]["rate"] == 100.0


def test_main_exit_code_zero_on_valid_db(populated_db, capsys):
    assert main([populated_db]) == 0
    assert main([populated_db, "--profiles", ""]) == 0


# --- main: failure behavior ------------------------------------------------


def test_main_missing_db_fails_loudly_empty_result_not_printed(tmp_path, capsys):
    missing = str(tmp_path / "no-such-snapshot.db")
    with pytest.raises(Exception) as exc_info:
        main([missing])
    # must fail loudly (sqlite raises), never print an empty-result JSON
    assert str(exc_info.value)
    assert "unable to open database" in str(exc_info.value).lower()
    out = capsys.readouterr().out
    assert out.strip() == ""


# --- main: --reviewer-labels flag (D-2026-11-27-01) -----------------------


def test_main_reviewer_labels_flag_adds_table_only_when_requested(tmp_path, capsys):
    db_path = tmp_path / "labels-kanban.db"
    conn = sqlite3.connect(db_path)
    try:
        conn.executescript(SCHEMA)
        conn.execute(
            "INSERT INTO tasks (id, title, body, assignee, status, max_runtime_seconds) "
            "VALUES ('t_1', 'demo task', 'task body', 'ned', 'blocked', 7200)"
        )
        conn.execute(
            "INSERT INTO task_runs (id, task_id, profile, started_at, ended_at, outcome, error) "
            "VALUES (1, 't_1', 'ned', 100, 200, 'blocked', 'stuck')"
        )
        conn.execute(
            "INSERT INTO task_comments (id, task_id, author, body, created_at) "
            "VALUES (1, 't_1', 'jimmy', 'cause task execution', 300)"
        )
        conn.commit()
    finally:
        conn.close()
    # Default output carries no reviewer_labels key.
    assert main([str(db_path)]) == 0
    data = json.loads(capsys.readouterr().out)
    assert "reviewer_labels" not in data
    # With the flag, the fallback table appears with the one row.
    assert main([str(db_path), "--reviewer-labels"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["reviewer_labels"] == [
        {
            "task_id": "t_1",
            "run_id": "1",
            "first_run": True,
            "reviewer_label": "task execution",
        }
    ]
