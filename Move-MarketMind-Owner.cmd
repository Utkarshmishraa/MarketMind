@echo off
rem Move MarketMind (stack + data) to another Windows account on this PC: run it in the account that runs MarketMind now; the new owner's MarketMind icon finishes the move.
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\Move-MarketMindOwner.ps1" %*
