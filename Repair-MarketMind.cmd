@echo off
rem Check and repair this MarketMind machine (GPU in WSL, WSL, local AI, VS Code WSL extension, terminal profile, health).
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\Repair-MarketMind.ps1" %*
