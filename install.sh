#!/bin/zsh
# ---------------------------------------------------------------------------
# install.sh — one-time setup for the local meeting transcription pipeline
# ---------------------------------------------------------------------------
set -e

VENV_DIR="$HOME/.whisper-pipeline/venv"
CONFIG_DIR="$HOME/.config/meet-mom"
CONFIG_FILE="$CONFIG_DIR/config.sh"

echo "==> Checking platform"
if [[ "$(uname -s)" != "Darwin" ]]; then
  echo "    This pipeline is macOS only." >&2
  exit 1
fi
if [[ "$(uname -m)" != "arm64" ]]; then
  echo "    MLX requires Apple Silicon (M1 or newer). Intel Macs are not supported." >&2
  echo "    Consider whisper.cpp instead: https://github.com/ggerganov/whisper.cpp" >&2
  exit 1
fi

echo "==> Checking Homebrew"
if ! command -v brew >/dev/null 2>&1; then
  echo "    Homebrew not found. Install it from https://brew.sh then re-run." >&2
  exit 1
fi

echo "==> Installing ffmpeg and fswatch"
brew list ffmpeg  >/dev/null 2>&1 || brew install ffmpeg
brew list fswatch >/dev/null 2>&1 || brew install fswatch

echo "==> Creating virtual environment at $VENV_DIR"
mkdir -p "$(dirname "$VENV_DIR")"
if [[ ! -d "$VENV_DIR" ]]; then
  python3 -m venv "$VENV_DIR"
fi

echo "==> Installing mlx-whisper"
# shellcheck disable=SC1091
source "$VENV_DIR/bin/activate"
pip install --upgrade pip >/dev/null
pip install --upgrade mlx-whisper

echo "==> Writing config"
mkdir -p "$CONFIG_DIR"
if [[ -f "$CONFIG_FILE" ]]; then
  echo "    Config already exists at $CONFIG_FILE — leaving it alone."
else
  cat > "$CONFIG_FILE" <<'EOF'
# Configuration for the local meeting transcription pipeline.
# Edit freely; every script reads this file.

# Hugging Face repo of the MLX Whisper model to use.
#   whisper-tiny | whisper-small | whisper-large-v3-turbo | whisper-large-v3
WHISPER_MODEL="mlx-community/whisper-large-v3-turbo"

# Language code used when none is passed on the command line.
# Always set one explicitly — auto-detection is unreliable on mixed-language audio.
DEFAULT_LANGUAGE="hi"

# srt | txt | vtt | tsv | json | all
OUTPUT_FORMAT="srt"

# Folder that watch.sh monitors for new recordings (e.g. your OBS output folder).
WATCH_DIR="$HOME/Movies"

# Where transcripts are written.
OUTPUT_DIR="$HOME/Documents/Transcripts"

# Move the source recording to Trash after a successful transcription.
# Never uses rm — files go to Trash so a bad transcript is recoverable.
TRASH_SOURCE_AFTER=false
EOF
  echo "    Created $CONFIG_FILE"
fi

# shellcheck disable=SC1090
source "$CONFIG_FILE"
mkdir -p "$OUTPUT_DIR"

echo ""
echo "Done."
echo ""
echo "  Config:      $CONFIG_FILE"
echo "  Transcripts: $OUTPUT_DIR"
echo ""
echo "Try it:"
echo "  ./scripts/transcribe.sh /path/to/recording.mkv"
echo ""
echo "The first run downloads the model (~1.6 GB). After that it works offline."
