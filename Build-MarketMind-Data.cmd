@echo off
rem Build this machine's replay/backtest data from its Kite login (after the close). Refuses in market hours.
title MarketMind - Build Data
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\Build-MarketMindData.ps1" %*
