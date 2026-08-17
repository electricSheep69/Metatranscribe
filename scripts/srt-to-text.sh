#!/bin/zsh
# ---------------------------------------------------------------------------
# srt-to-text.sh — strip sequence numbers and timestamps from an SRT file
#
# Usage:
#   ./srt-to-text.sh transcript.srt              # print to stdout
#   ./srt-to-text.sh transcript.srt > clean.txt  # save
#
# Keeping timestamps is usually better when feeding a transcript to an LLM —
# they let the model attribute decisions to points in the meeting, and let you
# scrub back to the moment in the recording. Use this when you want prose only.
# ---------------------------------------------------------------------------
set -e

SRT="$1"

if [[ -z "$SRT" ]]; then
  echo "Usage: $0 <file.srt>" >&2
  exit 1
fi
if [[ ! -f "$SRT" ]]; then
  echo "File not found: $SRT" >&2
  exit 1
fi

# Drop: standalone sequence numbers, timestamp lines, blank lines, WEBVTT header.
grep -v -E '^[0-9]+$' "$SRT" \
  | grep -v -- '-->' \
  | grep -v -E '^WEBVTT' \
  | grep -v -E '^[[:space:]]*$'
