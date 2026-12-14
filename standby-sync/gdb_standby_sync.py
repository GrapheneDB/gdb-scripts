#!/usr/bin/env python3
"""
Keep a standby GrapheneDB database up to date with the latest snapshot of a
production database.

Usage:
  python3 gdb_standby_sync.py --origin <PROD_DB_ID> --target <STANDBY_DB_ID>

  --origin  production database. It is only READ (its details and snapshot
            list); it is never resumed, paused, restarted or restored.
  --target  standby database that receives the snapshot. It must be on the
            same plan as the origin.

API credentials are read from environment variables, so they don't end up
in your crontab or shell history:
  GDB_CLIENT_ID      API client ID     (Console > Organization > API clients)
  GDB_CLIENT_SECRET  API client secret

Each run:
  1. Checks that both databases are on the same plan.
  2. Finds the newest ready snapshot of the origin (scheduled or manual).
  3. Wakes the target up.
  4. Restores the snapshot into the target.
  5. Pauses the target again.

Schedule it once a day, e.g. with cron:
  30 4 * * *  GDB_CLIENT_ID=... GDB_CLIENT_SECRET=... /usr/bin/python3 /opt/gdb/gdb_standby_sync.py --origin <PROD_DB_ID> --target <STANDBY_DB_ID> >> /var/log/gdb_standby_sync.log 2>&1

A run usually takes around 15 minutes. It exits with a non-zero code on any
failure, so your scheduler can alert you.
Requirements: Python 3.8+, no extra packages.
"""

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

API = "https://api.db.graphenedb.com"
POLL_SECONDS = 20
OPERATION_TIMEOUT = 3 * 60 * 60  # max wait for any single operation
FAILED_STATUSES = {"failed", "error", "errored", "cancelled", "canceled", "aborted"}


def log(msg):
    ts = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    print(f"[{ts}] {msg}", flush=True)


class Api:
    def __init__(self, client_id, client_secret):
        self.client_id = client_id
        self.client_secret = client_secret
        self.token = None
        self.token_at = 0

    def _token(self):
        # Tokens last one hour; refresh after 50 minutes.
        if self.token and time.time() - self.token_at < 50 * 60:
            return self.token
        body = urllib.parse.urlencode({
            "client_id": self.client_id,
            "client_secret": self.client_secret,
            "grant_type": "client_credentials",
        }).encode()
        req = urllib.request.Request(f"{API}/organizations/oauth/token", data=body, method="POST")
        with urllib.request.urlopen(req, timeout=30) as r:
            self.token = json.load(r)["access_token"]
        self.token_at = time.time()
        return self.token

    def call(self, method, path, payload=None, busy_retries=0):
        """
        Call the API. Retries network and server errors a few times. If
        busy_retries is set, also waits (1 min per retry) while the database
        is busy with another operation.
        """
        data = json.dumps(payload).encode() if payload is not None else None
        busy_logged = False
        errors = 0
        while True:
            req = urllib.request.Request(f"{API}{path}", data=data, method=method, headers={
                "Authorization": f"Bearer {self._token()}",
                "Content-Type": "application/json",
            })
            try:
                with urllib.request.urlopen(req, timeout=60) as r:
                    raw = r.read()
                    return json.loads(raw) if raw else {}
            except urllib.error.HTTPError as e:
                text = e.read().decode(errors="replace")
                if e.code == 400 and "INVALID_DATABASE_STATE_FOR_OPERATION" in text and busy_retries > 0:
                    if not busy_logged:
                        log("  The database is still busy, waiting for it to be ready...")
                        busy_logged = True
                    busy_retries -= 1
                    time.sleep(60)
                    continue
                if e.code >= 500 and errors < 4:
                    errors += 1
                    time.sleep(30)
                    continue
                raise RuntimeError(f"{method} {path} failed: HTTP {e.code} {text}") from None
            except urllib.error.URLError:
                if errors < 4:
                    errors += 1
                    time.sleep(30)
                    continue
                raise


def db(db_id, suffix=""):
    return f"/deployments/databases/graphneo/{db_id}{suffix}"


