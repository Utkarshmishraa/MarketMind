# MarketMind: the owner's one page

MarketMind helps you decide; it never buys, sells or changes an order. Everything below runs from PowerShell in the
`D:\MarketMind` folder. The exact commands live in one list, [COMMANDS.md](COMMANDS.md); this page tells you which one
to use and what the answer means. Every command starts with `.\scripts\mm.ps1`.

## The two copies of the app

| Copy | Open it at | What it is for |
|---|---|---|
| **Live app** | http://127.0.0.1:4000 (on your phone: the Tailscale address) | your real trading day: Kite login, live prices, alerts |
| **Local copy** | http://localhost:3000 | trying a change safely: recorded market days (or a read-only copy of today's live data), no Kite login |

There is no third copy. The addresses changed on 24 Oct 2026 (live 4000, local copy 3000): update your browser
bookmarks and run `tailscale serve --bg http://127.0.0.1:4000` once after the first deploy on the new port, so your
phone's Tailscale address reaches the app again. Older addresses (3017, 3100, 4173, 8001) are gone. Why the app is the only door to the
services, and the full list of routes: [routes and environments](architecture/routes-and-environments.md).

## Start and stop

- **Live app, start or update:** deploy a version (below). It then keeps running, also after a restart of the PC.
- **Live app, stop:** you normally never need to. If you must, use the "Stop production" line in
  [COMMANDS.md, Deploy](COMMANDS.md#deploy-powershell-only-a-sha-that-passed-the-full-gate), never during market hours.
- **Local copy, start:** the `dev up` row of the
  [command table](COMMANDS.md#start-here-one-entry-point-scriptsmmps1-owner-20-oct-2026). It prints the one address
  to open. The first start builds everything and takes a while; add `-Mirror` to see today's live data read-only.
- **Local copy, stop:** the same row with `dev down`. It also removes the local copy's images, so nothing piles up.

## Run the tests (one command)

Use the `gate` row of the [command table](COMMANDS.md#start-here-one-entry-point-scriptsmmps1-owner-20-oct-2026).
It runs every test the project has, in about 5 to 10 minutes, and ends with one line:

- **RELEASE GATE PASSED for `<version>`**: that version is safe to deploy.
- **RELEASE GATE FAILED**: do not deploy it. The log folder `local-data\gate-logs\<version>` names the failing part;
  give that to Claude or Codex.
- **Refused**: it is market time (08:15-15:45 on a trading day). Run it after 15:45.

## Deploy a version, or go back

- **Deploy:** the `deploy <sha>` row. Use only a version that passed the gate. It starts the new version, opens every
  page in a browser to check it, and goes back to the last good version by itself when a page breaks.
- **Go back:** the `rollback` row. With no version named it starts the last version that passed its check, in seconds.
  `rollback -DryRun` only says what it would do.
- **Small urgent fix during market time:** the `hotfix` row (one service only; it refuses anything risky).

## Something is red: where to look

1. **System page** of the live app (http://127.0.0.1:4000/system): Health first, then **Checks** (each check says why
   and how to fix it).
2. **Storage** tab (`/system?view=storage`): how full each data store and the disk are.
3. **Jobs** tab (`/system?view=jobs`): the nightly jobs, their errors and history.
4. Still unclear: the `smoke` row checks every page now; the newest folder in `local-data\deploy-smoke` has screenshots.
   Symptom and fix table: [OPERATIONS.md](OPERATIONS.md), section 3.

## Never do this

- **No changes during market time** (08:15-15:45 IST on trading days): no deploy, no gate, no stopping the live app.
  Only the hotfix lane works then.
- **Never log in to Kite from the local copy or from another PC.** Kite allows one login per key; a second login logs
  the live app out. The local copy refuses it on purpose.
- Never paste keys, passwords or tokens into notes, chats or tickets; never edit the files under `local-data` by hand.
- Never turn off the safety settings (SHADOW mode, approval first). MarketMind never places an order, and nothing on
  this page can make it.
