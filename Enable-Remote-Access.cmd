@echo off
rem T-304: reach MIA from the phone anywhere over private Tailscale (no public IP, no router port; asks for administrator once).
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\Set-RemoteAccess.ps1" %*
