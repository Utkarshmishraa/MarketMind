@echo off
rem MarketMind: double-click after cloning. First run installs everything (asks for administrator once); every run starts the stack, registers the desktop icons, scheduled tasks and timers (T-343), and opens VS Code inside WSL.
setlocal
cd /d "%~dp0"
if not exist "mia\scripts\bootstrap-wsl.sh" (echo MIA folder missing: clone again from https://github.com/Utkarshmishraa/MarketMind & pause & exit /b 1)
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\Start-MarketMind.ps1"
