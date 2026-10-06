@echo off
rem T-380: LAN access OFF (alias of Disable-Phone-Access.cmd): removes the port proxy and the firewall rule, verifies.
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\Set-PhoneAccess.ps1" -Disable %*
