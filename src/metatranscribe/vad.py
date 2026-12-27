"""Pre-Whisper silence trimming (VAD) using ffmpeg silencedetect intervals and wave compaction."""

from __future__ import annotations

import wave
from dataclasses import dataclass
from pathlib import Path

from metatranscribe.models import Segment


@dataclass(frozen=True)
class TimelineSegment:
    """Maps a contiguous range in the trimmed WAV back to original recording time."""

    trimmed_start_s: float
    trimmed_end_s: float
    orig_start_s: float
    orig_end_s: float


def filter_silences_min_duration(
    silences: list[tuple[float, float]],
    min_duration_s: float,
) -> list[tuple[float, float]]:
    """Keep only silence intervals at least min_duration_s long."""
    return [(s, e) for s, e in silences if (e - s) >= min_duration_s]


def invert_silences_to_speech(
    total_duration_s: float,
    silences: list[tuple[float, float]],
    *,
    pad_s: float = 0.25,
    min_speech_s: float = 0.2,
) -> list[tuple[float, float]]:
    """Convert silence intervals into padded, merged speech spans inside [0, total_duration_s]."""
    if total_duration_s <= 0:
        return []
    if not silences:
        return [(0.0, total_duration_s)]

    ordered = sorted(
        (max(0.0, s), min(total_duration_s, e))
        for s, e in silences
        if e > s and s < total_duration_s and e > 0.0
    )
    # Merge overlapping silences first.
    merged_silence: list[tuple[float, float]] = []
    for s, e in ordered:
        if merged_silence and s <= merged_silence[-1][1]:
            merged_silence[-1] = (merged_silence[-1][0], max(merged_silence[-1][1], e))
        else:
            merged_silence.append((s, e))

    # Complement gives raw speech intervals.
    raw_speech: list[tuple[float, float]] = []
    cursor = 0.0
    for s, e in merged_silence:
        if s > cursor:
            raw_speech.append((cursor, s))
        cursor = max(cursor, e)
    if cursor < total_duration_s:
        raw_speech.append((cursor, total_duration_s))

    # Apply padding and merge spans that now overlap/touch.
    padded: list[tuple[float, float]] = []
    for s, e in raw_speech:
        ps = max(0.0, s - pad_s)
        pe = min(total_duration_s, e + pad_s)
        if padded and ps <= padded[-1][1]:
            padded[-1] = (padded[-1][0], max(padded[-1][1], pe))
        else:
            padded.append((ps, pe))

    return [(s, e) for s, e in padded if (e - s) >= min_speech_s]


def build_timeline_map(speech_spans: list[tuple[float, float]]) -> list[TimelineSegment]:
    """Build mapping from compacted trimmed timeline back to original recording timestamps."""
    timeline: list[TimelineSegment] = []
    cursor = 0.0
    for orig_start, orig_end in speech_spans:
        duration = max(0.0, orig_end - orig_start)
        if duration <= 0:
            continue
        timeline.append(
            TimelineSegment(
                trimmed_start_s=cursor,
                trimmed_end_s=cursor + duration,
                orig_start_s=orig_start,
                orig_end_s=orig_end,
            )
        )
        cursor += duration
    return timeline


def remap_timestamp(trimmed_t: float, timeline: list[TimelineSegment]) -> float:
    """Map a trimmed-audio timestamp back to original recording time."""
    if not timeline:
        return max(0.0, trimmed_t)
    t = max(0.0, trimmed_t)
    for seg in timeline:
        if t <= seg.trimmed_end_s:
            offset = max(0.0, t - seg.trimmed_start_s)
            return min(seg.orig_end_s, seg.orig_start_s + offset)
    return timeline[-1].orig_end_s


def remap_segments(segments: list[Segment], timeline: list[TimelineSegment]) -> list[Segment]:
    """Remap all segment start/end times from trimmed audio back to original timestamps."""
    if not timeline:
        return segments
    remapped: list[Segment] = []
    for seg in segments:
        start = remap_timestamp(seg.start, timeline)
        end = remap_timestamp(seg.end, timeline)
        if end < start:
            end = start
        remapped.append(
            Segment(
                start=start,
                end=end,
                text=seg.text,
                no_speech_prob=seg.no_speech_prob,
                avg_logprob=seg.avg_logprob,
                compression_ratio=seg.compression_ratio,
                chunk_index=seg.chunk_index,
            )
        )
    return remapped


def compact_wav_to_speech(
    wav_path: Path,
    speech_spans: list[tuple[float, float]],
    dest_wav: Path,
) -> list[TimelineSegment]:
    """Write only speech frame ranges from wav_path into dest_wav and return exact frame-aligned map."""
    dest_wav.parent.mkdir(parents=True, exist_ok=True)
    timeline: list[TimelineSegment] = []
    cursor_frames = 0

    with wave.open(str(wav_path), "rb") as src:
        params = src.getparams()
        rate = src.getframerate()
        total_frames = src.getnframes()

        with wave.open(str(dest_wav), "wb") as dst:
            dst.setparams(params)
            for orig_start_s, orig_end_s in speech_spans:
                start_frame = max(0, min(total_frames, int(round(orig_start_s * rate))))
                end_frame = max(start_frame, min(total_frames, int(round(orig_end_s * rate))))
                n_frames = end_frame - start_frame
                if n_frames <= 0:
                    continue
                src.setpos(start_frame)
                dst.writeframes(src.readframes(n_frames))
                timeline.append(
                    TimelineSegment(
                        trimmed_start_s=cursor_frames / rate,
                        trimmed_end_s=(cursor_frames + n_frames) / rate,
                        orig_start_s=start_frame / rate,
                        orig_end_s=end_frame / rate,
                    )
                )
                cursor_frames += n_frames

    return timeline
