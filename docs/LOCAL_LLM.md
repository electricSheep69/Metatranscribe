# Keeping the whole chain offline

Transcription is local. Summarisation is not, unless you run a model yourself.
For meetings where the transcript should never leave the machine, this closes
the last gap.

## Option A — mlx-lm

Same framework as the transcription side:

```bash
source ~/.whisper-pipeline/venv/bin/activate
pip install mlx-lm
```

Summarise a transcript in one command:

```bash
./scripts/srt-to-text.sh ~/Documents/Transcripts/meeting.srt > /tmp/t.txt

mlx_lm.generate \
  --model mlx-community/Qwen2.5-7B-Instruct-4bit \
  --max-tokens 1500 \
  --prompt "$(cat prompts/minutes-of-meeting.md) --- TRANSCRIPT --- $(cat /tmp/t.txt)"
```

## Option B — Ollama

Friendlier if you want a chat interface or an API to script against:

```bash
brew install ollama
ollama pull qwen2.5:7b-instruct
ollama run qwen2.5:7b-instruct
```

## Honest expectations

On a 16 GB MacBook Air you are limited to roughly 3B–8B parameter models,
quantised. Compared with a frontier model they are noticeably weaker at
following multi-part formatting instructions, and they degrade on long inputs —
a 90-minute meeting transcript may exceed a comfortable context window and need
chunking.

For Hindi/Hinglish transcripts specifically, small models handle translation
less reliably than English-only summarisation.

Realistic assessment: good enough for action-item extraction and rough summaries
where privacy is the binding constraint; not as good for polished minutes you
intend to circulate. Pick per meeting rather than committing to one approach.

## Model size guidance

| Model | Disk | Comfortable on |
|---|---|---|
| `Llama-3.2-3B-Instruct-4bit` | ~2 GB | 8 GB RAM |
| `Qwen2.5-7B-Instruct-4bit` | ~4.5 GB | 16 GB RAM |
| `Mistral-Nemo-Instruct-4bit` | ~7 GB | 24 GB+ RAM |

Note that a loaded model holds its weights in RAM for as long as it runs, which
on an 8–16 GB machine competes with everything else you have open.
