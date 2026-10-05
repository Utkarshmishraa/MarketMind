@echo off
rem Morning check (T-255): GO / NO-GO for the session on this machine. Read-only; changes nothing.
title MarketMind Morning Check
cd /d "%~dp0"
wsl.exe -d Ubuntu-22.04 -u root -- env FORCE_COLOR=1 marketmind go-no-go %*
echo.
pause
