from __future__ import annotations

import math
import struct
import wave
from pathlib import Path

from metatranscribe.config import AudioConfig, Config, WatchConfig
from metatranscribe.models import Segment
from metatranscribe.state import StateStore
from metatranscribe.watch import is_supported_media, process_file, wait_for_file_stable


class _SimpleEngine:
    def __init__(self, should_fail: bool = False) -> None:
        self.should_fail = should_fail
        self.calls = 0

    def transcribe(self, audio_path: Path, options: object) -> list[Segment]:
        self.calls += 1
        if self.should_fail:
            raise RuntimeError("boom")
        return [Segment(0.0, 2.0, "recorded line")]


def test_is_supported_media() -> None:
    assert is_supported_media(Path("meeting.mkv")) is True
    assert is_supported_media(Path("meeting.MP3")) is True
    assert is_supported_media(Path(".hidden.mkv")) is False
    assert is_supported_media(Path("notes.txt")) is False


def test_state_store_dedup_and_retry(tmp_path: Path) -> None:
    db = tmp_path / "state.db"
    f = tmp_path / "call.mkv"
    f.write_bytes(b"abc")
    with StateStore(db) as store:
        assert store.should_process(f, size=3, mtime_ns=10) is True
        store.mark_done(f, size=3, mtime_ns=10, outputs=[tmp_path / "call.srt"])
        assert store.should_process(f, size=3, mtime_ns=10) is False
        # Changed mtime triggers reprocessing
        assert store.should_process(f, size=3, mtime_ns=20) is True

        store.mark_failed(f, size=3, mtime_ns=20, error="err")
        assert store.should_process(f, size=3, mtime_ns=20, retry_failed=False) is False
        assert store.should_process(f, size=3, mtime_ns=20, retry_failed=True) is True


def test_wait_for_file_stable(tmp_path: Path) -> None:
    f = tmp_path / "growing.wav"
    f.write_bytes(b"1234")
    t = [0.0]

    def clock() -> float:
        return t[0]

    def sleep(dt: float) -> None:
        t[0] += dt

    cfg = WatchConfig(settle_seconds=2.0, poll_interval_seconds=1.0, max_wait_seconds=10.0)
    sig = wait_for_file_stable(f, cfg, sleep_fn=sleep, clock_fn=clock)
    assert sig is not None and sig[0] == 4

    missing = wait_for_file_stable(tmp_path / "gone.wav", cfg, sleep_fn=sleep, clock_fn=clock)
    assert missing is None


def test_process_file_skips_completed_and_records_failure(tmp_path: Path, monkeypatch) -> None:
    media = tmp_path / "rec.wav"
    with wave.open(str(media), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        wf.writeframes(
            b"".join(
                struct.pack("<h", int(3000 * math.sin(2 * math.pi * 220 * i / 16000)))
                for i in range(16000)
            )
        )
    cfg = Config(
        output_dir=tmp_path / "out",
        notify=False,
        audio=AudioConfig(preprocess=False),
    )
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setattr("metatranscribe.watch.notify", lambda *a, **kw: True)

    def instant_wait(p: Path, _w: WatchConfig) -> tuple[int, int]:
        st = p.stat()
        return (st.st_size, st.st_mtime_ns)

    with StateStore(tmp_path / "state.db") as store:
        fail_engine = _SimpleEngine(should_fail=True)
        ok = process_file(media, cfg, store, engine=fail_engine, wait_fn=instant_wait)
        assert ok is False
        rec = store.get(media)
        assert rec is not None and rec.status == "failed"
        assert fail_engine.calls == 1

        # Without retry_failed it is skipped
        skipped = process_file(media, cfg, store, engine=fail_engine, wait_fn=instant_wait)
        assert skipped is False
        assert fail_engine.calls == 1
