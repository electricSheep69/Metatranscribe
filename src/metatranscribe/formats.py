"""Atomic multi-format transcript writers and SRT/VTT/JSON readers."""

from __future__ import annotations

import contextlib
import json
import os
import re
import tempfile
from pathlib import Path

from metatranscribe.models import QualityReport, Segment, Transcript, TranscriptMetadata

_SRT_TS_RE = re.compile(
    r"^\s*(\d{2}):(\d{2}):(\d{2})[,.](\d{3})\s*-->\s*(\d{2}):(\d{2}):(\d{2})[,.](\d{3})"
)


def format_timestamp(seconds: float, *, sep: str = ",") -> str:
    """Format seconds as HH:MM:SS,mmm (SRT) or HH:MM:SS.mmm (VTT)."""
    ms_total = max(0, int(round(seconds * 1000)))
    hours, rem = divmod(ms_total, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    secs, millis = divmod(rem, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}{sep}{millis:03d}"


def format_clock(seconds: float) -> str:
    """Human-friendly HH:MM:SS timestamp for reports."""
    total = max(0, int(round(seconds)))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}"


def render_srt(transcript: Transcript) -> str:
    blocks: list[str] = []
    for idx, seg in enumerate(transcript.segments, start=1):
        blocks.append(
            f"{idx}\n"
            f"{format_timestamp(seg.start, sep=',')} --> {format_timestamp(seg.end, sep=',')}\n"
            f"{seg.text.strip()}"
        )
    return ("\n\n".join(blocks) + "\n") if blocks else ""


def render_vtt(transcript: Transcript) -> str:
    lines = ["WEBVTT", ""]
    for seg in transcript.segments:
        lines.append(
            f"{format_timestamp(seg.start, sep='.')} --> {format_timestamp(seg.end, sep='.')}\n"
            f"{seg.text.strip()}\n"
        )
    return "\n".join(lines).rstrip() + "\n"


def render_txt(transcript: Transcript) -> str:
    body = "\n".join(seg.text.strip() for seg in transcript.segments if seg.text.strip())
    return (body + "\n") if body else ""


def render_tsv(transcript: Transcript) -> str:
    rows = ["start\tend\ttext"]
    for seg in transcript.segments:
        start_ms = max(0, int(round(seg.start * 1000)))
        end_ms = max(start_ms, int(round(seg.end * 1000)))
        clean = seg.text.replace("\t", " ").replace("\r", " ").replace("\n", " ").strip()
        rows.append(f"{start_ms}\t{end_ms}\t{clean}")
    return "\n".join(rows) + "\n"


def render_json(transcript: Transcript) -> str:
    return json.dumps(transcript.to_dict(), ensure_ascii=False, indent=2) + "\n"


def render_format(transcript: Transcript, fmt: str) -> str:
    key = fmt.lower()
    if key == "srt":
        return render_srt(transcript)
    if key == "vtt":
        return render_vtt(transcript)
    if key == "txt":
        return render_txt(transcript)
    if key == "tsv":
        return render_tsv(transcript)
    if key == "json":
        return render_json(transcript)
    raise ValueError(f"Unsupported transcript format: {fmt!r}")


def format_report_text(report: QualityReport) -> str:
    lines = [
        f"Segments: {report.kept_segments} kept / {report.input_segments} raw"
        f" ({report.dropped_segments} dropped, {report.trimmed_repetitions} trimmed)"
    ]
    if report.dropped_by_reason:
        breakdown = ", ".join(f"{k}={v}" for k, v in report.dropped_by_reason.items())
        lines.append(f"Dropped by reason: {breakdown}")
    if report.gaps:
        gap_str = ", ".join(
            f"{format_clock(g.start)}–{format_clock(g.end)}" for g in report.gaps
        )
        lines.append(f"Gaps in record: {gap_str}")
    for warning in report.warnings:
        lines.append(f"Warning: {warning}")
    return "\n".join(lines)


