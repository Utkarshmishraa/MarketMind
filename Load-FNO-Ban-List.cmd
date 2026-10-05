@echo off
rem Load the NSE FNO ban list: tries NSE first, otherwise opens Notepad for pasting it.
title MarketMind - Load FNO Ban List
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\Load-BanList.ps1" %*
