# Local Meeting Transcription Pipeline

A fully offline meeting-transcription workflow for Apple Silicon Macs. Record a
call, get a timestamped transcript, feed it to an LLM for minutes. No cloud
transcription service, no API keys, no per-minute fees — the audio never leaves
your machine.

Built around [`mlx-whisper`](https://github.com/ml-explore/mlx-examples), Apple's
MLX port of OpenAI Whisper, which runs on the GPU of M-series Macs.

> Tested on a MacBook Air M4 (macOS Sequoia) with Hindi/Hinglish meeting audio.

---

## The pipeline

```
Google Meet ──▶ OBS Studio ──▶ folder watcher ──▶ mlx-whisper ──▶ .srt ──▶ LLM ──▶ Minutes
              (local record)     (fswatch)        (local, GPU)            (your choice)
```

Everything up to the final step runs entirely on your Mac and works with Wi-Fi
switched off.

---

## Quick start

```bash
git clone https://github.com/<you>/meet-mom-pipeline.git
cd meet-mom-pipeline
./install.sh
```

The installer checks for Homebrew, installs `ffmpeg` and `fswatch`, creates a
Python virtual environment at `~/.whisper-pipeline/venv`, installs
`mlx-whisper`, and writes a default config to `~/.config/meet-mom/config.sh`.

Then transcribe something:

```bash
./scripts/transcribe.sh ~/Movies/meeting.mkv
```

First run downloads the Whisper model (~1.6 GB) from Hugging Face. Every run
after that is fully offline.

---

## Usage

### One-off transcription

```bash
# Default language (set in config)
./scripts/transcribe.sh recording.mkv

# Override language
./scripts/transcribe.sh recording.mkv en

# Translate any language to English instead of transcribing
./scripts/transcribe.sh recording.mkv hi translate
```

Accepts anything ffmpeg can decode — `.mkv`, `.mp4`, `.mov`, `.mp3`, `.m4a`,
`.wav`. There is no need to convert video to audio first; Whisper extracts the
audio internally.

### Automatic transcription (watch a folder)

```bash
./scripts/watch.sh
```

Watches your recording folder and transcribes any new media file that appears.
Stop an OBS recording, walk away, and the transcript shows up a few minutes
later with a desktop notification.

To run it permanently in the background, see
[`docs/AUTOSTART.md`](docs/AUTOSTART.md).

### Strip timestamps from an SRT

Useful when pasting into an LLM that you'd rather feed clean prose:

```bash
./scripts/srt-to-text.sh transcript.srt > transcript.txt
```

### macOS Shortcut (GUI, no terminal)

A point-and-click version with a Finder file picker and a language menu:
[`shortcuts/SHORTCUT_SETUP.md`](shortcuts/SHORTCUT_SETUP.md).

---

## Configuration

Edit `~/.config/meet-mom/config.sh` (created by the installer):

```sh
WHISPER_MODEL="mlx-community/whisper-large-v3-turbo"
DEFAULT_LANGUAGE="hi"
OUTPUT_FORMAT="srt"
WATCH_DIR="$HOME/Movies"
OUTPUT_DIR="$HOME/Documents/Transcripts"
TRASH_SOURCE_AFTER=false   # move the recording to Trash once transcribed
```

### Model choices

| Model | Size | Notes |
|---|---|---|
| `mlx-community/whisper-tiny` | ~75 MB | Fast, low accuracy. Testing only. |
| `mlx-community/whisper-small` | ~500 MB | Fine for clear English. |
| `mlx-community/whisper-large-v3-turbo` | ~1.6 GB | **Default.** Best speed/accuracy balance. |
| `mlx-community/whisper-large-v3` | ~3 GB | Highest accuracy, slower, fewer hallucinations on poor audio. |

### Output formats

`srt` (default, timestamped), `txt` (plain text, no timestamps), `vtt`
(web captions), `tsv` (opens in Excel), `json` (full segment data), or `all`.

---

## Language notes

Whisper handles code-switched speech (Hinglish and similar) reasonably well,
but with caveats worth knowing:

- **Always pass a language explicitly.** Auto-detection samples only the first
  30 seconds and locks that choice in for the whole file. If a meeting opens
  with English small talk and continues in Hindi, the entire transcript
  degrades — often into a repeating `foreign` loop.
- **For Hinglish, prefer `hi` over `en`.** Hindi training data contains plenty
  of naturally code-switched speech. Output arrives in Devanagari, with English
  terms transliterated (`meeting` → `मीटिंग`).
- **Whisper cannot output Roman-script Hinglish.** You get Devanagari or
  English. Transliterate afterwards if you need Roman script.
- **`--condition-on-previous-text False` is set by default** in these scripts.
  Without it, one garbled segment poisons everything after it, producing minutes
  of a single repeated word. This is the single most useful flag for imperfect
  meeting audio.

---

## Generating minutes

[`prompts/minutes-of-meeting.md`](prompts/minutes-of-meeting.md) contains a
prompt template that turns a raw transcript into structured minutes — decisions,
action items with owners, figures discussed, open questions. It explicitly tells
the model to ignore hallucinated repetition, which raw Whisper output of noisy
audio tends to contain.

This is the one step that is not local: whichever assistant you paste into
receives the transcript. If a particular meeting is sensitive, either redact
first or run a local model (see [`docs/LOCAL_LLM.md`](docs/LOCAL_LLM.md)) to keep
the whole chain offline.

---

## Requirements

- Apple Silicon Mac (M1 or newer) — MLX does not support Intel Macs
- macOS 13.5+
- Python 3.9+
- Homebrew
- ~2 GB free disk for the default model

---

## Troubleshooting

Common failures — repeated `foreign` output, silent Shortcuts, empty
transcripts, PATH errors — are covered in
[`docs/TROUBLESHOOTING.md`](docs/TROUBLESHOOTING.md).

---

## Recording setup

OBS configuration tips for audio-focused recording (small files, low CPU during
calls) are in [`docs/OBS_SETUP.md`](docs/OBS_SETUP.md).

---

## Privacy

Transcription runs locally on your hardware. The only network access is the
one-time model download from Hugging Face on first use; the model is then cached
in `~/.cache/huggingface` and reused offline. Your audio is never uploaded.

Recording a meeting may require consent from participants depending on your
jurisdiction and institution's policy. That is your responsibility, not this
tool's.

---

## License

MIT — see [LICENSE](LICENSE).
