# Troubleshooting

## The transcript is the word `foreign` repeated hundreds of times

Whisper has failed to identify the language and is emitting a placeholder. Two
causes, usually together:

1. **No language was specified.** Auto-detection samples only the first 30
   seconds. If the recording opens with music, silence, or small talk in a
   different language from the body of the meeting, the wrong language is locked
   in for the whole file.
2. **The failure compounds.** Each segment is conditioned on the previous one,
   so one bad segment drags the rest down with it.

Fix — pass a language explicitly and disable conditioning (both are defaults in
`transcribe.sh`, so this mainly applies if you are calling `mlx_whisper`
directly):

```bash
mlx_whisper recording.mkv \
  --model mlx-community/whisper-large-v3-turbo \
  --language hi \
  --condition-on-previous-text False \
  --output-format srt
```

## Long stretches of one word repeating mid-transcript

Same mechanism, partial. `--condition-on-previous-text False` limits the damage
but cannot recover audio that was genuinely inaudible. If it happens often:

- Try `mlx-community/whisper-large-v3` instead of the turbo model — the
  distilled turbo model hallucinates more readily on poor input.
- Fix the audio at the source (see [OBS_SETUP.md](OBS_SETUP.md)). Crosstalk,
  distance from the microphone, and heavy compression are the usual culprits.

## `unrecognized arguments` error

A stray backslash. `\` continues a command onto the next line; if you paste a
multi-line example onto a single line, the backslash becomes a bogus argument:

```bash
# broken — backslash mid-line
mlx_whisper file.mp3 --model X \ --output-format srt

# fine
mlx_whisper file.mp3 --model X --output-format srt
```

## `command not found: ffmpeg` when run from Shortcuts or launchd

Neither Shortcuts nor launchd reads your shell profile, so Homebrew's `bin`
directory is missing from `PATH`. The scripts here already export it; if you are
writing your own, add:

```bash
export PATH="/opt/homebrew/bin:$PATH"
```

## The Shortcut does nothing at all

In order of likelihood:

1. **Scripts are disabled.** Shortcuts → Settings (⌘,) → Advanced → enable
   **Allow Running Scripts**.
2. **A leftover input block is stopping it.** If the top of the shortcut reads
   *"Receive … from Nowhere — If there's no input: Stop and Respond"*, change
   **Stop and Respond** to **Continue**. Run manually, there is no input, so the
   shortcut halts before reaching the first action.
3. **The shell script's input is wired to the wrong thing.** The Run Shell
   Script action's **Input** must be the *Files* variable from the Select File
   action, not *Shortcut Input*. If it is *Shortcut Input*, `$1` is empty.
4. **Pass Input** must be **as arguments**, not *to stdin*.

## The Shortcut runs but no window appears

Expected — Run Shell Script executes invisibly. There is no window and no
progress indicator; a long recording can take several minutes with nothing on
screen. Add a notification line so you know when it finishes:

```bash
osascript -e 'display notification "Transcript ready" with title "Whisper"'
```

To watch progress live instead, see the iTerm2 variant in
[../shortcuts/SHORTCUT_SETUP.md](../shortcuts/SHORTCUT_SETUP.md).

## Transcript file is nowhere to be found

Without `--output-dir`, output lands in the *current working directory*, not
beside the source file. From Shortcuts or launchd that directory is
unpredictable. Always pass `--output-dir`.

## No timestamps in the output

`txt` is plain text by design. Use `srt`, `vtt`, or `tsv` for timestamps, or
`all` to get every format at once. The timestamps you see scrolling in the
terminal are verbose console output, not the file contents.

## First run is slow or appears stuck

It is downloading the model (~1.6 GB for turbo) from Hugging Face. Subsequent
runs use the cache at `~/.cache/huggingface` and need no network at all.

## `mlx_whisper: command not found`

The virtual environment is not active:

```bash
source ~/.whisper-pipeline/venv/bin/activate
```

The scripts in this repo do that themselves; this applies when you invoke
`mlx_whisper` directly in a fresh shell.

## Intel Mac

MLX requires Apple Silicon. Use
[whisper.cpp](https://github.com/ggerganov/whisper.cpp) instead — same models,
CPU/Metal backend, comparable CLI.
