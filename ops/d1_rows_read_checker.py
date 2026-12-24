#!/usr/bin/env python3
"""D1 rows-read alert checker. Threshold exactly 3.5M rows-read/day (70% of 5M).
Source: Cloudflare GraphQL d1AnalyticsAdaptiveGroups (real analytics, not REST insights).
Alert semantics: account-wide total >=3.5M OR any single database >=3.5M.
Quota is account-wide, so per-database-only alerting (prior version) could miss exhaustion.
Env var NAMES only: CLOUDFLARE_GROWTHWEB_EMAIL, CLOUDFLARE_GROWTHWEB_API_KEY,
CLOUDFLARE_PAGES_ACCOUNT_ID (loaded from box profile .env / ~/.env if not in environ).
Exit: 0 ok, 1 alert, 2 error. On alert/error writes a deduped escalation request to
~/.hermes/jimmy-inbox/requests/ (polled by hermes-inbox-watch -> Jimmy report/morning brief)
and always writes ~/.hermes/logs/d1-rows-read-latest.json. Daily poll is the named
backstop: Cloudflare has no D1 quota webhook.
"""
import json, os, sys, urllib.request, urllib.error
from datetime import datetime, timezone
from pathlib import Path

THRESHOLD_ROWS = 3_500_000
ENV_FILES = [Path("/home/ubuntu/.hermes/profiles/orchestrator/.env"),
             Path("/home/ubuntu/.hermes/profiles/george/.env"),
             Path.home() / ".env"]

def load_env():
    env = dict(os.environ)
    for f in ENV_FILES:
        if f.exists():
            for line in f.read_text(errors="ignore").splitlines():
                line = line.strip()
                if "=" in line and not line.startswith("#"):
                    k, _, v = line.partition("=")
                    env.setdefault(k.strip(), v.strip().strip('"').strip("'"))
    return env

def evaluate(rows_by_db, threshold=THRESHOLD_ROWS):
    """rows_by_db: {name: rows}. Returns (alert: bool, total: int, reasons: list)."""
    total = sum(rows_by_db.values())
    reasons = []
    if total >= threshold:
        reasons.append(f"account total {total:,} >= {threshold:,}")
    for name, rows in sorted(rows_by_db.items()):
        if rows >= threshold:
            reasons.append(f"{name} {rows:,} >= {threshold:,}")
    return bool(reasons), total, reasons

def fetch_live(env, date_utc):
    email = env.get("CLOUDFLARE_GROWTHWEB_EMAIL")
    key = env.get("CLOUDFLARE_GROWTHWEB_API_KEY")
    acct = env.get("CLOUDFLARE_PAGES_ACCOUNT_ID")
    if not (email and key and acct):
        raise RuntimeError("missing env vars CLOUDFLARE_GROWTHWEB_EMAIL/CLOUDFLARE_GROWTHWEB_API_KEY/CLOUDFLARE_PAGES_ACCOUNT_ID")
    headers = {"X-Auth-Email": email, "X-Auth-Key": key, "Content-Type": "application/json"}
    def req(method, url, body=None):
        r = urllib.request.Request(url, method=method, headers=headers,
                                   data=json.dumps(body).encode() if body else None)
        with urllib.request.urlopen(r, timeout=30) as resp:
            return json.loads(resp.read().decode())
    # database id -> name
    dbs = req("GET", f"https://api.cloudflare.com/client/v4/accounts/{acct}/d1/database?per_page=100")
    if not dbs.get("success"):
        raise RuntimeError(f"d1/database list failed: {dbs.get('errors')}")
    names = {d["uuid"]: d["name"] for d in dbs.get("result") or []}
    q = """query($a:String!,$d:Date!){viewer{accounts(filter:{accountTag:$a}){
      d1AnalyticsAdaptiveGroups(limit:1000,filter:{date:$d},orderBy:[sum_rowsRead_DESC]){
        sum{rowsRead} dimensions{databaseId date}}}}}"""
    gql = req("POST", "https://api.cloudflare.com/client/v4/graphql",
              {"query": q, "variables": {"a": acct, "d": date_utc}})
    if gql.get("errors"):
        raise RuntimeError(f"GraphQL errors: {gql['errors']}")
    groups = gql["data"]["viewer"]["accounts"][0]["d1AnalyticsAdaptiveGroups"] or []
    rows = {}
    for g in groups:
        dbid = (g.get("dimensions") or {}).get("databaseId")
        rows[names.get(dbid, dbid)] = int((g.get("sum") or {}).get("rowsRead") or 0)
    return rows

def deliver(state):
    """Write latest-state file; on alert/error write deduped jimmy-inbox escalation."""
    logdir = Path.home() / ".hermes/logs"; logdir.mkdir(parents=True, exist_ok=True)
    (logdir / "d1-rows-read-latest.json").write_text(json.dumps(state, indent=2))
    if state["status"] in ("alert", "error"):
        reqdir = Path.home() / ".hermes/jimmy-inbox/requests"; reqdir.mkdir(parents=True, exist_ok=True)
        rid = f"d1-rows-read-{state['status']}-{state['date_utc'].replace('-','')}"
        path = reqdir / f"{rid}.md"
        if not path.exists():
            path.write_text(
                f"---\nid: {rid}\nfrom: d1-rows-read-check-daily\nto: muse\n"
                f"type: escalation\ncreated: {state['checked_at']}\n---\n\n"
                f"D1 rows-read {state['status'].upper()} {state['date_utc']} UTC: "
                f"account total {state.get('account_total')} vs threshold 3,500,000 (3.5M). "
                f"Per-database: {json.dumps(state.get('rows_by_db'))}. "
                f"Reasons: {'; '.join(state.get('reasons') or [])}. "
                f"Consumer: Jimmy morning brief / inbox watch. Checker: d1_rows_read_checker.py\n")
        state["escalation_file"] = str(path)
    return state

def main():
    now = datetime.now(timezone.utc)
    date_utc = now.strftime("%Y-%m-%d")
    state = {"checked_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "date_utc": date_utc,
             "threshold": THRESHOLD_ROWS}
    try:
        rows = fetch_live(load_env(), date_utc)
    except Exception as e:
        state.update(status="error", rows_by_db=None, account_total=None, reasons=[str(e)])
        deliver(state); print(f"ERROR: {e}", file=sys.stderr); return 2
    alert, total, reasons = evaluate(rows)
    state.update(status="alert" if alert else "ok", rows_by_db=rows,
                 account_total=total, reasons=reasons)
    deliver(state)
    print(f"D1 rows-read {date_utc} UTC account total {total:,} / threshold 3,500,000 (3.5M)")
    for name, r in sorted(rows.items(), key=lambda kv: -kv[1]):
        print(f"  - {name}: {r:,} rows read ({r/THRESHOLD_ROWS:.1%} of 3.5M)")
    if alert:
        print("ALERT: " + "; ".join(reasons)); return 1
    print("OK: below 3.5M threshold"); return 0

if __name__ == "__main__":
    sys.exit(main())
