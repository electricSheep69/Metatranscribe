"""Data models shared across the Metatranscribe pipeline."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class MediaInfo:
    """Basic audio/container metadata obtained from ffprobe."""

    path: Path
    duration_s: float
    sample_rate: int | None = None
    channels: int | None = None
    codec_name: str | None = None
    size_bytes: int = 0


@dataclass(frozen=True)
class AudioChunk:
    """A slice of a normalized WAV file with its absolute offset."""

    index: int
    start_s: float
    end_s: float
    path: Path

    @property
    def duration_s(self) -> float:
        return max(0.0, self.end_s - self.start_s)


@dataclass
class Segment:
    """A single timed transcript segment."""

    start: float
    end: float
    text: str
    no_speech_prob: float | None = None
    avg_logprob: float | None = None
    compression_ratio: float | None = None
    chunk_index: int = 0

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "start": round(self.start, 3),
            "end": round(self.end, 3),
            "text": self.text,
        }
        if self.no_speech_prob is not None:
            data["no_speech_prob"] = round(self.no_speech_prob, 4)
        if self.avg_logprob is not None:
            data["avg_logprob"] = round(self.avg_logprob, 4)
        if self.compression_ratio is not None:
            data["compression_ratio"] = round(self.compression_ratio, 4)
        if self.chunk_index:
            data["chunk_index"] = self.chunk_index
        return data


@dataclass(frozen=True)
class DroppedSegment:
    """Audit record for a segment removed by post-processing."""

    start: float
    end: float
    text: str
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "start": round(self.start, 3),
            "end": round(self.end, 3),
            "text": self.text,
            "reason": self.reason,
        }


@dataclass(frozen=True)
class GapRange:
    """Merged timestamp range where speech was dropped or corrupted."""

    start: float
    end: float
    reasons: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "start": round(self.start, 3),
            "end": round(self.end, 3),
            "reasons": list(self.reasons),
        }


@dataclass
class QualityReport:
    """Summary of post-processing actions for a transcript."""

    input_segments: int = 0
    kept_segments: int = 0
    dropped_segments: int = 0
    trimmed_repetitions: int = 0
    dropped_by_reason: dict[str, int] = field(default_factory=dict)
    gaps: list[GapRange] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "input_segments": self.input_segments,
            "kept_segments": self.kept_segments,
            "dropped_segments": self.dropped_segments,
            "trimmed_repetitions": self.trimmed_repetitions,
            "dropped_by_reason": dict(self.dropped_by_reason),
            "gaps": [g.to_dict() for g in self.gaps],
            "warnings": list(self.warnings),
        }


@dataclass
class TranscriptMetadata:
    """Provenance and run configuration stored with JSON transcripts."""

    source_file: str
    model: str
    language: str
    preset: str | None
    task: str
    duration_s: float
    chunks: int
    preprocessed: bool
    filtered: bool
    initial_prompt: str | None = None
    elapsed_s: float | None = None
    vad_trimmed_s: float = 0.0
    resumed_chunks: int = 0

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "source_file": self.source_file,
            "model": self.model,
            "language": self.language,
            "preset": self.preset,
            "task": self.task,
            "duration_s": round(self.duration_s, 3),
            "chunks": self.chunks,
            "preprocessed": self.preprocessed,
            "filtered": self.filtered,
        }
        if self.initial_prompt:
            data["initial_prompt"] = self.initial_prompt
        if self.elapsed_s is not None:
            data["elapsed_s"] = round(self.elapsed_s, 2)
        if self.vad_trimmed_s > 0:
            data["vad_trimmed_s"] = round(self.vad_trimmed_s, 2)
        if self.resumed_chunks > 0:
            data["resumed_chunks"] = self.resumed_chunks
        return data


@dataclass
class Transcript:
    """Complete transcript result returned by the pipeline."""

    segments: list[Segment]
    metadata: TranscriptMetadata
    report: QualityReport = field(default_factory=QualityReport)

    @property
    def text(self) -> str:
        return "\n".join(seg.text for seg in self.segments if seg.text.strip())

    def to_dict(self) -> dict[str, Any]:
        return {
            "metadata": self.metadata.to_dict(),
            "quality_report": self.report.to_dict(),
            "text": self.text,
            "segments": [s.to_dict() for s in self.segments],
        }


@dataclass
class PipelineResult:
    """Outcome of transcribing one media file."""

    source: Path
    transcript: Transcript
    written_files: list[Path]
    trashed_to: Path | None = None
    dry_run: bool = False
