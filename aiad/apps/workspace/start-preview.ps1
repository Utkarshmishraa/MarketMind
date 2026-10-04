param([int]$Port = 8765)
$ErrorActionPreference = 'Stop'
$draftRoot = (Resolve-Path (Join-Path $PSScriptRoot '../..')).Path
$toolsRoot = (Resolve-Path (Join-Path $draftRoot '../aiad-ai034/src')).Path
$env:PYTHONPATH = "$draftRoot/src;$toolsRoot"
& 'D:/Projects/AIAD/.venv/Scripts/python.exe' (Join-Path $PSScriptRoot 'preview.py') --root 'D:/Projects/AIAD' --state (Join-Path $draftRoot '../aiad-preview-state') --port $Port
