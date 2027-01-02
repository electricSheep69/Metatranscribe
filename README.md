# Metatranscribe

A hardened, fully offline meeting-transcription CLI for Apple Silicon Macs. Record a
call, normalize and chunk the audio locally, transcribe with
[`mlx-whisper`](https://github.com/ml-explore/mlx-examples), filter Whisper
hallucinations and repetition loops, and export clean timestamped transcripts
with a quality/gap report.

No cloud transcription APIs, no per-minute fees — audio never leaves your Mac.

---

## Pipeline

```text
Recording ──▶ ffmpeg normalize ──▶ pause-aware chunking ──▶ mlx-whisper ──▶ hallucination filter ──▶ .srt / .vtt / .txt / .tsv / .json
              (16 kHz mono WAV)    (silencedetect)         (local GPU)     (repeat/gap report)
```

---

## Screenshots

1. **Pick a recording** (via Apple Shortcut Finder dialog)

   ![Pick a recording in Finder](docs/assets/01-pick-recording.jpg)

2. **Choose language** (`Hindi/English` or `English`)

   ![Choose language menu](docs/assets/02-choose-language.jpg)

3. **Run locally in iTerm** (16 kHz WAV normalization, pause detection, chunking)

   ![Running Metatranscribe in iTerm](docs/assets/03-transcribing.jpg)

4. **Output & quality report** (hallucination/repeat filtering and gap timestamps)

   ![Output path and quality report in iTerm](docs/assets/04-report.jpg)

---

## Requirements

- Apple Silicon Mac (`arm64`, M1 or newer)
- macOS 13.5+
- Python 3.11+
- [`uv`](https://docs.astral.sh/uv/) (recommended) or `pip`
- `ffmpeg` (`brew install ffmpeg`) — `fswatch` is no longer required

---

## Quick start

```bash
git clone https://github.com/<you>/Metatranscribe.git
cd Metatranscribe
brew install ffmpeg

# Install dependencies and expose the CLI in the local venv
uv sync

# Or install globally as a CLI tool
uv tool install .

# Create default config at ~/.config/metatranscribe/config.toml
metatranscribe config init

# Verify environment
metatranscribe doctor
```

Transcribe a recording:

```bash
metatranscribe transcribe ~/Movies/meeting.mkv --report
```

The first run downloads the selected Whisper model (~1.6 GB for `large-v3-turbo`)
into `~/.cache/huggingface`. Every run after that works offline.

---

## Usage

### Transcribe one file

```bash
# Default config (Hindi / Hinglish preset)
metatranscribe transcribe recording.mkv

# English with quality report and multiple outputs
metatranscribe transcribe recording.mkv --language en --preset en --format srt,json --report

# Translate any language to English
metatranscribe transcribe recording.mkv --language hi --task translate

# Pass domain vocabulary / names
metatranscribe transcribe recording.mkv --initial-prompt "Q4 review, OKR, Kubernetes, Bengaluru"

# Preview duration, chunks, and effective settings without running Whisper
metatranscribe transcribe recording.mkv --dry-run

# All formats + offline + live output + reveal in Finder + notification + safe Trash
metatranscribe transcribe recording.mkv --format all --offline --verbose --reveal --notify --trash-source
```

Supported input formats: `.mkv`, `.mp4`, `.mov`, `.m4a`, `.mp3`, `.wav`, `.flac`,
`.aac`, `.ogg`, `.webm`.

### Watch a folder

```bash
metatranscribe watch
metatranscribe watch ~/Movies --scan-existing
```

Uses `watchdog` to monitor `Created` and `Moved` events, waits for file size and
mtime to settle, serializes runs with an advisory `flock` lock, and tracks
processed files in SQLite (`~/.local/state/metatranscribe/state.db`) so restarts
never re-transcribe completed recordings.

To run permanently in the background, see [`docs/AUTOSTART.md`](docs/AUTOSTART.md).

### Convert an existing transcript

Replaces the old `srt-to-text.sh` script:

```bash
metatranscribe convert meeting.srt --to txt
metatranscribe convert meeting.srt --to json -o meeting.json
metatranscribe convert meeting.json --to vtt -o meeting.vtt
```

### Configuration & diagnostics

```bash
metatranscribe config path
metatranscribe config init [--force]
metatranscribe config show
metatranscribe doctor
```

---

## Configuration

Metatranscribe follows XDG directories:

- Config: `~/.config/metatranscribe/config.toml` (`$XDG_CONFIG_HOME`)
- State: `~/.local/state/metatranscribe/state.db` (`$XDG_STATE_HOME`)
- Lock: `~/.local/state/metatranscribe/transcribe.lock`
- Logs (launchd): `~/Library/Logs/metatranscribe/`

Key settings in `config.toml`:

```toml
model = "mlx-community/whisper-large-v3-turbo"
language = "hi"
preset = "hinglish"   # "hinglish" | "hi" | "en" | "none"
task = "transcribe"
formats = ["srt"]     # any of: srt, vtt, txt, tsv, json, all
watch_dir = "~/Movies"
output_dir = "~/Documents"
trash_source = false
overwrite = false
notify = false
reveal = false
verbose = false
offline = false
condition_on_previous_text = false

[audio]
preprocess = true     # 16 kHz mono WAV via ffmpeg
sample_rate = 16000
highpass_hz = 80
loudnorm = true

[chunking]
enabled = true
max_duration_s = 600.0
search_window_s = 60.0
silence_noise_db = -35.0
silence_min_duration_s = 0.6

[filtering]
enabled = true
no_speech_prob_threshold = 0.85
avg_logprob_threshold = -1.2
compression_ratio_threshold = 2.4
max_consecutive_repeats = 2
max_ngram_repeats = 3
drop_known_phantoms = true
gap_merge_distance_s = 3.0
```

### Model choices

| Model | Size | Notes |
|---|---|---|
| `mlx-community/whisper-tiny` | ~75 MB | Fast, low accuracy. Testing only. |
| `mlx-community/whisper-small` | ~500 MB | Fine for clear English. |
| `mlx-community/whisper-large-v3-turbo` | ~1.6 GB | **Default.** Best speed/accuracy balance. |
| `mlx-community/whisper-large-v3` | ~3 GB | Highest accuracy, fewer hallucinations on noisy audio. |

---

## Hindi / Hinglish & hallucination protection

- **Explicit language by default.** Auto-detection samples only the first 30
  seconds and locks it for the whole file; passing `--language auto` prints a
  warning.
- **`hinglish` preset** maps to Whisper `hi`, keeps
  `condition_on_previous_text=False`, and tightens hallucination thresholds.
  Output arrives in Devanagari with English terms transliterated.
- **Post-processing & gap reports** remove `foreign`/silence placeholders,
  confidence anomalies, consecutive duplicate segments, and runaway word/phrase
  n-gram loops (Latin and Devanagari). Use `--report` (or inspect `quality_report`
  in `.json` output) to see merged gap timestamp ranges.

---

## Generating minutes

[`prompts/minutes-of-meeting.md`](prompts/minutes-of-meeting.md) provides prompt
templates for converting transcripts into structured Minutes of Meeting. To keep
summarization offline as well, see [`docs/LOCAL_LLM.md`](docs/LOCAL_LLM.md).

---

## Development

```bash
uv sync --dev
uv run pytest
uv run ruff check src tests
```

---

## Additional docs

- [`docs/OBS_SETUP.md`](docs/OBS_SETUP.md) — local audio capture settings
- [`docs/AUTOSTART.md`](docs/AUTOSTART.md) — launchd background watcher
- [`docs/LOCAL_LLM.md`](docs/LOCAL_LLM.md) — offline summarization options
- [`docs/TROUBLESHOOTING.md`](docs/TROUBLESHOOTING.md) — common fixes
- [`shortcuts/SHORTCUT_SETUP.md`](shortcuts/SHORTCUT_SETUP.md) — macOS Shortcut GUI wrapper

---

## License

MIT — see [LICENSE](LICENSE).
