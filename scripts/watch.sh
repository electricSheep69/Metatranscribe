#!/bin/zsh
# ---------------------------------------------------------------------------
# watch.sh — watch a folder and transcribe every new recording automatically
#
# Start it before a meeting (or run it permanently via launchd — see
# docs/AUTOSTART.md). Stop your OBS recording and the transcript appears a few
# minutes later with a desktop notification.
#
# Usage:
#   ./watch.sh              # watch WATCH_DIR from config
#   ./watch.sh /some/folder # watch a specific folder
# ---------------------------------------------------------------------------
set -e

CONFIG_FILE="$HOME/.config/meet-mom/config.sh"
SCRIPT_DIR="${0:A:h}"

if [[ ! -f "$CONFIG_FILE" ]]; then
  echo "No config found at $CONFIG_FILE — run ./install.sh first." >&2
  exit 1
fi
# shellcheck disable=SC1090
source "$CONFIG_FILE"

export PATH="/opt/homebrew/bin:$PATH"

DIR="${1:-$WATCH_DIR}"

if ! command -v fswatch >/dev/null 2>&1; then
  echo "fswatch not installed. Run: brew install fswatch" >&2
  exit 1
fi
if [[ ! -d "$DIR" ]]; then
  echo "Watch folder does not exist: $DIR" >&2
  exit 1
fi

echo "==> Watching $DIR for new recordings"
echo "    Transcripts will be written to $OUTPUT_DIR"
echo "    Press Ctrl-C to stop."
echo ""

fswatch -0 --event Created "$DIR" | while read -r -d "" FILE; do
  case "${FILE:l}" in
    *.mkv|*.mp4|*.mov|*.m4a|*.mp3|*.wav|*.flac)
      echo "==> New recording detected: $(basename "$FILE")"

      # Wait for the file to stop growing — OBS is still writing when the
      # Created event fires, and transcribing a partial file gives a partial
      # transcript.
      LAST_SIZE=-1
      while true; do
        sleep 5
        SIZE=$(stat -f%z "$FILE" 2>/dev/null || echo 0)
        [[ "$SIZE" == "$LAST_SIZE" && "$SIZE" != "0" ]] && break
        LAST_SIZE="$SIZE"
      done

      if "$SCRIPT_DIR/transcribe.sh" "$FILE"; then
        osascript -e 'display notification "Transcript ready" with title "Meeting Transcription"' 2>/dev/null || true
      else
        osascript -e 'display notification "Transcription failed" with title "Meeting Transcription"' 2>/dev/null || true
        echo "!!! Transcription failed for $FILE" >&2
      fi
      ;;
  esac
done
