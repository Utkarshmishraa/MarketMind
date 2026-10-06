@echo off
rem T-380: read-only LAN access diagnosis; writes %LOCALAPPDATA%\MarketMind\lan-diagnose-<stamp>.txt.
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\Diagnose-LanAccess.ps1" %*
