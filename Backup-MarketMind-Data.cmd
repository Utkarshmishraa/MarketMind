@echo off
rem Copy the newest verified MarketMind backup (nightly snapshot or after-close copy) to an external disk, SHA-256 checked.
rem Usage: double-click (E:\MarketMind-Backups), or: Backup-MarketMind-Data.cmd F:\MarketMind-Backups
title MarketMind - Backup to external disk
cd /d "%~dp0"
if "%~1"=="" (
  powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0deploy\docker\Copy-BackupToDrive.ps1"
) else (
  powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0deploy\docker\Copy-BackupToDrive.ps1" -Target "%~1"
)
echo.
pause
