@echo off
rem T-380: LAN access OFF: removes the port proxy and the firewall rule, verifies.
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\Set-PhoneAccess.ps1" -Disable %*
