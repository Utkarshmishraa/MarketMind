@echo off
rem T-231: open MIA from the phone on the HOME Wi-Fi only, behind a login (asks for administrator once).
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\Set-PhoneAccess.ps1" %*
