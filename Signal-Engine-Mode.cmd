@echo off
rem Choose the signal engine mode on this machine: observe (safe) or submit (typed confirmation).
title MarketMind - Signal Engine Mode
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\Set-SignalEngineMode.ps1" %*
