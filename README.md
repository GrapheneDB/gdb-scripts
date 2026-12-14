# GrapheneDB scripts

Ready-to-use scripts for automating common tasks with the [GrapheneDB](https://www.graphenedb.com) API.

| Script | What it does |
|---|---|
| [standby-sync](standby-sync/) | Keeps a paused standby database in another region up to date with the latest snapshot of your production database. |

## Getting API credentials

All scripts use the GrapheneDB API with OAuth client credentials:

1. In the [GrapheneDB Console](https://console.graphenedb.com), go to **Organization → API clients**.
2. Create an API client and copy its **Client ID** and **Client secret**.
3. Pass them to the scripts as environment variables:

   ```bash
   export GDB_CLIENT_ID=...
   export GDB_CLIENT_SECRET=...
   ```

Keep the secret out of source control and shell history. Use your scheduler's or CI's secret storage where possible.

See the [API documentation](https://www.graphenedb.com/docs/guides/api/public-api/) for everything the API can do.

## Support

These scripts are provided as-is, under the [MIT licence](LICENSE). If you have questions or run into a problem, contact GrapheneDB support or open an issue in this repository.
