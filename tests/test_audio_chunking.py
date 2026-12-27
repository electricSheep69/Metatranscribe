from __future__ import annotations

import json
import math
import struct
import wave
from pathlib import Path

import pytest

from metatranscribe.audio import (
    AudioError,
    build_audio_filter,
    build_extract_command,
    parse_ffprobe_json,
)
from metatranscribe.chunking import parse_silences, plan_chunks, slice_wav_chunks
from metatranscribe.config import AudioConfig, ChunkingConfig


def _make_sine_wav(path: Path, duration_s: float = 3.0, rate: int = 16000) -> Path:
    n_frames = int(duration_s * rate)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        frames = bytearray()
        for i in range(n_frames):
            sample = int(8000 * math.sin(2 * math.pi * 440 * i / rate))
            frames.extend(struct.pack("<h", sample))
        wf.writeframes(bytes(frames))
    return path


def test_parse_ffprobe_json_valid_and_missing_audio() -> None:
    payload = json.dumps(
        {
            "format": {"duration": "123.45", "size": "987654"},
            "streams": [
                {"codec_type": "video", "codec_name": "h264"},
                {"codec_type": "audio", "codec_name": "aac", "sample_rate": "48000", "channels": 2},
            ],
        }
    )
    info = parse_ffprobe_json(payload, Path("meeting.mkv"))
    assert info.duration_s == pytest.approx(123.45)
    assert info.sample_rate == 48000
    assert info.channels == 2
    assert info.codec_name == "aac"
    assert info.size_bytes == 987654

    video_only = json.dumps({"format": {"duration": "10"}, "streams": [{"codec_type": "video"}]})
    with pytest.raises(AudioError, match="No audio stream"):
        parse_ffprobe_json(video_only, Path("silent.mp4"))


def test_build_extract_command_and_filter() -> None:
    cfg = AudioConfig(preprocess=True, sample_rate=16000, highpass_hz=80, loudnorm=True)
    assert build_audio_filter(cfg) == "highpass=f=80,loudnorm=I=-16:TP=-1.5:LRA=11"
    cmd = build_extract_command(Path("in.mkv"), Path("out.wav"), cfg)
    assert "-ac" in cmd and "1" in cmd
    assert "-ar" in cmd and "16000" in cmd
    assert "-af" in cmd


def test_parse_silences_handles_open_trailing_interval() -> None:
    stderr = """
    [silencedetect @ 0x0] silence_start: 10.2
    [silencedetect @ 0x0] silence_end: 11.8 | silence_duration: 1.6
    [silencedetect @ 0x0] silence_start: 590.0
    """
    assert parse_silences(stderr, total_duration_s=600.0) == [
        (10.2, 11.8),
        (590.0, 600.0),
    ]


def test_plan_chunks_prefers_silence_and_folds_short_tail() -> None:
    cfg = ChunkingConfig(enabled=True, max_duration_s=600.0, search_window_s=60.0)
    # Short recording stays single chunk
    assert plan_chunks(300.0, cfg) == [(0.0, 300.0)]

    # Slightly over 600s folds into one chunk (min_tail_s = 30s)
    assert plan_chunks(620.0, cfg) == [(0.0, 620.0)]

    # Long recording snaps to silence inside [540, 600]
    silences = [(555.0, 557.0), (580.0, 584.0)]
    chunks = plan_chunks(1300.0, cfg, silences=silences)
    assert chunks[0] == (0.0, pytest.approx(582.0))
    assert chunks[1][0] == pytest.approx(582.0)
    assert chunks[-1][1] == pytest.approx(1300.0)


def test_slice_wav_chunks_preserves_total_duration(tmp_path: Path) -> None:
    wav_path = _make_sine_wav(tmp_path / "full.wav", duration_s=3.0, rate=16000)
    chunks = slice_wav_chunks(wav_path, [(0.0, 1.25), (1.25, 3.0)], tmp_path / "chunks")
    assert len(chunks) == 2
    assert chunks[0].start_s == pytest.approx(0.0)
    assert chunks[0].end_s == pytest.approx(1.25)
    assert chunks[1].start_s == pytest.approx(1.25)
    assert chunks[1].end_s == pytest.approx(3.0)
    with wave.open(str(chunks[1].path), "rb") as wf:
        assert wf.getnframes() / wf.getframerate() == pytest.approx(1.75)
