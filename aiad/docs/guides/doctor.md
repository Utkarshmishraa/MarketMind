# ai-router doctor User Guide

## What doctor checks

The `ai-router doctor` command reports on your environment. It shows:

- **Hardware**: OS, CPU, RAM, and GPU VRAM.
- **Ollama status**: Whether Ollama is reachable and its version.
- **Installed models**: Their names, sizes, quantization, and declared capabilities.

This command is **read-only** and does not start, stop, download, load, or unload models. It also does not interact with cloud providers.

## Reading the output

The output includes:

- **System information**: OS, CPU, RAM, and GPU details.
- **Ollama status**: Whether Ollama is reachable and its version.
- **Model list**: Installed models with their capabilities.
- **Warnings**: Problems it noticed, listed after the model list (see Troubleshooting). Use `ai-router doctor --endpoint <url>` to check a different Ollama endpoint.

The exit code is `0` if Ollama is reachable, and `1` if it is not.

## Troubleshooting

- **Ollama is not reachable**: Start Ollama manually. No cloud fallback is used.
- **No Qwen-family model installed**: Install a Qwen model using the Ollama CLI. AIAD does not automatically download models.
- **Cloud-backed Ollama models detected**: These models are excluded from LOCAL_ONLY mode.
- **Ollama endpoint is not loopback**: Inference may not be verified as local or private.
- **GPU has less than 10% VRAM free**: A resident model may be using VRAM from another application.
