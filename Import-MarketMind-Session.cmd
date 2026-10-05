@echo off
rem Import a MarketMind session file exported on another machine (no WSL commands needed).
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\Import-MarketMindSession.ps1" %*
