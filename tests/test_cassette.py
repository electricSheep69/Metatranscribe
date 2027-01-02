from __future__ import annotations

import io
import math
import struct
import wave
from pathlib import Path

from metatranscribe.cassette import FRAME_WIDTH, CassetteDisplay, render_frame, run_demo
from metatranscribe.config import AudioConfig, ChunkingConfig, Config, VadConfig
from metatranscribe.engine import FrameProgressCallback, TranscribeOptions, _capture_tqdm_progress
from metatranscribe.models import Segment
from metatranscribe.pipeline import run_pipeline


def _make_wav(path: Path, duration_s: float = 1.0, rate: int = 16000) -> Path:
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


def test_every_frame_is_plain_ascii_and_fixed_width() -> None:
    states = [
        (None, "TRANSCRIBING", None),
        (0.0, "TRANSCRIBING", None),
        (0.42, "TRANSCRIBING", None),
        (1.0, "WRITING MINUTES", None),
        (1.0, "COMPLETE", None),
        (0.5, "FAILED", "Disk full — café\nline2"),
        (0.5, "FAILED", "Very long error message that definitely exceeds forty four characters by a lot"),
    ]
    for progress, status, error in states:
        for frame_idx in range(8):
            lines = render_frame(
                progress=progress,
                status=status,
                frame_index=frame_idx,
                label="METATRANSCRIBE 90",
                error=error,
            )
            for line in lines:
                assert len(line) == FRAME_WIDTH, f"Bad width {len(line)}: {line!r}"
                assert all(32 <= ord(ch) <= 126 for ch in line), f"Non-ASCII char in {line!r}"


def test_tape_moves_left_to_right_and_indeterminate_hides_percent() -> None:
    start = "\n".join(render_frame(progress=0.0, status="TRANSCRIBING", frame_index=0))
    end = "\n".join(render_frame(progress=1.0, status="TRANSCRIBING", frame_index=0))
    mid = "\n".join(render_frame(progress=0.42, status="TRANSCRIBING", frame_index=1))
    indeterminate = "\n".join(render_frame(progress=None, status="TRANSCRIBING", frame_index=2))

    # At 0% tape pack is on the left; at 100% tape pack is on the right.
    assert "|@@@@@.......|" in start
    assert "|.......@@@@@|" in end
    assert "42%" in mid
    assert "%" not in indeterminate


def test_non_tty_fallback_and_idempotent_stop() -> None:
    buf = io.StringIO()
    display = CassetteDisplay(stream=buf, force_tty=False)
    display.start("TRANSCRIBING")
    display.update(progress=0.0, status="TRANSCRIBING")
    display.update(progress=0.4, status="TRANSCRIBING")
    display.update(progress=1.0, status="WRITING MINUTES")
    display.stop(status="COMPLETE")
    display.stop(status="COMPLETE")  # idempotent

    out = buf.getvalue()
    assert "TRANSCRIBING" in out
    assert "WRITING MINUTES" in out
    assert "COMPLETE" in out
    assert "\x1b[" not in out


def test_tty_hides_and_restores_cursor_on_ctrl_c() -> None:
    buf = io.StringIO()
    display = CassetteDisplay(stream=buf, force_tty=True, fps=20.0)
    try:
        with display:
            display.update(progress=0.3, status="TRANSCRIBING")
            raise KeyboardInterrupt
    except KeyboardInterrupt:
        pass

    out = buf.getvalue()
    assert "\x1b[?25l" in out
    assert "\x1b[?25h" in out
    assert "FAILED: Cancelled (Ctrl+C)" in out


def test_tqdm_progress_hook_reports_real_fractions() -> None:
    import tqdm

    original = tqdm.tqdm
    seen: list[float] = []
    with _capture_tqdm_progress(seen.append), tqdm.tqdm(total=100, disable=True) as pbar:
        pbar.update(25)
        pbar.update(50)
        pbar.update(25)
    assert tqdm.tqdm is original
    assert seen == [0.25, 0.75, 1.0]


def test_pipeline_drives_cassette_real_progress(tmp_path: Path) -> None:
    source = _make_wav(tmp_path / "tape.wav", duration_s=1.0)
    cfg = Config(
        output_dir=tmp_path / "out",
        formats=("srt",),
        resume=False,
        audio=AudioConfig(preprocess=False),
        vad=VadConfig(enabled=False),
        chunking=ChunkingConfig(enabled=False),
    )

    class _ProgressEngine:
        def transcribe(
            self,
            audio_path: Path,
            options: TranscribeOptions,
            *,
            on_progress: FrameProgressCallback | None = None,
        ) -> list[Segment]:
            if on_progress is not None:
                on_progress(0.5)
                on_progress(1.0)
            return [Segment(0.0, 1.0, "hello cassette")]

    buf = io.StringIO()
    display = CassetteDisplay(stream=buf, force_tty=False)
    result = run_pipeline(
        source,
        cfg,
        engine=_ProgressEngine(),
        display=display,
        lock_path=tmp_path / "tape.lock",
        cache_root=tmp_path / "cache",
    )
    assert result.written_files[0].exists()
    out = buf.getvalue()
    assert "TRANSCRIBING" in out
    assert "COMPLETE" in out


def test_demo_mode_non_tty() -> None:
    buf = io.StringIO()
    rc = run_demo(duration_s=0.1, fail=False, stream=buf)
    assert rc == 0
    assert "WRITING MINUTES" in buf.getvalue()
    assert "COMPLETE" in buf.getvalue()

    buf_fail = io.StringIO()
    rc_fail = run_demo(duration_s=0.1, fail=True, stream=buf_fail)
    assert rc_fail == 1
    assert "FAILED:" in buf_fail.getvalue()
