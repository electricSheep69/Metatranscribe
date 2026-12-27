"""Audio probing and ffmpeg normalization helpers."""

from __future__ import annotations

import json
import subprocess
from collections.abc import Callable
from pathlib import Path

from metatranscribe.config import AudioConfig
from metatranscribe.macos import find_binary
from metatranscribe.models import MediaInfo

Runner = Callable[..., subprocess.CompletedProcess[str]]


class AudioError(RuntimeError):
    """Raised when probing or converting audio with ffmpeg/ffprobe fails."""


def _require_binary(name: str) -> str:
    path = find_binary(name)
    if not path:
        raise AudioError(f"{name!r} not found. Install it with: brew install ffmpeg")
    return path


def parse_ffprobe_json(payload: str, source: Path) -> MediaInfo:
    """Parse JSON output produced by ffprobe into a MediaInfo record."""
    try:
        data = json.loads(payload)
    except json.JSONDecodeError as exc:
        raise AudioError(f"Could not parse ffprobe output for {source}: {exc}") from exc

    fmt = data.get("format") or {}
    streams = data.get("streams") or []
    audio_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if audio_stream is None:
        raise AudioError(f"No audio stream found in {source}")

    raw_duration = fmt.get("duration") or audio_stream.get("duration") or 0.0
    try:
        duration_s = float(raw_duration)
    except (TypeError, ValueError) as exc:
        raise AudioError(f"Invalid duration {raw_duration!r} in {source}") from exc

    sample_rate = audio_stream.get("sample_rate")
    channels = audio_stream.get("channels")
    size_bytes = fmt.get("size")
    return MediaInfo(
        path=source,
        duration_s=max(0.0, duration_s),
        sample_rate=int(sample_rate) if sample_rate is not None else None,
        channels=int(channels) if channels is not None else None,
        codec_name=audio_stream.get("codec_name"),
        size_bytes=int(size_bytes) if size_bytes is not None else 0,
    )


def probe_media(source: Path, *, runner: Runner = subprocess.run) -> MediaInfo:
    """Probe duration and audio stream metadata for a media file."""
    if not source.is_file():
        raise AudioError(f"Media file not found: {source}")
    ffprobe = _require_binary("ffprobe")
    cmd = [
        ffprobe,
        "-v",
        "error",
        "-show_format",
        "-show_streams",
        "-print_format",
        "json",
        str(source),
    ]
    proc = runner(cmd, check=False, capture_output=True, text=True)
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        raise AudioError(f"ffprobe failed for {source}: {detail}")
    return parse_ffprobe_json(proc.stdout, source)


def build_audio_filter(cfg: AudioConfig) -> str | None:
    """Build an ffmpeg audio filter chain tailored for meeting speech."""
    filters: list[str] = []
    if cfg.highpass_hz > 0:
        filters.append(f"highpass=f={cfg.highpass_hz}")
    if cfg.loudnorm:
        filters.append("loudnorm=I=-16:TP=-1.5:LRA=11")
    return ",".join(filters) if filters else None


def build_extract_command(
    source: Path,
    dest_wav: Path,
    cfg: AudioConfig,
    *,
    ffmpeg: str = "ffmpeg",
) -> list[str]:
    """Build the ffmpeg command to extract a normalized mono PCM WAV file."""
    cmd = [
        ffmpeg,
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-i",
        str(source),
        "-vn",
        "-ac",
        "1",
        "-ar",
        str(cfg.sample_rate),
        "-c:a",
        "pcm_s16le",
    ]
    af = build_audio_filter(cfg)
    if af:
        cmd.extend(["-af", af])
    cmd.append(str(dest_wav))
    return cmd


def extract_wav(
    source: Path,
    dest_wav: Path,
    cfg: AudioConfig,
    *,
    runner: Runner = subprocess.run,
) -> Path:
    """Extract and normalize audio from source into dest_wav."""
    ffmpeg = _require_binary("ffmpeg")
    dest_wav.parent.mkdir(parents=True, exist_ok=True)
    cmd = build_extract_command(source, dest_wav, cfg, ffmpeg=ffmpeg)
    proc = runner(cmd, check=False, capture_output=True, text=True)
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        raise AudioError(f"ffmpeg audio extraction failed for {source}: {detail}")
    return dest_wav
