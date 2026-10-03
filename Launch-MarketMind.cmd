@echo off
rem MarketMind: double-click after cloning. First run installs everything (asks for administrator once),
rem creates the "MarketMind" desktop icon, and opens VS Code inside WSL with the live server logs.
setlocal
cd /d "%~dp0"
if not exist "mia\scripts\bootstrap-wsl.sh" (
  echo Fetching the MIA and AIAD projects...
  git submodule update --init --recursive || (echo Git is required: https://git-scm.com & pause & exit /b 1)
)
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\Install-DesktopLauncher.ps1"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\Start-MarketMind.ps1"
