from __future__ import annotations

import math
import struct
import wave
from pathlib import Path

import pytest

from metatranscribe.cache import ChunkCache
from metatranscribe.config import AudioConfig, ChunkingConfig, Config, FilterConfig, VadConfig
from metatranscribe.engine import TranscribeOptions
from metatranscribe.models import Segment
from metatranscribe.pipeline import run_pipeline
from metatranscribe.vad import (
    build_timeline_map,
    compact_wav_to_speech,
    invert_silences_to_speech,
    remap_segments,
    remap_timestamp,
)


def _write_tone_silence_tone_wav(
    path: Path,
    *,
    tone1_s: float = 1.5,
    silence_s: float = 3.0,
    tone2_s: float = 1.5,
    rate: int = 16000,
) -> Path:
    def _tone(dur_s: float) -> bytes:
        n = int(dur_s * rate)
        return b"".join(
            struct.pack("<h", int(8000 * math.sin(2 * math.pi * 440 * i / rate)))
            for i in range(n)
        )

    def _silence(dur_s: float) -> bytes:
        return b"\x00\x00" * int(dur_s * rate)

    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(_tone(tone1_s) + _silence(silence_s) + _tone(tone2_s))
    return path


def test_invert_silences_and_remap_timestamps() -> None:
    spans = invert_silences_to_speech(
        total_duration_s=20.0,
        silences=[(5.0, 10.0), (14.0, 18.0)],
        pad_s=0.25,
    )
    assert spans == [(0.0, 5.25), (9.75, 14.25), (17.75, 20.0)]

    # Completely silent file returns empty list
    assert invert_silences_to_speech(10.0, [(0.0, 10.0)], pad_s=0.25) == []

    timeline = build_timeline_map(spans)
    assert remap_timestamp(0.0, timeline) == pytest.approx(0.0)
    assert remap_timestamp(5.25, timeline) == pytest.approx(5.25)
    assert remap_timestamp(6.0, timeline) == pytest.approx(10.5)
    assert remap_timestamp(10.0, timeline) == pytest.approx(18.0)

    remapped = remap_segments([Segment(5.5, 10.5, "after gap")], timeline)
    assert remapped[0].start == pytest.approx(10.0)
    assert remapped[0].end == pytest.approx(18.5)


def test_compact_wav_to_speech(tmp_path: Path) -> None:
    src = _write_tone_silence_tone_wav(tmp_path / "mixed.wav")
    dest = tmp_path / "compact.wav"
    timeline = compact_wav_to_speech(src, [(0.0, 1.75), (4.25, 6.0)], dest)
    assert len(timeline) == 2
    with wave.open(str(dest), "rb") as wf:
        assert wf.getnframes() / wf.getframerate() == pytest.approx(3.5)


def test_chunk_cache_manifest_roundtrip_and_invalidation(tmp_path: Path) -> None:
    cache = ChunkCache("job1", root=tmp_path)
    assert cache.prepare([(0.0, 5.0), (5.0, 10.0)]) is False
    cache.save_chunk(0, [Segment(0.0, 2.0, "first chunk")])

    assert cache.prepare([(0.0, 5.0), (5.0, 10.0)]) is True
    loaded = cache.load_chunk(0)
    assert loaded is not None and loaded[0].text == "first chunk"
    assert cache.load_chunk(1) is None

    # Changed boundaries invalidate cache
    assert cache.prepare([(0.0, 6.0), (6.0, 10.0)]) is False
    assert cache.load_chunk(0) is None

    cache.clear()
    assert not cache.job_dir.exists()


def test_pipeline_resumes_after_mid_run_failure(tmp_path: Path) -> None:
    source = _write_tone_silence_tone_wav(
        tmp_path / "long.wav", tone1_s=2.0, silence_s=0.0, tone2_s=2.0
    )
    cache_root = tmp_path / "cache"
    cfg = Config(
        language="en",
        preset="en",
        formats=("srt", "json"),
        output_dir=tmp_path / "out",
        resume=True,
        audio=AudioConfig(preprocess=True, sample_rate=16000, highpass_hz=0, loudnorm=False),
        vad=VadConfig(enabled=False),
        chunking=ChunkingConfig(enabled=True, max_duration_s=2.0, search_window_s=0.5),
        filtering=FilterConfig(enabled=True),
    )

    class _FlakyEngine:
        def __init__(self, fail_on_call: int | None) -> None:
            self.fail_on_call = fail_on_call
            self.calls = 0

        def transcribe(self, audio_path: Path, options: TranscribeOptions) -> list[Segment]:
            self.calls += 1
            if self.fail_on_call == self.calls:
                raise RuntimeError("simulated crash")
            return [Segment(0.0, 1.0, f"chunk-text-{self.calls}")]

    # First run succeeds on chunk 0, fails on chunk 1 -> chunk 0 remains cached.
    flaky = _FlakyEngine(fail_on_call=2)
    with pytest.raises(RuntimeError, match="simulated crash"):
        run_pipeline(
            source,
            cfg,
            engine=flaky,
            lock_path=tmp_path / "tx.lock",
            cache_root=cache_root,
        )
    assert flaky.calls == 2

    # Second run resumes chunk 0 from cache and only transcribes chunk 1.
    healthy = _FlakyEngine(fail_on_call=None)
    result = run_pipeline(
        source,
        cfg,
        engine=healthy,
        lock_path=tmp_path / "tx.lock",
        cache_root=cache_root,
    )
    assert healthy.calls == 1
    assert result.transcript.metadata.resumed_chunks == 1
    assert len(result.transcript.segments) == 2
    assert result.transcript.segments[0].text == "chunk-text-1"
    # Cache cleaned up after final output written
    assert list(cache_root.iterdir()) == []


def test_pipeline_vad_trims_dead_air_and_remaps_timestamps(tmp_path: Path) -> None:
    source = _write_tone_silence_tone_wav(
        tmp_path / "vad.wav", tone1_s=1.5, silence_s=3.5, tone2_s=1.5
    )
    cfg = Config(
        language="en",
        preset="en",
        formats=("srt",),
        output_dir=tmp_path / "out",
        resume=False,
        audio=AudioConfig(preprocess=True, sample_rate=16000, highpass_hz=0, loudnorm=False),
        vad=VadConfig(enabled=True, noise_db=-35.0, min_silence_s=2.0, pad_s=0.25, min_saved_s=1.0),
        chunking=ChunkingConfig(enabled=False),
        filtering=FilterConfig(enabled=True),
    )

    class _DurationCheckEngine:
        def __init__(self) -> None:
            self.seen_duration_s = 0.0

        def transcribe(self, audio_path: Path, options: TranscribeOptions) -> list[Segment]:
            with wave.open(str(audio_path), "rb") as wf:
                self.seen_duration_s = wf.getnframes() / wf.getframerate()
            return [
                Segment(0.2, 1.0, "before silence"),
                Segment(self.seen_duration_s - 1.0, self.seen_duration_s - 0.2, "after silence"),
            ]

    eng = _DurationCheckEngine()
    result = run_pipeline(
        source,
        cfg,
        engine=eng,
        lock_path=tmp_path / "vad.lock",
        cache_root=tmp_path / "cache",
    )
    assert eng.seen_duration_s < 4.5
    assert result.transcript.metadata.vad_trimmed_s > 2.0
    assert result.transcript.segments[0].start == pytest.approx(0.2, abs=0.1)
    assert result.transcript.segments[1].start > 4.5
