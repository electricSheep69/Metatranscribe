#!/bin/zsh
# ---------------------------------------------------------------------------
# transcribe.sh — transcribe one media file with mlx-whisper
#
# Usage:
#   ./transcribe.sh <file> [language] [task]
#
#   file      any format ffmpeg can read (.mkv .mp4 .mov .mp3 .m4a .wav ...)
#   language  ISO code, e.g. hi | en | es    (default: DEFAULT_LANGUAGE)
#   task      transcribe | translate         (default: transcribe)
#
# Examples:
#   ./transcribe.sh ~/Movies/meeting.mkv
#   ./transcribe.sh ~/Movies/meeting.mkv en
#   ./transcribe.sh ~/Movies/meeting.mkv hi translate
# ---------------------------------------------------------------------------
set -e

CONFIG_FILE="$HOME/.config/meet-mom/config.sh"
VENV_DIR="$HOME/.whisper-pipeline/venv"

if [[ ! -f "$CONFIG_FILE" ]]; then
  echo "No config found at $CONFIG_FILE — run ./install.sh first." >&2
  exit 1
fi
# shellcheck disable=SC1090
source "$CONFIG_FILE"

AUDIO="$1"
LANGUAGE="${2:-$DEFAULT_LANGUAGE}"
TASK="${3:-transcribe}"

if [[ -z "$AUDIO" ]]; then
  echo "Usage: $0 <file> [language] [task]" >&2
  exit 1
fi
if [[ ! -f "$AUDIO" ]]; then
  echo "File not found: $AUDIO" >&2
  exit 1
fi

# Homebrew binaries (ffmpeg) — needed when invoked from Shortcuts or launchd,
# which do not read your shell profile.
export PATH="/opt/homebrew/bin:$PATH"

# shellcheck disable=SC1091
source "$VENV_DIR/bin/activate"

mkdir -p "$OUTPUT_DIR"

echo "==> Transcribing: $(basename "$AUDIO")"
echo "    model:    $WHISPER_MODEL"
echo "    language: $LANGUAGE"
echo "    task:     $TASK"
echo "    output:   $OUTPUT_DIR"
echo ""

# --condition-on-previous-text False is deliberate: it stops a single garbled
# segment from poisoning every segment after it, which otherwise produces long
# stretches of one repeated word on imperfect meeting audio.
mlx_whisper "$AUDIO" \
  --model "$WHISPER_MODEL" \
  --language "$LANGUAGE" \
  --task "$TASK" \
  --condition-on-previous-text False \
  --output-format "$OUTPUT_FORMAT" \
  --output-dir "$OUTPUT_DIR"

echo ""
echo "==> Done: $OUTPUT_DIR/$(basename "${AUDIO%.*}").$OUTPUT_FORMAT"

if [[ "$TRASH_SOURCE_AFTER" == "true" ]]; then
  mv "$AUDIO" "$HOME/.Trash/"
  echo "==> Source recording moved to Trash"
fi
