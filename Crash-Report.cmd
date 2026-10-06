@echo off
rem T-350: one-click READ-ONLY crash report after a crash. Changes nothing; paste the screen back.
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\Collect-CrashReport.ps1" %*
pause
