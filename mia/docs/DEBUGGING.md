# MIA Debugging Guide

## Quick health check

```bash
curl -s http://127.0.0.1:8001/health | python3 -m json.tool
```

Expected healthy response:
```json
{
  "platform": "healthy",
  "orchestrator": "healthy",
  "athena": "healthy",
  "tracker": "healthy",
  "zerodha": "connected"
}
```

---

## Service won't start — systemd

```bash
# See why a service failed
journalctl -u mia-athena -n 30 --no-pager

# Check all at once
systemctl status mia-athena mia-orchestrator mia-tracker mia-client --no-pager
```

### Common failure codes

| Code | Meaning | Fix |
|------|---------|-----|
| `resources` | EnvironmentFile not found | Copy env files — see below |
| `203/EXEC` | ExecStart binary not found | Check `/usr/local/bin/npm` or `/opt/mia-venv/bin/uvicorn` exist |
| `200/CHDIR` | WorkingDirectory missing | Rebuild Next.js to `~/mia-client-build` |
| `exit-code` | Process crashed at startup | Read journal; usually an import error |

### Missing environment files

```bash
sudo mkdir -p /etc/mia

# Orchestrator (no secrets needed for defaults)
cp orchestrator/.env.example orchestrator/.env
sudo cp orchestrator/.env /etc/mia/orchestrator.env

# Athena (Kite credentials required for live data)
sudo cp athena/app/ai/.env.local /etc/mia/athena.env
sudo chmod 600 /etc/mia/athena.env
```

### Re-install systemd units after changes

```bash
# Units are rendered from deploy/systemd/*.service.in by the installer; re-run it instead of copying:
sudo bash scripts/bootstrap-wsl.sh --app-dir /opt/mia --skip-models
sudo systemctl restart mia.target
```

---

## Python import errors

### `ModuleNotFoundError: No module named 'core.events'`

PYTHONPATH not set. The athena service needs two paths:

```bash
# Check current PYTHONPATH in the unit
grep PYTHONPATH /etc/systemd/system/mia-athena.service
# Should be:
# Environment="PYTHONPATH=/mnt/d/Projects/Market Inteli Assist/athena:/mnt/d/Projects/Market Inteli Assist/athena/app/ai"
```

### `ImportError: cannot import name 'StrEnum' from 'enum'`

Python < 3.11. `orchestrator/contracts.py` and `session.py` have a backport shim — if this appears, the shim was removed. Check those files.

### `ZoneInfoNotFoundError: 'No time zone found with key utc'`

Two issues:
1. `tzdata` not installed: `sudo /opt/mia-venv/bin/pip install tzdata`
2. Lowercase key: `ZoneInfo("utc")` → `ZoneInfo("UTC")`

---

## Node.js / Next.js issues

### `SyntaxError: Unexpected token '?'`

Node.js is too old (< 18). Ubuntu 22.04 ships Node 12 by default.

```bash
node --version   # should be v20.x.x
```

If not:
```bash
# Remove conflicting packages
sudo apt-get remove -y nodejs libnode-dev libnode72 && sudo apt-get autoremove -y

# Install Node 20 via NodeSource (repo added by setup.sh)
sudo apt-get install -y nodejs
node --version
```

Alternative via nvm:
```bash
curl -o- https://raw.githubusercontent.com/nvm-sh/nvm/v0.39.7/install.sh | bash
source ~/.bashrc && nvm install 20 && nvm use 20
```

### `EPERM: operation not permitted, chmod` during `npm ci`

`/mnt/d/` (NTFS) doesn't support `chmod`. Build in WSL native filesystem:

```bash
cp -r "/mnt/d/Projects/Market Inteli Assist/athena/app/client" ~/mia-client-build
cd ~/mia-client-build && npm ci && npm run build
cp -r ~/mia-client-build/.next "/mnt/d/Projects/Market Inteli Assist/athena/app/client/"
```

### `npm` not found in systemd (runs as root)

nvm is user-specific; root has no PATH to it:

```bash
sudo ln -sf "$(which npm)" /usr/local/bin/npm
sudo ln -sf "$(which node)" /usr/local/bin/node
```

---

## Python venv issues

### `Error: [Errno 1] Operation not permitted` creating venv

NTFS can't hold symlinks. Venv must be on WSL native filesystem:

```bash
# Correct location
sudo python3 -m venv /opt/mia-venv
sudo /opt/mia-venv/bin/pip install -r orchestrator/requirements.txt
```

---

## Health endpoint shows services "unreachable"

Check each service directly:

```bash
curl -s http://127.0.0.1:8000/health    # Athena
curl -s http://127.0.0.1:8002/api/tracker/status  # Tracker
ss -tlnp | grep -E '8000|8001|8002|3000'  # All ports bound?
```

If ports are bound but orchestrator still reports unreachable:
- Verify `import httpx` is in `orchestrator/api.py` (it was missing once)
- Check that `httpx` is installed: `sudo /opt/mia-venv/bin/pip show httpx`

---

## Ports already in use

```bash
# Find what's using a port
ss -tlnp | grep 8001
# Kill by PID
sudo kill -9 <PID>
# Or restart cleanly
sudo systemctl restart mia-orchestrator
```

Old Windows `start.sh` PIDs may conflict if run before systemd:
```bash
pkill -f "uvicorn orchestrator" 2>/dev/null || true
pkill -f "uvicorn trade_tracker" 2>/dev/null || true
```

---

## WSL2 systemd not running

```bash
systemctl --version  # should work
ps -p 1 -o comm=     # should show "systemd"
```

If not: add to `%USERPROFILE%\.wslconfig` (Windows):
```ini
[wsl2]
systemd=true
localhostForwarding=true
```
Then restart: `wsl --shutdown` (PowerShell), reopen WSL.

---

## `sqlite3.OperationalError: no such table: backtest_runs`

The migration path in `wealth_db.py` previously pointed to the wrong directory
(`athena/data/migrations/` instead of `athena/app/ai/data/migrations/`), so
`_MIGRATION_SQL.exists()` returned `False` and the migration silently never ran.

**Fix already applied** (wealth_db.py now uses `_AI_ROOT / "data" / "migrations"`).

If you see this on a fresh clone, run the migration manually from Windows PowerShell:

```powershell
python scripts\run_migration.py  # or see the inline command below
```

Or directly:
```powershell
python -c "
import sqlite3
db = r'D:\Projects\Market Inteli Assist\athena\data\news.db'
sql = open(r'D:\Projects\Market Inteli Assist\athena\app\ai\data\migrations\001_add_wealth_features.sql').read()
conn = sqlite3.connect(db)
for s in sql.split(';'):
    s = s.strip()
    if s:
        try: conn.execute(s)
        except: pass
conn.commit(); print('done')
"
```

---

## Checking which commit introduced a bug

```bash
git log --oneline -10
git show <commit-hash> -- orchestrator/api.py
git diff HEAD~1 HEAD -- orchestrator/
```
