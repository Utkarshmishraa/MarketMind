@echo off
rem Export today's MarketMind session for the after-market study on another machine (no WSL commands needed).
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\Export-MarketMindSession.ps1" %*
