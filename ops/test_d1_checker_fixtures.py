#!/usr/bin/env python3
"""Fixture tests for d1_rows_read_checker.evaluate + deliver dedupe. Exit 0 = all pass."""
import importlib.util, pathlib, sys, tempfile, os
spec = importlib.util.spec_from_file_location(
    "checker", pathlib.Path(__file__).with_name("d1_rows_read_checker.py"))
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
fails = []
def check(name, rows, want_alert):
    alert, total, reasons = m.evaluate(rows)
    ok = alert == want_alert
    print(f"{'PASS' if ok else 'FAIL'} fixture {name}: alert={alert} total={total:,} reasons={reasons}")
    if not ok: fails.append(name)
check("known-good under threshold", {"a": 100_000, "b": 200_000}, False)
check("known-bad account total over, each db under (quota semantics)",
      {"yhg": 2_400_000, "sentinel": 800_000, "sheplanted": 500_000}, True)
check("known-bad single db over", {"yhg": 5_000_000, "a": 10}, True)
check("edge exactly 3.5M", {"a": 3_500_000}, True)
check("edge 3,499,999", {"a": 3_499_999}, False)
# error/delivery fixture: escalation file written once (dedupe), in temp HOME
with tempfile.TemporaryDirectory() as td:
    os.environ["HOME"] = td; pathlib.Path.home = lambda: pathlib.Path(td)
    st = {"checked_at": "2026-12-24T20:00:00Z", "date_utc": "2026-12-24",
          "threshold": 3_500_000, "status": "alert", "account_total": 3_700_000,
          "rows_by_db": {"yhg": 3_700_000}, "reasons": ["account total 3,700,000 >= 3,500,000"]}
    m.deliver(dict(st)); m.deliver(dict(st))
    reqs = list((pathlib.Path(td)/".hermes/jimmy-inbox/requests").glob("*.md"))
    ok = len(reqs) == 1 and "type: escalation" in reqs[0].read_text()
    print(f"{'PASS' if ok else 'FAIL'} fixture delivery dedupe: {len(reqs)} escalation file(s)")
    if not ok: fails.append("delivery")
print("ALL TESTS PASSED" if not fails else f"FAILURES: {fails}")
sys.exit(1 if fails else 0)
