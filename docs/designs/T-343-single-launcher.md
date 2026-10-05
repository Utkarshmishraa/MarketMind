# T-343 One launcher

User (6 Oct 2026): "I don't want to click each launcher for it to register... handle all by a single launcher."

- **Decision**: `Invoke-MmEnsureRegistrations` (scripts/MarketMind-Ops.ps1) is the only implementation of "make Windows-side registrations
  current": desktop icons (stamp `%LOCALAPPDATA%\MarketMind\desktop-icons.stamp` = version + installer hash + destination), the evening-study and
  WSL-watchdog tasks (stamp `tasks.stamp`; live machines only), WSL timers (`marketmind post-update --check`, then `post-update`).
  Called by Start-MarketMind.ps1 (every launch) and Update-MarketMind.ps1 (`-Force -SkipWsl`; the update runs post-update itself).
- **Safety**: every step try/caught, one line each, logged to `launch.log`; never fails the launch. In the freeze window only registrations
  and read-only checks run (no post-update fixes, no Update/Repair).
- **Desktop surface**: MarketMind, MarketMind Update, MarketMind Repair, MarketMind Tools (scripts/MarketMind-Tools.ps1 menu or
  `-Name`). Old `.cmd` files remain; stale desktop shortcuts are removed only when they target this folder.
- **Tests**: scripts/tests/Test-OpsScripts.ps1 (idempotency on a temp LOCALAPPDATA/Desktop, stale removal, frozen state), tests/ops/test_t343_single_launcher.py.
