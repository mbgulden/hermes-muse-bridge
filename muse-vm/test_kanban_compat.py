import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kanban_compat as kc

V017 = kc.probe_version("hermes v0.17.0", env={})
V10 = kc.probe_version("hermes v1.0.0+7.g5b5e439", env={})

def test_probe():
    assert V017 == {"version": (0,17,0), "major": 0, "multi_board": False}
    assert V10["major"] == 1 and V10["multi_board"] is True
    assert kc.probe_version(None, env={})["version"] == (1,0,0)  # prod default flipped Dec 12 P5
    assert kc.probe_version(None, env={"HERMES_VERSION":"0.17.0"})["version"] == (0,17,0)
    assert kc.probe_version("v0.17.0", env={"HERMES_VERSION":"1.0.0"})["major"] == 1

def test_board_db_path_v017_identical():
    assert kc.board_db_path(version=V017) == "/home/ubuntu/.hermes/kanban.db"
    assert kc.board_db_path("default", version=V10) == "/home/ubuntu/.hermes/kanban.db"
    assert kc.board_db_path("active-oahu", version=V10) == \
        "/home/ubuntu/.hermes/kanban/boards/active-oahu/kanban.db"
    try:
        kc.board_db_path("active-oahu", version=V017); assert False
    except ValueError:
        pass

def test_version_arg_forms():
    # Item-6 fix: passing "1.0.0" raised TypeError; all forms now work.
    for v in (V10, "1.0.0", "hermes v1.0.0+7.g5b5e439", (1,0,0), 1):
        assert kc.board_db_path("active-oahu", version=v) == \
            "/home/ubuntu/.hermes/kanban/boards/active-oahu/kanban.db", v
        assert kc.board_cli_args("sentinel", version=v) == ["--board","sentinel"], v
    for v in (V017, "0.17.0", (0,17,0), 0):
        try:
            kc.board_db_path("active-oahu", version=v); assert False, v
        except ValueError:
            pass
    try:
        kc.board_db_path("active-oahu", version="banana"); assert False
    except ValueError:
        pass

def test_cli_args():
    assert kc.board_cli_args(version=V017) == []
    assert kc.board_cli_args("default", version=V10) == ["--board","default"]
    assert kc.board_cli_args("sentinel", version=V10) == ["--board","sentinel"]
    assert kc.block_cli_args("t_x", version=V017) == ["kanban","block","t_x"]
    assert kc.block_cli_args("t_x","sentinel",V10) == \
        ["kanban","--board","sentinel","block","t_x"]  # group flag first (1.0)

def test_status_and_kind_tolerance():
    assert kc.classify_status("ready") == "actionable"
    assert kc.classify_status("scheduled") == "known"
    assert kc.classify_status("some-future-status") == "parked"
    assert kc.classify_status("") == "parked"
    assert kc.classify_event_kind("completed") == "significant"
    assert kc.classify_event_kind("promoted") == "known"
    assert kc.classify_event_kind("scheduled_wake") == "unknown"
    # Hermes 1.0 kinds (Dec 12 census): known, not unknown-noise
    for k in ("spawned","owner_admitted","worker_bound","worker_lost",
              "protocol_violation","claim_extended","reaper_reclaimed",
              "respawn_guarded","archived","specified","attached"):
        assert kc.classify_event_kind(k) == "known", k
    assert kc.classify_event_kind("verification_failed") == "significant"

def test_failure_limit_and_payload_board():
    assert kc.resolve_failure_limit({"kanban":{"failure_limit":1}}) == 1
    assert kc.resolve_failure_limit({}) == 2
    assert kc.resolve_failure_limit({"kanban":{"failure_limit":0}}) == 2
    assert kc.event_board({}) == "default"
    assert kc.event_board({"board":"human-design"}) == "human-design"
    assert kc.event_board(None) == "default"

if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn(); print("PASS", name)
    print("ALL PASS")
