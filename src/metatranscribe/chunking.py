"""Pause-aware audio chunking built on ffmpeg silencedetect and wave slicing."""

from __future__ import annotations

import re
import subprocess
import wave
from collections.abc import Callable
from pathlib import Path

from metatranscribe.audio import AudioError
from metatranscribe.config import ChunkingConfig
from metatranscribe.macos import find_binary
from metatranscribe.models import AudioChunk

Runner = Callable[..., subprocess.CompletedProcess[str]]

_SILENCE_START_RE = re.compile(r"silence_start:\s*([0-9]+(?:\.[0-9]+)?)")
_SILENCE_END_RE = re.compile(r"silence_end:\s*([0-9]+(?:\.[0-9]+)?)")


def parse_silences(stderr_text: str, total_duration_s: float | None = None) -> list[tuple[float, float]]:
    """Parse ffmpeg silencedetect output into (start_s, end_s) tuples."""
    intervals: list[tuple[float, float]] = []
    open_start: float | None = None
    for line in stderr_text.splitlines():
        m_start = _SILENCE_START_RE.search(line)
        if m_start:
            open_start = float(m_start.group(1))
            continue
        m_end = _SILENCE_END_RE.search(line)
        if m_end and open_start is not None:
            end_s = float(m_end.group(1))
            if end_s >= open_start:
                intervals.append((open_start, end_s))
            open_start = None
    if open_start is not None and total_duration_s is not None and total_duration_s >= open_start:
        intervals.append((open_start, total_duration_s))
    return intervals


def detect_silences(
    wav_path: Path,
    cfg: ChunkingConfig,
    *,
    total_duration_s: float | None = None,
    runner: Runner = subprocess.run,
) -> list[tuple[float, float]]:
    """Run ffmpeg silencedetect on a WAV file and return silence intervals."""
    ffmpeg = find_binary("ffmpeg")
    if not ffmpeg:
        raise AudioError("'ffmpeg' not found. Install it with: brew install ffmpeg")
    cmd = [
        ffmpeg,
        "-hide_banner",
        "-nostats",
        "-i",
        str(wav_path),
        "-af",
        f"silencedetect=noise={cfg.silence_noise_db}dB:d={cfg.silence_min_duration_s}",
        "-f",
        "null",
        "-",
    ]
    proc = runner(cmd, check=False, capture_output=True, text=True)
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        raise AudioError(f"ffmpeg silencedetect failed for {wav_path}: {detail}")
    return parse_silences(proc.stderr or "", total_duration_s=total_duration_s)


def plan_chunks(
    duration_s: float,
    cfg: ChunkingConfig,
    silences: list[tuple[float, float]] | None = None,
) -> list[tuple[float, float]]:
    """Plan (start_s, end_s) boundaries, preferring silence midpoints near cutoffs."""
    if duration_s <= 0:
        return [(0.0, 0.0)]
    if not cfg.enabled or duration_s <= cfg.max_duration_s:
        return [(0.0, duration_s)]

    intervals = silences or []
    boundaries: list[tuple[float, float]] = []
    cursor = 0.0

    # Avoid emitting tiny trailing shards; fold them into the previous chunk if close.
    min_tail_s = min(30.0, cfg.max_duration_s * 0.1)

    while cursor < duration_s:
        remaining = duration_s - cursor
        if remaining <= cfg.max_duration_s + min_tail_s:
            boundaries.append((cursor, duration_s))
            break

        target = cursor + cfg.max_duration_s
        window_start = max(cursor + cfg.max_duration_s - cfg.search_window_s, cursor + 1.0)
        window_end = target

        best_cut: float | None = None
        best_duration = -1.0
        for s_start, s_end in intervals:
            if s_end < window_start or s_start > window_end:
                continue
            clipped_start = max(s_start, window_start)
            clipped_end = min(s_end, window_end)
            if clipped_end < clipped_start:
                continue
            midpoint = (clipped_start + clipped_end) / 2.0
            span = s_end - s_start
            if span > best_duration or (span == best_duration and (best_cut is None or midpoint > best_cut)):
                best_duration = span
                best_cut = midpoint

        cut = best_cut if best_cut is not None else target
        if cut <= cursor:
            cut = target
        boundaries.append((cursor, cut))
        cursor = cut

    return boundaries


def slice_wav_chunks(
    wav_path: Path,
    boundaries: list[tuple[float, float]],
    out_dir: Path,
) -> list[AudioChunk]:
    """Slice a PCM WAV file cleanly without invoking ffmpeg per chunk."""
    if len(boundaries) == 1 and boundaries[0][0] == 0.0:
        return [AudioChunk(index=0, start_s=0.0, end_s=boundaries[0][1], path=wav_path)]

    out_dir.mkdir(parents=True, exist_ok=True)
    chunks: list[AudioChunk] = []
    with wave.open(str(wav_path), "rb") as src:
        params = src.getparams()
        rate = src.getframerate()
        total_frames = src.getnframes()

        for idx, (start_s, end_s) in enumerate(boundaries):
            start_frame = max(0, min(total_frames, int(round(start_s * rate))))
            end_frame = max(start_frame, min(total_frames, int(round(end_s * rate))))
            src.setpos(start_frame)
            frames = src.readframes(end_frame - start_frame)
            chunk_path = out_dir / f"chunk-{idx:04d}.wav"
            with wave.open(str(chunk_path), "wb") as dst:
                dst.setparams(params)
                dst.writeframes(frames)
            chunks.append(
                AudioChunk(
                    index=idx,
                    start_s=start_frame / rate,
                    end_s=end_frame / rate,
                    path=chunk_path,
                )
            )
    return chunks
