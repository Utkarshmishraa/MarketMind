@echo off
rem Update MarketMind: git pull this checkout, then deploy inside WSL (MIA + AIAD) and show health.
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\Update-MarketMind.ps1" %*
