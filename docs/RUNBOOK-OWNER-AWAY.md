# If something goes wrong (owner + Codex, while Claude is away)

Decision support only: nothing here places, changes or cancels an order. Never read or print secrets. Never log in to Kite
from anything but the owner's own browser. Commands: run from `D:\MarketMind` in PowerShell (one list: docs/COMMANDS.md).

Check in this order; stop at the first one that explains it.

| What you see | Check | Fix |
|---|---|---|
| Phone / Tailscale link does not open (`utkarsh-1.tailfa041a.ts.net` "cannot be reached") | `& "C:\Program Files\Tailscale\tailscale.exe" status` says "Tailscale is stopped" | Owner: tray icon -> Tailscale -> Connect (sign in if asked). Then `tailscale.exe serve status` must show `https://utkarsh-1... -> http://127.0.0.1:4000`. Do not change Tailscale settings. |
| http://127.0.0.1:4000 does not open; `docker ps` shows no `marketmind-prod-*` | The evening rest ran (`local-data\docker\watchdog\rest-log.jsonl`, event `rest`) or the PC restarted | `powershell -NoProfile -ExecutionPolicy Bypass -File scripts\mm.ps1 start` then log in to Kite. Normal every morning (T-2063). |
| `mm start` prints `stack start FAILED` | the line above it names the cause | `powershell -NoProfile -ExecutionPolicy Bypass -File deploy\docker\Run-Docker.ps1 -Action up -Ref (Get-Content local-data\deploy-smoke\last-good.txt) -ReuseImages` shows the real error. 26 Oct: a missing container stopped it (fixed in 192b452 on develop; until that is live, this direct command is the workaround if it recurs). |
| Containers up, a page broken or wrong after a deploy | `docker ps` health; `local-data\deploy-smoke\latest.txt` | Put the last good build back: `powershell -NoProfile -ExecutionPolicy Bypass -File scripts\mm.ps1 rollback` (whole app off-market; in market hours one service: `rollback <sha> <service>`). `-DryRun` first shows what it will do. |
| "Kite not connected" / "session expired" | System page -> Kite | Owner logs in at http://127.0.0.1:4000/system#kite. A single 403 on one quote is NOT a logout (T-2064). |
| Readiness NO-GO in the morning | the line after "NO-GO because" | "Last night's batch chain" right after a release or a skipped night is expected; anything else: do not hot-fix in session, run the session on the deployed release (docs/PROCESS.md) and write it in the board. |
| Slow pages after the close | System -> Slow pages | Expected while the backtest rebuild / after-close chain runs; it ends with "Machine can close at ~HH:MM". |

Never: deploy or hotfix (Claude only), change deploy/ops.conf or the gate, delete Docker volumes or backups, stop the
stack during 08:15-15:45 on a trading day, or flip any trading switch (option ideas stay paper only, T-2018).

Codex: when one of these happens, give the owner the exact row above, record it on the board (`tasks.py add`, P1, with
the time and what you saw), and do not change the live stack yourself.
