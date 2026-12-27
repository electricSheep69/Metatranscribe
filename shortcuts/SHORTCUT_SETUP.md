# macOS Shortcut: pick a file, choose a language, transcribe in iTerm

A point-and-click workflow that opens a Finder file picker, asks for the
language, launches **iTerm** so you can watch progress and the quality report
live, saves the `.srt` transcript directly in `~/Documents`, reveals it in
Finder, and sends a desktop notification when done.

## Prerequisite

1. Enable script execution in Shortcuts:
   **Shortcuts → Settings (⌘,) → Advanced → Allow Running Scripts.**
2. Install the CLI globally so the Shortcut can find it at
   `~/.local/bin/metatranscribe`:

```bash
uv tool install .
command -v metatranscribe
```

*(If `command -v metatranscribe` prints a different path, replace
`$HOME/.local/bin/metatranscribe` in the snippets below with that path.)*

## Build the Shortcut

1. **New shortcut** (⌘N), name it **Transcribe Audio**.
   Do **not** enable *Use as Quick Action* or any Finder receive option — a
   leftover receive block set to *Stop and Respond* will halt the shortcut before
   the file picker opens.

2. Add **Select File** (leave *Select Multiple* off).

3. Add **Choose from Menu**:
   - Prompt: `Language?`
   - Items: `Hindi / Hinglish` and `English`

4. Drag a **Run Shell Script** action into the **Hindi / Hinglish** branch and
   paste:

```zsh
osascript \
  -e 'on run argv' \
  -e 'set filePath to item 1 of argv' \
  -e 'set cmd to "$HOME/.local/bin/metatranscribe transcribe " & quoted form of filePath & " --language hi --preset hinglish --format srt --output-dir \"$HOME/Documents\" --offline --verbose --report --reveal --notify"' \
  -e 'tell application "iTerm"' \
  -e 'activate' \
  -e 'create window with default profile' \
  -e 'tell current session of current window to write text cmd' \
  -e 'end tell' \
  -e 'end run' \
  -- "$1"
```

   Set the options below the script box:
   - **Shell:** `zsh`
   - **Input:** click and select the **Files** variable from step 2 *(not "Shortcut Input", which is empty here)*
   - **Pass Input:** `as arguments`

5. Add a second **Run Shell Script** action into the **English** branch with the
   same settings, using `--language en --preset en`:

```zsh
osascript \
  -e 'on run argv' \
  -e 'set filePath to item 1 of argv' \
  -e 'set cmd to "$HOME/.local/bin/metatranscribe transcribe " & quoted form of filePath & " --language en --preset en --format srt --output-dir \"$HOME/Documents\" --offline --verbose --report --reveal --notify"' \
  -e 'tell application "iTerm"' \
  -e 'activate' \
  -e 'create window with default profile' \
  -e 'tell current session of current window to write text cmd' \
  -e 'end tell' \
  -e 'end run' \
  -- "$1"
```

6. Verify the structure top to bottom:

```text
Select File
Choose from Menu — Language?
  Hindi / Hinglish → Run Shell Script (Input: Files, Pass Input: as arguments)
  English          → Run Shell Script (Input: Files, Pass Input: as arguments)
End Menu
```

7. In the Shortcut sidebar (ⓘ), enable **Pin in Menu Bar** (and optionally add
   a keyboard shortcut).

## What each flag does

- `--offline` — uses the cached Hugging Face snapshot directly with `HF_HUB_OFFLINE=1` (zero network checks).
- `--verbose` — prints decoded lines live in iTerm as Whisper runs.
- `--report` — prints kept/dropped/trimmed counts and gap timestamp ranges.
- `--reveal` — highlights the finished `.srt` in Finder (`open -R`).
- `--notify` — shows a macOS notification when complete.
- `--format srt` — change to `--format srt,txt` if you also want a Quick Look–friendly `.txt` copy.

## Why `osascript -e ... -- "$1"` + `quoted form of`?

- No heredoc (`<<'EOF'`), so accidental leading spaces when copying from
  Markdown can never cause AppleScript error `-2752`.
- `quoted form of filePath` safely handles filenames with spaces, apostrophes
  (`'`), parentheses, `$`, and Unicode/Devanagari characters.

## First-run macOS permissions

- **Automation:** macOS will ask permission for Shortcuts to control `iTerm`.
  If denied by accident, re-enable it in **System Settings → Privacy & Security
  → Automation**.
- **Files & Folders / Full Disk Access:** If saving to `~/Documents` is
  blocked, allow access for iTerm / `metatranscribe`.

## Variants

### Use stock Terminal.app instead of iTerm

```zsh
osascript \
  -e 'on run argv' \
  -e 'set filePath to item 1 of argv' \
  -e 'set cmd to "$HOME/.local/bin/metatranscribe transcribe " & quoted form of filePath & " --language hi --preset hinglish --format srt --output-dir \"$HOME/Documents\" --offline --verbose --report --reveal --notify"' \
  -e 'tell application "Terminal"' \
  -e 'activate' \
  -e 'do script cmd' \
  -e 'end tell' \
  -e 'end run' \
  -- "$1"
```

### Run silently in the background (no terminal window)

```zsh
"$HOME/.local/bin/metatranscribe" transcribe "$1" \
  --language hi \
  --preset hinglish \
  --format srt \
  --output-dir "$HOME/Documents" \
  --offline \
  --reveal \
  --notify
```
