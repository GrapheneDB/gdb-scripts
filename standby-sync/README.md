# Standby sync

Keeps a **standby database in another region** up to date with the latest snapshot of your production database, so your data stays available even if your main region has an outage.

The standby stays **paused** almost all the time, so it costs only a fraction of a running database. Once a day the script:

1. Checks that both databases are on the same plan.
2. Finds the newest ready snapshot of your production database, scheduled or on-demand.
3. Wakes the standby up.
4. Restores that snapshot into it.
5. Pauses the standby again.

Your production database is **only read from**: the script never stops, pauses or restores it. A run usually takes around 15 minutes.

## Requirements

- Python 3.8 or later. No extra packages.
- A GrapheneDB API client (see [Getting API credentials](../README.md#getting-api-credentials)).
- A standby database:
  - in a different region from production
  - **on the same plan as production** (a snapshot can only be restored into a database on the same plan)
  - paused

## Usage

```bash
GDB_CLIENT_ID=... GDB_CLIENT_SECRET=... \
  python3 gdb_standby_sync.py --origin <PRODUCTION_DB_ID> --target <STANDBY_DB_ID>
```

| Option | Description |
|---|---|
| `--origin` | ID of the production database. Read only. |
| `--target` | ID of the standby database that receives the snapshot. |

Example output:

```
[2026-12-14 10:00:46 UTC] Both databases are on plan 'ds3'.
[2026-12-14 10:00:47 UTC] Latest snapshot of origin: scheduled, taken at 2026-12-14T04:00:12.000Z.
[2026-12-14 10:00:47 UTC] Waking up the target database...
[2026-12-14 10:04:53 UTC]   Wake up: finished in 240s
[2026-12-14 10:04:53 UTC] Restoring the snapshot into the target...
[2026-12-14 10:08:18 UTC]   Restore: finished in 195s
[2026-12-14 10:08:18 UTC] Pausing the target database...
[2026-12-14 10:12:43 UTC]   Pause: finished in 132s
[2026-12-14 10:12:43 UTC] Done. The target holds the data from 2026-12-14T04:00:12.000Z and is paused.
```

The script exits with a non-zero code if anything fails, for example a plan mismatch, so your scheduler can alert you.

## Scheduling

Run it once a day, some time after your daily snapshot is taken. For example, with cron:

```cron
30 4 * * *  GDB_CLIENT_ID=... GDB_CLIENT_SECRET=... /usr/bin/python3 /opt/gdb/gdb_standby_sync.py --origin <PRODUCTION_DB_ID> --target <STANDBY_DB_ID> >> /var/log/gdb_standby_sync.log 2>&1
```

A scheduled CI job (GitHub Actions, GitLab CI, etc.) works just as well. Store the client ID and secret as CI secrets.

## If your main region is unavailable

- **To access your data:** resume the standby from the Console and connect to it. It holds your data as of the latest snapshot.
- **To keep your application running:** use the **Switch DNS** feature to point your current connection URL at the standby, so you don't need to change your application's configuration.

Pause or delete the standby again once your main region is back, and make sure the daily sync is not running while you use the standby as your live database, or it will be overwritten.

## Cost

You pay for the standby database while paused, plus its running time during each sync. The standby doesn't need its own snapshot policy, because it's refreshed from your production snapshots. See the plan prices in the Console.
