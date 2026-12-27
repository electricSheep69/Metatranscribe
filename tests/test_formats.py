from __future__ import annotations

import json
from pathlib import Path

from metatranscribe.formats import (
    format_report_text,
    read_transcript,
    render_format,
    write_transcript,
)
from metatranscribe.models import GapRange, QualityReport, Segment, Transcript, TranscriptMetadata


def _sample_transcript() -> Transcript:
    meta = TranscriptMetadata(
        source_file="call.mkv",
        model="mlx-community/whisper-large-v3-turbo",
        language="hi",
        preset="hinglish",
        task="transcribe",
        duration_s=12.5,
        chunks=1,
        preprocessed=True,
        filtered=True,
    )
    report = QualityReport(
        input_segments=3,
        kept_segments=2,
        dropped_segments=1,
        dropped_by_reason={"phantom": 1},
        gaps=[GapRange(start=4.0, end=7.0, reasons=("phantom",))],
    )
    return Transcript(
        segments=[
            Segment(0.0, 3.5, "नमस्ते टीम"),
            Segment(7.0, 12.5, "बजट मंजूर हुआ"),
        ],
        metadata=meta,
        report=report,
    )


def test_render_all_formats_and_roundtrip(tmp_path: Path) -> None:
    tx = _sample_transcript()
    srt = render_format(tx, "srt")
    assert "00:00:00,000 --> 00:00:03,500" in srt
    assert "नमस्ते टीम" in srt

    vtt = render_format(tx, "vtt")
    assert vtt.startswith("WEBVTT")
    assert "00:00:07.000 --> 00:00:12.500" in vtt

    txt = render_format(tx, "txt")
    assert txt == "नमस्ते टीम\nबजट मंजूर हुआ\n"

    tsv = render_format(tx, "tsv")
    assert tsv.splitlines()[0] == "start\tend\ttext"
    assert "7000\t12500\tबजट मंजूर हुआ" in tsv

    payload = json.loads(render_format(tx, "json"))
    assert payload["metadata"]["preset"] == "hinglish"
    assert payload["quality_report"]["dropped_by_reason"] == {"phantom": 1}

    srt_path = tmp_path / "call.srt"
    srt_path.write_text(srt, encoding="utf-8")
    loaded = read_transcript(srt_path)
    assert [s.text for s in loaded.segments] == ["नमस्ते टीम", "बजट मंजूर हुआ"]

    json_path = tmp_path / "call.json"
    json_path.write_text(render_format(tx, "json"), encoding="utf-8")
    loaded_json = read_transcript(json_path)
    assert loaded_json.metadata.language == "hi"


def test_write_transcript_non_destructive_suffix(tmp_path: Path) -> None:
    tx = _sample_transcript()
    first = write_transcript(tx, tmp_path, "meeting", ("srt", "json"), overwrite=False)
    second = write_transcript(tx, tmp_path, "meeting", ("srt", "json"), overwrite=False)
    assert [p.name for p in first] == ["meeting.srt", "meeting.json"]
    assert [p.name for p in second] == ["meeting-2.srt", "meeting-2.json"]
    assert (first[0].stat().st_mode & 0o777) == 0o644

    overwritten = write_transcript(tx, tmp_path, "meeting", ("srt",), overwrite=True)
    assert [p.name for p in overwritten] == ["meeting.srt"]


def test_format_report_text() -> None:
    report = _sample_transcript().report
    text = format_report_text(report)
    assert "2 kept / 3 raw" in text
    assert "phantom=1" in text
    assert "00:00:04–00:00:07" in text
