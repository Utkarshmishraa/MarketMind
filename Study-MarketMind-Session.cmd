@echo off
rem After the market: export today's session if needed, import it for the study and write the aggregate report into
rem evidence\sessions\<date>-<host>\ (no WSL commands needed). Then ask Claude to review and commit that folder.
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\Study-MarketMindSession.ps1" %*
