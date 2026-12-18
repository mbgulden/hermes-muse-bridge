"""Tests for fleetops.scorecard.cli — the kanban.db snapshot reader that
prints the weekly measurement extract as JSON (default) or markdown.

Run the pristine leg (the verifier's exact form, from a neutral cwd with
the pristine tree on PYTHONPATH):
    cd /home/ubuntu/work/.verify-cwd && PYTHONPATH=/home/ubuntu/work \
        python3 -m pytest /home/ubuntu/work/fleetops/scorecard/tests/test_cli.py \
        -q --no-header -p no:cacheprovider

Run the mutant leg ONLY from the same neutral cwd with the mutant package
on the path (never from /home/ubuntu/work, where the pristine package
would shadow the mutant root):
    cd /home/ubuntu/work/.verify-cwd && \
        PYTHONPATH=/home/ubuntu/work/trace-farming/shape3-scorecardcli/mutant \
        python3 -m pytest /home/ubuntu/work/fleetops/scorecard/tests/test_cli.py \
        -q --no-header -p no:cacheprovider

Coverage areas (per task body):
  1. build_parser defaults (profiles kai,george,ned,fred family; format json;
     window-days 7)
  2. load_rows (fixture DB -> tasks/runs/comments dicts; missing DB raises
     sqlite3.Error)
  3. main() format behavior (default stdout parses as JSON; --format
     markdown emits markdown text)  [mutant-failing tests]
  4. rates errors (unreadable rates file -> 2; non-object rates JSON -> 2)
  5. board-read error (missing DB path -> 2)

Status: COMPLETE (pristine leg green, mutant leg fails as required).
"""
import json
import sqlite3
from pathlib import Path

import pytest

# The fleet tree root. The verifier runs both legs with the tree root on
# the caller's sys.path (PYTHONPATH); the insert is a no-op under the
# verifier and only lets a bare `python3 -m pytest <this file>` resolve
# the package anywhere.
import sys as _sys
_WORK = "/home/ubuntu/work"
if _WORK not in _sys.path:
    _sys.path.append(_WORK)

from fleetops.scorecard import cli  # noqa: E402

# The module under test and its sibling (imported via the package, the
# way the fleet runs it: `python -m fleetops.scorecard.cli`).


# --------------------------------------------------------------------------
# Fixture DB builder: temp-dir snapshot shaped like the kanban tables
# (tasks, task_runs, task_comments) with rows shaped to what
# scorecard.build_scorecard consumes (classifier row shapes). The live
# kanban DB is never opened.
# --------------------------------------------------------------------------

NOW = 1790000000.0  # fixed anchor so windows are deterministic


def _make_db(tmp_path: Path) -> Path:
    """Create a temp kanban.db snapshot with the three board tables and
    one minimal done task (completed run + reviewer PASS verdict)."""
    db = tmp_path / "board.db"
    conn = sqlite3.connect(str(db))
    try:
        conn.execute(
            "CREATE TABLE tasks (id TEXT, assignee TEXT, status TEXT, "
            "completed_at REAL, title TEXT, body TEXT)"
        )
        conn.execute(
            "CREATE TABLE task_runs (id INTEGER, task_id TEXT, profile TEXT, "
            "outcome TEXT, started_at REAL, ended_at REAL, metadata TEXT)"
        )
        conn.execute(
            "CREATE TABLE task_comments (id INTEGER, task_id TEXT, author TEXT, "
            "body TEXT, created_at REAL)"
        )
        conn.execute(
            "INSERT INTO tasks VALUES (?,?,?,?,?,?)",
            ("t_1", "kai", "done", NOW + 3600.0, "build the thing",
             "Human-equivalent estimate: ~10 min"),
        )
        conn.execute(
            "INSERT INTO task_runs VALUES (?,?,?,?,?,?,?)",
            (1, "t_1", "kai", "completed", NOW - 3600.0, NOW - 1800.0, None),
        )
        conn.execute(
            "INSERT INTO task_comments VALUES (?,?,?,?,?)",
            (1, "t_1", "muse", "VERDICT: PASS", NOW),
        )
        conn.commit()
    finally:
        conn.close()
    return db


# --------------------------------------------------------------------------
# 1. build_parser defaults
# --------------------------------------------------------------------------


def test_parser_profiles_default_to_fleet_profiles():
    args = cli.build_parser().parse_args(["board.db"])
    assert args.profiles == "kai,george,ned,fred,fred2,fred3,fred4,fred5,fred6,fred7,fred8"


def test_parser_format_defaults_to_json():
    args = cli.build_parser().parse_args(["board.db"])
    assert args.format == "json"


def test_parser_window_days_defaults_to_7():
    args = cli.build_parser().parse_args(["board.db"])
    assert args.window_days == 7.0


def test_parser_positional_db_is_captured():
    args = cli.build_parser().parse_args(["/tmp/some.db"])
    assert args.db == "/tmp/some.db"


def test_parser_format_choices_rejected_by_argparse():
    with pytest.raises(SystemExit):
        cli.build_parser().parse_args(["board.db", "--format", "yaml"])


# --------------------------------------------------------------------------
# 2. load_rows
# --------------------------------------------------------------------------


