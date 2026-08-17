# macOS Shortcut: transcribe with a file picker

A point-and-click front end — pick a file in Finder, choose a language, get a
transcript. No terminal.

Shortcuts files (`.shortcut`) are signed per-user and cannot be shared usefully
through a git repo, so this is a build guide rather than a downloadable file.
It takes about three minutes.

## Prerequisite

**Shortcuts → Settings (⌘,) → Advanced → Allow Running Scripts.** The action is
disabled by default and a shortcut containing it will silently do nothing.

## Build

1. **New shortcut** (⌘N), name it *Transcribe Audio*.

   Do **not** enable "Use as Quick Action" or any Finder receiving option. This
   shortcut takes no input — it asks for the file itself. A leftover receive
   block set to *Stop and Respond* is the most common reason a shortcut appears
   to do nothing.

2. Add **Select File**. Leave *Select Multiple* off. This must be the first
   action.

3. Add **Choose from Menu**, prompt `Language?`, with two items: `Hindi` and
   `English`.

4. Drag a **Run Shell Script** action into the *Hindi* branch and paste:

   ```bash
   "$HOME/path/to/meet-mom-pipeline/scripts/transcribe.sh" "$1" hi
   ```

   Then set, below the script box:

   - **Shell:** `zsh`
   - **Input:** click it and choose the **Files** variable from step 2 — *not*
     "Shortcut Input", which is empty here and leaves `$1` blank
   - **Pass Input:** `as arguments`

5. Add a second **Run Shell Script** into the *English* branch, identical but
   ending `en` instead of `hi`.

6. Verify the structure top to bottom:

   ```
   Select Files
   Choose from Menu — Language?
     Hindi   → Run Shell Script (Input: Files)
     English → Run Shell Script (Input: Files)
   End Menu
   ```

7. In the sidebar (ⓘ), enable **Pin in Menu Bar** for one-click access, and
   optionally assign a keyboard shortcut.

## Expected behaviour

Run Shell Script executes **invisibly**. Picker appears, menu appears, then
nothing visible for several minutes while transcription runs. The notification
from `transcribe.sh` is your completion signal. This is normal, not a hang.

## Variant: watch progress in iTerm2

To see the transcription scroll live instead, replace the shell script body
with:

```bash
osascript <<EOF
tell application "iTerm"
    activate
    create window with default profile
    tell current session of current window
        write text "\$HOME/path/to/meet-mom-pipeline/scripts/transcribe.sh '$1' hi"
    end tell
end tell
EOF
```

Notes:

- The AppleScript application name is `iTerm`, not `iTerm2`.
- Use *create window* rather than *create tab*; the tab form fails when iTerm2
  has no window open.
- macOS will ask for Automation permission the first time. If denied by
  accident, re-enable under **System Settings → Privacy & Security →
  Automation**.
- For the stock Terminal app, swap `iTerm` for `Terminal` and replace the inner
  block with `do script "..."`.
