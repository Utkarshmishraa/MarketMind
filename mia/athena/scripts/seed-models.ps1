<#
.SYNOPSIS
    Download the default LLM model for Athena.

.DESCRIPTION
    Reads MODELS_DIR from .env (defaults to <project>/data/models) and
    downloads the Llama-3 8B Q4_K_M GGUF file from Hugging Face if it
    is not already present.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts\seed-models.ps1
#>
[CmdletBinding()]
param()

$ErrorActionPreference = "Stop"

$ROOT     = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$ENV_FILE = Join-Path $ROOT ".env"

# Load MODELS_DIR from .env
$MODELS_DIR = $null
if (Test-Path $ENV_FILE) {
    foreach ($line in (Get-Content $ENV_FILE -Encoding UTF8)) {
        $line = $line.Trim()
        if ($line -match "^MODELS_DIR\s*=\s*(.+)$") {
            $MODELS_DIR = $Matches[1].Trim()
        }
    }
}

if (-not $MODELS_DIR) {
    $MODELS_DIR = Join-Path $ROOT "data\models"
} elseif (-not [System.IO.Path]::IsPathRooted($MODELS_DIR)) {
    $MODELS_DIR = Join-Path $ROOT $MODELS_DIR
}

New-Item -ItemType Directory -Force -Path $MODELS_DIR | Out-Null

$MODEL_FILE = Join-Path $MODELS_DIR "llama-3-8b-q4_K_M.gguf"
$MODEL_URL  = "https://huggingface.co/bartowski/Meta-Llama-3-8B-Instruct-GGUF/resolve/main/Meta-Llama-3-8B-Instruct-Q4_K_M.gguf"

if (Test-Path $MODEL_FILE) {
    Write-Host "Model already exists at $MODEL_FILE"
    exit 0
}

Write-Host "Downloading Llama 3 8B Q4_K_M (~4.7 GB) to $MODEL_FILE ..."
Write-Host "This may take a while depending on your connection speed."

$ProgressPreference = "SilentlyContinue"   # hides the slow progress bar in PS
Invoke-WebRequest -Uri $MODEL_URL -OutFile $MODEL_FILE -UseBasicParsing
$ProgressPreference = "Continue"

Write-Host "Done. Model saved to $MODEL_FILE"
