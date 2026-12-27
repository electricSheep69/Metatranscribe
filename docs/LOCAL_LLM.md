# Keeping the whole chain offline

Transcription runs locally. Summarisation is only offline if you also run a
local LLM.

## Option A — mlx-lm

Install `mlx-lm` in a separate tool environment or inside your project venv:

```bash
uv tool install mlx-lm
```

Extract plain text from an SRT and summarise:

```bash
metatranscribe convert ~/Documents/meeting.srt --to txt -o /tmp/t.txt

mlx_lm.generate \
  --model mlx-community/Qwen2.5-7B-Instruct-4bit \
  --max-tokens 1500 \
  --prompt "$(cat prompts/minutes-of-meeting.md) --- TRANSCRIPT --- $(cat /tmp/t.txt)"
```

## Option B — Ollama

```bash
brew install ollama
ollama pull qwen2.5:7b-instruct
ollama run qwen2.5:7b-instruct
```

## Honest expectations

On a 16 GB MacBook Air you are limited to roughly 3B–8B parameter quantised
models. They work well for action-item extraction and rough summaries where
privacy is the binding constraint, and are weaker than frontier models at long
multi-part Hindi/Hinglish minutes.

## Model size guidance

| Model | Disk | Comfortable on |
|---|---|---|
| `Llama-3.2-3B-Instruct-4bit` | ~2 GB | 8 GB RAM |
| `Qwen2.5-7B-Instruct-4bit` | ~4.5 GB | 16 GB RAM |
| `Mistral-Nemo-Instruct-4bit` | ~7 GB | 24 GB+ RAM |
