@echo off
rem Copy MarketMind's data (local-data) to an external disk as a dated, SHA-256 verified backup (T-769).
rem Usage: double-click and type the drive letter, or: Backup-MarketMind-Data.cmd E:\
title MarketMind - Backup to external disk
cd /d "%~dp0"
if "%~1"=="" (
  powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\Backup-MarketMindData.ps1"
) else (
  powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\Backup-MarketMindData.ps1" -Destination "%~1"
)
echo.
pause