def run_operation(api, db_id, action, label, payload=None):
    """Start an action (start, restore, pause) and wait until its operation finishes."""
    res = api.call("POST", db(db_id, f"/{action}"), payload or {}, busy_retries=30)
    op_id = res.get("operationId")
    if not op_id:
        raise RuntimeError(f"{label}: the API did not return an operation id ({res}).")

    deadline = time.time() + OPERATION_TIMEOUT
    last_step = None
    while time.time() < deadline:
        ops = api.call("GET", db(db_id, "/operations")).get("operations", [])
        op = next((o for o in ops if o.get("id") == op_id), None)
        if op:
            status = (op.get("status") or "").lower()
            step = next((s.get("name") for s in op.get("steps") or [] if s.get("status") == "running"), None)
            if step and step != last_step:
                log(f"  {label}: {step}")
                last_step = step
            if status == "finished":
                log(f"  {label}: finished in {op.get('durationInSeconds', '?')}s")
                return
            if status in FAILED_STATUSES:
                raise RuntimeError(f"{label} failed (operation {op_id}, status '{status}').")
        time.sleep(POLL_SECONDS)
    raise TimeoutError(f"{label} did not finish within {OPERATION_TIMEOUT // 60} minutes.")


def plan_of(info):
    plan = info.get("plan")
    if isinstance(plan, dict):
        plan = plan.get("name") or plan.get("id")
    return str(plan).strip().lower() if plan else None


def main():
    parser = argparse.ArgumentParser(
        description="Restore the latest snapshot of a production database into a standby database.")
    parser.add_argument("--origin", required=True, help="ID of the production database (read only)")
    parser.add_argument("--target", required=True, help="ID of the standby database to restore into")
    args = parser.parse_args()
    origin, target = args.origin, args.target

    client_id = os.environ.get("GDB_CLIENT_ID")
    client_secret = os.environ.get("GDB_CLIENT_SECRET")
    if not client_id or not client_secret:
        sys.exit("Set GDB_CLIENT_ID and GDB_CLIENT_SECRET (API client credentials).")
    if origin == target:
        sys.exit("--origin and --target must be different databases.")
    api = Api(client_id, client_secret)

    # 1. Same plan check (a snapshot can only be restored into the same plan).
    origin_info = api.call("GET", db(origin))
    target_info = api.call("GET", db(target))
    origin_plan, target_plan = plan_of(origin_info), plan_of(target_info)
    if not origin_plan or not target_plan:
        raise RuntimeError("Could not read the plan of the origin or target database.")
    if origin_plan != target_plan:
        raise RuntimeError(
            f"Plan mismatch: origin is on '{origin_plan}' but target is on '{target_plan}'. "
            "Change the target to the same plan as the origin and run again.")
    log(f"Both databases are on plan '{origin_plan}'.")

    origin_env = origin_info.get("environmentId")
    if not origin_env:
        raise RuntimeError("Could not find the environment of the origin database.")

    # 2. Newest ready snapshot of the origin, scheduled or manual.
    snapshots = []
    for kind in ("scheduled", "manual"):
        for s in api.call("GET", db(origin, f"/snapshots/{kind}")).get("snapshots", []):
            if s.get("snapshotId") and s.get("createdAt") and s.get("status", "ready") == "ready":
                snapshots.append((s["createdAt"], s["snapshotId"], kind))
    if not snapshots:
        raise RuntimeError("The origin database has no ready snapshots.")
    snap_date, snap_id, kind = max(snapshots)
    log(f"Latest snapshot of origin: {kind}, taken at {snap_date}.")

    # 3. Wake the target up if it is paused.
    if api.call("GET", db(target, "/status")).get("state") == "paused":
        log("Waking up the target database...")
        run_operation(api, target, "start", "Wake up")

    # 4. Restore the snapshot into the target.
    log("Restoring the snapshot into the target...")
    run_operation(api, target, "restore", "Restore",
                  {"snapshotEnvironmentId": origin_env, "snapshotId": snap_id})

    # 5. Pause the target again. Right after a restore the database can stay
    #    busy for a few minutes; the pause waits for it.
    log("Pausing the target database...")
    run_operation(api, target, "pause", "Pause")

    log(f"Done. The target holds the data from {snap_date} and is paused.")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        log(f"ERROR: {e}")
        sys.exit(1)
