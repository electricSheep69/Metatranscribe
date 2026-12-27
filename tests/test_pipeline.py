from __future__ import annotations

import math
import struct
import wave
from pathlib import Path

from metatranscribe.config import AudioConfig, ChunkingConfig, Config, FilterConfig
from metatranscribe.engine import TranscribeOptions, resolve_cached_hf_snapshot
from metatranscribe.macos import move_to_trash
from metatranscribe.models import Segment
from metatranscribe.pipeline import run_pipeline


class _FakeEngine:
    def __init__(self) -> None:
        self.calls: list[tuple[Path, TranscribeOptions]] = []

    def transcribe(self, audio_path: Path, options: TranscribeOptions) -> list[Segment]:
        self.calls.append((audio_path, options))
        return [
            Segment(0.0, 1.0, "hello team"),
            Segment(1.0, 2.0, "foreign foreign"),
        ]


def _make_wav(path: Path, duration_s: float = 2.5, rate: int = 16000) -> Path:
    n_frames = int(duration_s * rate)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        data = b"".join(
            struct.pack("<h", int(4000 * math.sin(2 * math.pi * 220 * i / rate)))
            for i in range(n_frames)
        )
        wf.writeframes(data)
    return path


def test_move_to_trash_handles_collision(tmp_path: Path) -> None:
    trash = tmp_path / "Trash"
    trash.mkdir()
    (trash / "meeting.wav").write_bytes(b"old")
    src = tmp_path / "meeting.wav"
    src.write_bytes(b"new")

    moved = move_to_trash(src, trash_dir=trash)
    assert not src.exists()
    assert moved.exists()
    assert moved.name != "meeting.wav"
    assert (trash / "meeting.wav").read_bytes() == b"old"


def test_pipeline_end_to_end_with_fake_engine_and_chunking(tmp_path: Path) -> None:
    source = _make_wav(tmp_path / "meeting.wav", duration_s=4.0)
    out_dir = tmp_path / "out"
    trash = tmp_path / "Trash"
    cfg = Config(
        language="en",
        preset="en",
        formats=("srt", "json", "txt"),
        output_dir=out_dir,
        trash_source=True,
        notify=False,
        audio=AudioConfig(preprocess=True, sample_rate=16000, highpass_hz=0, loudnorm=False),
        chunking=ChunkingConfig(enabled=True, max_duration_s=2.0, search_window_s=0.5),
        filtering=FilterConfig(enabled=True),
    )
    fake = _FakeEngine()
    result = run_pipeline(
        source,
        cfg,
        engine=fake,
        lock_path=tmp_path / "tx.lock",
        trash_dir=trash,
        cache_root=tmp_path / "cache",
    )

    assert len(fake.calls) == 2
    assert [p.name for p in result.written_files] == [
        "meeting.srt",
        "meeting.json",
        "meeting.txt",
    ]
    assert result.trashed_to is not None and result.trashed_to.exists()
    assert not source.exists()
    # Both chunks had 1 good segment and 1 'foreign' phantom dropped.
    assert result.transcript.report.kept_segments == 2
    assert result.transcript.report.dropped_segments == 2
    assert result.transcript.segments[1].start >= 1.5
    assert (out_dir / "meeting.txt").read_text(encoding="utf-8") == "hello team\nhello team\n"


def test_pipeline_dry_run_does_not_invoke_engine(tmp_path: Path) -> None:
    source = _make_wav(tmp_path / "dry.wav", duration_s=1.5)
    cfg = Config(output_dir=tmp_path / "out", formats=("srt",))
    fake = _FakeEngine()
    result = run_pipeline(
        source,
        cfg,
        engine=fake,
        dry_run=True,
        lock_path=tmp_path / "dry.lock",
    )
    assert result.dry_run is True
    assert fake.calls == []
    assert result.written_files == []


def test_resolve_cached_hf_snapshot(tmp_path: Path) -> None:
    hub = tmp_path / "hub"
    repo = hub / "models--mlx-community--whisper-large-v3-turbo"
    snap = repo / "snapshots" / "abc123"
    snap.mkdir(parents=True)
    (repo / "refs").mkdir(parents=True)
    (repo / "refs" / "main").write_text("abc123\n", encoding="utf-8")

    found = resolve_cached_hf_snapshot("mlx-community/whisper-large-v3-turbo", cache_root=hub)
    assert found == snap
    assert resolve_cached_hf_snapshot("mlx-community/missing-model", cache_root=hub) is None


def test_pipeline_passes_offline_verbose_and_reveals(tmp_path: Path, monkeypatch) -> None:
    source = _make_wav(tmp_path / "flags.wav", duration_s=1.0)
    revealed: list[Path] = []
    monkeypatch.setattr("metatranscribe.pipeline.reveal_in_finder", lambda p: revealed.append(p) or True)
    cfg = Config(
        output_dir=tmp_path / "out",
        formats=("srt",),
        offline=True,
        verbose=True,
        reveal=True,
        audio=AudioConfig(preprocess=False),
    )
    fake = _FakeEngine()
    result = run_pipeline(
        source,
        cfg,
        engine=fake,
        lock_path=tmp_path / "flags.lock",
        cache_root=tmp_path / "cache",
    )
    assert len(fake.calls) == 1
    assert fake.calls[0][1].offline is True
    assert fake.calls[0][1].verbose is True
    assert revealed == [result.written_files[0]]
