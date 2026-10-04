#!/bin/bash
set -e

source "$(dirname "$0")/../.env"
mkdir -p "$MODELS_DIR"

MODEL_URL="https://huggingface.co/bartowski/Meta-Llama-3-8B-Instruct-GGUF/resolve/main/Meta-Llama-3-8B-Instruct-Q4_K_M.gguf"
OUTPUT="$MODELS_DIR/llama-3-8b-q4_K_M.gguf"

if [[ -f "$OUTPUT" ]]; then
	echo "Model already exists at $OUTPUT"
	exit 0
fi

echo "Downloading Llama 3 8B Q4_K_M (~4.7 GB)..."
curl -L "$MODEL_URL" -o "$OUTPUT" --progress-bar
echo "Done. Model saved to $OUTPUT"
