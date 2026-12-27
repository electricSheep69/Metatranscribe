# Troubleshooting

Run `metatranscribe doctor` first — it checks platform, Python version,
`ffmpeg`/`ffprobe`, `mlx_whisper`, `watchdog`, config, and directories.

## Repeated `foreign` or looping words

Metatranscribe mitigates this automatically by:

1. Enforcing an explicit language (warning on `--language auto`).
2. Disabling `condition_on_previous_text` by default.
3. Splitting long recordings near pauses (`chunking.enabled = true`).
4. Dropping placeholder/phantom loops and collapsing repeated n-grams in
   post-processing (visible with `--report` and in `.json` output).

If loops still affect large stretches of a file:

- Switch to `mlx-community/whisper-large-v3` (slower, fewer hallucinations on
  noisy audio).
- Check source microphone levels (see [`OBS_SETUP.md`](OBS_SETUP.md)).

## `ffmpeg` or `ffprobe` not found

```bash
brew install ffmpeg
```

Metatranscribe automatically prepends `/opt/homebrew/bin` and `/usr/local/bin`
to `PATH`, so `launchd` and Shortcuts work without manual `PATH` exports.

## `Another transcription is already running`

Metatranscribe holds an advisory lock at
`~/.local/state/metatranscribe/transcribe.lock` to prevent concurrent MLX GPU
runs from exhausting unified memory. Wait for the active job (or watcher run)
to finish.

## Watcher skipped a file

`metatranscribe watch` records processed files (path, size, mtime) in
`~/.local/state/metatranscribe/state.db`.

- To retry a previously failed recording: `metatranscribe watch --retry-failed`
- To also enqueue files already in the folder at startup:
  `metatranscribe watch --scan-existing`

## First run appears stuck

The first run downloads the selected model (~1.6 GB for `whisper-large-v3-turbo`)
from Hugging Face into `~/.cache/huggingface`. Subsequent runs are offline.

## `mlx-whisper` missing

Install dependencies with `uv sync` (or `uv tool install .`). MLX requires an
Apple Silicon Mac (`arm64`); on Intel Macs consider `whisper.cpp`.
