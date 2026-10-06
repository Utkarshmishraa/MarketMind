@echo off
rem T-304: switch Tailscale remote access off (removes only what Enable added; asks for administrator once).
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\Set-RemoteAccess.ps1" -Disable %*
