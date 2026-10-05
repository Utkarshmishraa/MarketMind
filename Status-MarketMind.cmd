@echo off
rem Status MarketMind: role, commit, services, Kite, signal engine, last night, timers, disk. Read-only.
title MarketMind Status
cd /d "%~dp0"
wsl.exe -d Ubuntu-22.04 -u root -- env FORCE_COLOR=1 marketmind overview %*
echo.
pause
