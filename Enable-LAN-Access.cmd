@echo off
rem T-380: LAN access ON (alias of Enable-Phone-Access.cmd): read-only, home network only, login required.
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\Set-PhoneAccess.ps1" %*
