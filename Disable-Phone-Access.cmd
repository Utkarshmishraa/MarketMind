@echo off
rem T-231: switch phone access off (removes the port proxy and the firewall rule; asks for administrator once).
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\Set-PhoneAccess.ps1" -Disable %*
