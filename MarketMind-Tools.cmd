@echo off
rem MarketMind Tools (T-343): one menu for Morning Check, Study session, Phone access, F&O ban list, Signal engine mode, Status, Build data, Fault drills.
rem Also: MarketMind-Tools.cmd morning   (or study, export, import, phone-on, phone-off, ban-list, engine, status, data, drills)
title MarketMind Tools
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\MarketMind-Tools.ps1" %*
