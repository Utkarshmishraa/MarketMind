@echo off
rem Run the self-healing fault drills (after the close only; refuses on a trading day before 15:45 IST).
title MarketMind - Fault Drills
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\Run-FaultDrills.ps1" %*