def atomic_write_text(path: Path, content: str) -> Path:
    """Write text atomically using a temporary sibling file and os.replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp_name, 0o644)
        os.replace(tmp_name, path)
    except Exception:
        with contextlib.suppress(OSError):
            os.unlink(tmp_name)
        raise
    return path


def write_transcript(
    transcript: Transcript,
    output_dir: Path,
    stem: str,
    formats: tuple[str, ...],
    *,
    overwrite: bool = False,
) -> list[Path]:
    """Write requested formats atomically and return exact paths written."""
    output_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    # Keep consistent suffix when multiple formats are written for the same run.
    suffix = ""
    if not overwrite and any((output_dir / f"{stem}.{fmt}").exists() for fmt in formats):
        counter = 2
        while any((output_dir / f"{stem}-{counter}.{fmt}").exists() for fmt in formats):
            counter += 1
        suffix = f"-{counter}"

    for fmt in formats:
        target = output_dir / f"{stem}{suffix}.{fmt}"
        content = render_format(transcript, fmt)
        atomic_write_text(target, content)
        written.append(target)
    return written


def _ts_to_seconds(h: str, m: str, s: str, ms: str) -> float:
    return int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000.0


def _parse_cue_text(content: str) -> list[Segment]:
    segments: list[Segment] = []
    lines = content.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i].strip()
        if not line or line == "WEBVTT" or line.isdigit():
            i += 1
            continue
        match = _SRT_TS_RE.match(line)
        if not match:
            i += 1
            continue
        start = _ts_to_seconds(*match.groups()[:4])
        end = _ts_to_seconds(*match.groups()[4:])
        i += 1
        text_lines: list[str] = []
        while i < len(lines) and lines[i].strip():
            text_lines.append(lines[i].strip())
            i += 1
        text = " ".join(text_lines).strip()
        if text:
            segments.append(Segment(start=start, end=max(start, end), text=text))
    return segments


def read_transcript(path: Path) -> Transcript:
    """Load an existing .srt, .vtt, or .json transcript for format conversion."""
    if not path.is_file():
        raise FileNotFoundError(f"Transcript file not found: {path}")
    suffix = path.suffix.lower()
    raw = path.read_text(encoding="utf-8")

    if suffix == ".json":
        data = json.loads(raw)
        raw_segs = data.get("segments", [])
        segments = [
            Segment(
                start=float(item["start"]),
                end=float(item["end"]),
                text=str(item["text"]),
                no_speech_prob=item.get("no_speech_prob"),
                avg_logprob=item.get("avg_logprob"),
                compression_ratio=item.get("compression_ratio"),
                chunk_index=int(item.get("chunk_index", 0)),
            )
            for item in raw_segs
        ]
        meta_raw = data.get("metadata") or {}
        metadata = TranscriptMetadata(
            source_file=str(meta_raw.get("source_file", path.name)),
            model=str(meta_raw.get("model", "unknown")),
            language=str(meta_raw.get("language", "unknown")),
            preset=meta_raw.get("preset"),
            task=str(meta_raw.get("task", "transcribe")),
            duration_s=float(meta_raw.get("duration_s", segments[-1].end if segments else 0.0)),
            chunks=int(meta_raw.get("chunks", 1)),
            preprocessed=bool(meta_raw.get("preprocessed", False)),
            filtered=bool(meta_raw.get("filtered", False)),
            initial_prompt=meta_raw.get("initial_prompt"),
            elapsed_s=meta_raw.get("elapsed_s"),
        )
        return Transcript(segments=segments, metadata=metadata)

    if suffix in (".srt", ".vtt"):
        segments = _parse_cue_text(raw)
        duration_s = segments[-1].end if segments else 0.0
        metadata = TranscriptMetadata(
            source_file=path.name,
            model="imported",
            language="unknown",
            preset=None,
            task="transcribe",
            duration_s=duration_s,
            chunks=1,
            preprocessed=False,
            filtered=False,
        )
        return Transcript(segments=segments, metadata=metadata)

    raise ValueError(f"Unsupported input format {suffix!r}. Expected .srt, .vtt, or .json.")