def test_load_rows_returns_three_row_dicts(tmp_path):
    db = _make_db(tmp_path)
    rows = cli.load_rows(str(db))
    assert set(rows) == {"tasks", "runs", "comments"}
    assert isinstance(rows["tasks"], list) and rows["tasks"]
    assert rows["tasks"][0]["id"] == "t_1"
    assert rows["tasks"][0]["assignee"] == "kai"
    assert isinstance(rows["runs"], list) and rows["runs"]
    assert rows["runs"][0]["task_id"] == "t_1"
    assert rows["runs"][0]["outcome"] == "completed"
    assert isinstance(rows["comments"], list) and rows["comments"]
    assert rows["comments"][0]["author"] == "muse"


def test_load_rows_dict_values_match_db(tmp_path):
    db = _make_db(tmp_path)
    rows = cli.load_rows(str(db))
    assert rows["tasks"][0]["status"] == "done"
    assert rows["tasks"][0]["title"] == "build the thing"
    assert rows["runs"][0]["profile"] == "kai"
    assert rows["comments"][0]["body"] == "VERDICT: PASS"


def test_load_rows_missing_db_raises_sqlite3_error(tmp_path):
    with pytest.raises(sqlite3.Error):
        cli.load_rows(str(tmp_path / "does-not-exist.db"))


# --------------------------------------------------------------------------
# 3. main() format behavior  [mutant-failing tests]
# --------------------------------------------------------------------------


def test_main_default_format_is_json(tmp_path, capsys):
    db = _make_db(tmp_path)
    rc = cli.main([str(db), "--now", str(NOW)])
    assert rc == 0
    out = capsys.readouterr().out
    # Default output must parse as JSON (not markdown text).
    data = json.loads(out)
    assert data["window"]["now"] == NOW


def test_main_json_format_flag_is_json(tmp_path, capsys):
    db = _make_db(tmp_path)
    rc = cli.main([str(db), "--format", "json", "--now", str(NOW)])
    assert rc == 0
    out = capsys.readouterr().out
    data = json.loads(out)
    assert data["window"]["days"] == 7.0


def test_main_markdown_format_emits_markdown(tmp_path, capsys):
    db = _make_db(tmp_path)
    rc = cli.main([str(db), "--format", "markdown", "--now", str(NOW)])
    assert rc == 0
    out = capsys.readouterr().out
    # Markdown rendering starts with the scorecard heading, and must NOT
    # be parseable as JSON.
    assert out.lstrip().startswith("# Fleet scorecard")
    assert "## First-run value success" in out
    with pytest.raises(json.JSONDecodeError):
        json.loads(out)


# --------------------------------------------------------------------------
# 4. rates errors
# --------------------------------------------------------------------------


def test_main_unreadable_rates_file_returns_2(tmp_path, capsys):
    db = _make_db(tmp_path)
    missing = tmp_path / "no-such-rates.json"
    rc = cli.main([str(db), "--rates", str(missing)])
    assert rc == 2
    assert "rate table" in capsys.readouterr().err


def test_main_non_object_rates_json_returns_2(tmp_path, capsys):
    db = _make_db(tmp_path)
    rates = tmp_path / "rates.json"
    rates.write_text("[1, 2, 3]", encoding="utf-8")
    rc = cli.main([str(db), "--rates", str(rates)])
    assert rc == 2
    assert "JSON object" in capsys.readouterr().err


def test_main_valid_rates_file_is_accepted(tmp_path, capsys):
    db = _make_db(tmp_path)
    rates = tmp_path / "rates.json"
    rates.write_text(
        json.dumps({"reference_model": "m", "input_per_million": 1.0,
                    "output_per_million": 2.0}),
        encoding="utf-8",
    )
    rc = cli.main([str(db), "--rates", str(rates), "--now", str(NOW)])
    assert rc == 0
    data = json.loads(capsys.readouterr().out)
    assert data["tokens"]["rate_table"]["reference_model"] == "m"


# --------------------------------------------------------------------------
# 5. board-read error
# --------------------------------------------------------------------------


def test_main_missing_db_path_returns_2(tmp_path, capsys):
    rc = cli.main([str(tmp_path / "no-such-board.db")])
    assert rc == 2
    assert "cannot read board" in capsys.readouterr().err


def test_main_board_read_error_mentions_path(tmp_path, capsys):
    rc = cli.main([str(tmp_path / "still-no-db.db")])
    assert rc == 2
    assert str(tmp_path / "still-no-db.db") in capsys.readouterr().err


# --------------------------------------------------------------------------
# 6. branch-semantics test (mutant catch): under the mutant's flipped
#    `!= "markdown"` branch, the JSON request gets markdown (json.loads
#    raises) and the markdown request gets JSON (heading check fails).
#    Green on the pristine module, red under the mutant.
# --------------------------------------------------------------------------


def test_pristine_branch_semantics_json_and_markdown(tmp_path, capsys):
    db = _make_db(tmp_path)
    rc = cli.main([str(db), "--now", str(NOW)])
    assert rc == 0
    json_out = capsys.readouterr().out
    data = json.loads(json_out)  # raises under the mutant
    assert data["window"]["now"] == NOW
    rc = cli.main([str(db), "--format", "markdown", "--now", str(NOW)])
    assert rc == 0
    md_out = capsys.readouterr().out
    assert md_out.lstrip().startswith("# Fleet scorecard")  # fails under the mutant
    assert "## First-run value success" in md_out
