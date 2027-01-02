"""Standalone animated ASCII cassette progress display (plain ASCII, zero extra deps)."""

from __future__ import annotations

import atexit
import contextlib
import shutil
import sys
import threading
import time
from typing import TextIO

FRAME_WIDTH = 44  # Outer width including border characters '|'
INNER_WIDTH = FRAME_WIDTH - 2

_HIDE_CURSOR = "\x1b[?25l"
_SHOW_CURSOR = "\x1b[?25h"
_CLEAR_LINE = "\x1b[2K"

# Four 3-row reel frames (each row is exactly 7 plain-ASCII chars).
_REEL_FRAMES: tuple[tuple[str, str, str], ...] = (
    ("\\  |  /", " --O-- ", "/  |  \\"),
    ("  \\|/  ", " --O-- ", "  /|\\  "),
    ("-  \\  -", " | O | ", "-  /  -"),
    ("  /|\\  ", " --O-- ", "  \\|/  "),
)


def _to_ascii(text: str) -> str:
    """Replace non-ASCII or control characters so every rendered line stays plain ASCII."""
    cleaned = "".join(ch if 32 <= ord(ch) <= 126 else " " for ch in text)
    return " ".join(cleaned.split())


def _fit_line(inner: str, width: int = INNER_WIDTH) -> str:
    """Pad or truncate inner content to exact INNER_WIDTH plain-ASCII characters."""
    if len(inner) > width:
        inner = inner[: max(0, width - 3)] + "..." if width >= 3 else inner[:width]
    return f"|{inner.ljust(width)}|"


def _tape_window(progress: float | None, frame_index: int, slots: int = 12) -> tuple[str, str]:
    """Render two rows of the center tape window showing left-to-right transfer."""
    ribbon_chars = ("=", "-", ">", "-")
    if progress is None:
        pos = frame_index % slots
        top = ["."] * slots
        bot = ["_"] * slots
        top[pos] = "@"
        top[(pos + 1) % slots] = "@"
        bot[pos] = "="
        return "".join(top), "".join(bot)

    p = max(0.0, min(1.0, progress))
    max_pack = 5
    left_pack = int(round(max_pack * (1.0 - p)))
    right_pack = int(round(max_pack * p))
    gap = max(0, slots - left_pack - right_pack)
    ch = ribbon_chars[frame_index % len(ribbon_chars)]
    top = ("@" * left_pack) + ("." * gap) + ("@" * right_pack)
    # Bottom ribbon row shows subtle motion while actively transcribing.
    bot_mid = (ch * gap) if 0.0 < p < 1.0 else ("_" * gap)
    bot = ("#" * left_pack) + bot_mid + ("#" * right_pack)
    return top[:slots].ljust(slots, "."), bot[:slots].ljust(slots, "_")


def _progress_bar(progress: float | None, frame_index: int, bar_width: int = 24) -> str:
    """Render bracketed ASCII progress bar; omits percentage when progress is None."""
    if progress is None:
        slug_len = 5
        span = bar_width - slug_len
        step = frame_index % (span * 2) if span > 0 else 0
        pos = step if step <= span else (span * 2 - step)
        inner = ("." * pos) + "<===>" + ("." * max(0, bar_width - pos - slug_len))
        return f"[{inner}]"

    p = max(0.0, min(1.0, progress))
    filled = int(round(bar_width * p))
    pct = int(round(p * 100))
    inner = ("#" * filled) + ("." * (bar_width - filled))
    return f"[{inner}] {pct:3d}%"


def render_frame(
    *,
    progress: float | None = None,
    status: str = "TRANSCRIBING",
    frame_index: int = 0,
    label: str = "METATRANSCRIBE 90",
    error: str | None = None,
) -> list[str]:
    """Render a complete ASCII cassette frame where every line is exact width FRAME_WIDTH."""
    border = "." + ("-" * INNER_WIDTH) + "."
    bottom = "'" + ("-" * INNER_WIDTH) + "'"

    safe_label = _to_ascii(label)[: INNER_WIDTH - 8]
    pad_total = (INNER_WIDTH - 4) - len(safe_label)  # reserve "o " and " o"
    left_pad = pad_total // 2
    right_pad = pad_total - left_pad
    header = _fit_line(f" o{' ' * left_pad}{safe_label}{' ' * right_pad}o ")

    reel_top, reel_mid, reel_bot = _REEL_FRAMES[frame_index % len(_REEL_FRAMES)]
    win_top, win_bot = _tape_window(progress, frame_index, slots=12)

    if status.upper() == "FAILED" and error:
        status_text = f"FAILED: {_to_ascii(error)}"
    elif status.upper() == "TRANSCRIBING" and progress is None:
        dots = "." * ((frame_index % 3) + 1)
        status_text = f"TRANSCRIBING{dots}"
    elif status.upper() == "WRITING MINUTES":
        dots = "." * ((frame_index % 3) + 1)
        status_text = f"WRITING MINUTES{dots}"
    else:
        status_text = _to_ascii(status)

    bar_line = _progress_bar(progress, frame_index, bar_width=24)

    lines = [
        border,
        header,
        _fit_line("    .-------.   ____________   .-------.  "),
        _fit_line(f"    |{reel_top}|  |{win_top}|  |{reel_top}|  "),
        _fit_line(f"    |{reel_mid}|  |{win_bot}|  |{reel_mid}|  "),
        _fit_line(f"    |{reel_bot}|  |____________|  |{reel_bot}|  "),
        _fit_line("    '-------'                  '-------'  "),
        _fit_line(f"   {bar_line}"),
        _fit_line(f"   {status_text}"),
        _fit_line(r"       /   ( )   [_]  [_]   ( )   \       "),
        bottom,
    ]
    return lines


class CassetteDisplay:
    """Thread-safe animated ASCII cassette progress display with non-TTY fallback."""

    def __init__(
        self,
        *,
        label: str = "METATRANSCRIBE 90",
        stream: TextIO | None = None,
        fps: float = 8.0,
        force_tty: bool | None = None,
    ) -> None:
        self.label = label
        self._stream: TextIO = stream if stream is not None else sys.stdout
        self._interval = 1.0 / max(1.0, fps)
        self._is_tty = (
            force_tty
            if force_tty is not None
            else bool(getattr(self._stream, "isatty", lambda: False)())
        )
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

        self._started = False
        self._stopped = False
        self._cursor_hidden = False
        self._drawn_lines = 0
        self._frame_index = 0

        self._progress: float | None = None
        self._status = "TRANSCRIBING"
        self._error: str | None = None
        self._last_plain_status: str | None = None
        self._last_plain_pct_bucket: int | None = None

    @property
    def is_tty(self) -> bool:
        return self._is_tty

    def start(self, status: str = "TRANSCRIBING") -> None:
        """Start rendering the cassette animation (or plain-text output on non-TTY)."""
        with self._lock:
            if self._started:
                return
            self._started = True
            self._stopped = False
            self._status = status
            self._progress = None
            self._error = None
            self._stop_event.clear()

        if self._is_tty:
            self._hide_cursor()
            atexit.register(self._restore_cursor)
            self._draw_tty_frame(advance=True)
            self._thread = threading.Thread(
                target=self._run_loop,
                name="metatranscribe-cassette",
                daemon=True,
            )
            self._thread.start()
        else:
            self._emit_plain(status, None, None)

    def update(
        self,
        progress: float | None = None,
        status: str | None = None,
        *,
        error: str | None = None,
    ) -> None:
        """Update progress (0.0..1.0 or None for indeterminate) and/or status."""
        with self._lock:
            if progress is not None:
                self._progress = max(0.0, min(1.0, float(progress)))
            if status is not None:
                self._status = status
            if error is not None:
                self._error = error
            cur_status = self._status
            cur_progress = self._progress
            cur_error = self._error

        if not self._is_tty and self._started:
            self._emit_plain(cur_status, cur_progress, cur_error)

    def stop(
        self,
        status: str | None = None,
        *,
        error: str | None = None,
    ) -> None:
        """Stop animation, draw final state, and always restore the terminal cursor."""
        with self._lock:
            if self._stopped:
                return
            self._stopped = True
            if status is not None:
                self._status = status
                if status.upper() == "COMPLETE":
                    self._progress = 1.0
            if error is not None:
                self._error = error
            cur_status = self._status
            cur_progress = self._progress
            cur_error = self._error

        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=0.5)
            self._thread = None

        if self._is_tty:
            try:
                if self._started:
                    self._draw_tty_frame(advance=False)
            finally:
                self._restore_cursor()
                with contextlib.suppress(Exception):
                    atexit.unregister(self._restore_cursor)
        elif self._started:
            self._emit_plain(cur_status, cur_progress, cur_error, force=True)

    def __enter__(self) -> CassetteDisplay:
        self.start()
        return self

    def __exit__(self, exc_type: type[BaseException] | None, exc: BaseException | None, _tb: object) -> None:
        if exc_type is None:
            self.stop(status="COMPLETE")
        elif issubclass(exc_type, KeyboardInterrupt):
            self.stop(status="FAILED", error="Cancelled (Ctrl+C)")
        else:
            self.stop(status="FAILED", error=str(exc) or exc_type.__name__)

    def _run_loop(self) -> None:
        while not self._stop_event.wait(self._interval):
            self._draw_tty_frame(advance=True)

    def _hide_cursor(self) -> None:
        if not self._cursor_hidden:
            self._stream.write(_HIDE_CURSOR)
            self._stream.flush()
            self._cursor_hidden = True

    def _restore_cursor(self) -> None:
        if self._cursor_hidden:
            try:
                self._stream.write(_SHOW_CURSOR)
                self._stream.flush()
            except OSError:
                pass
            self._cursor_hidden = False

    def _draw_tty_frame(self, *, advance: bool) -> None:
        with self._lock:
            lines = render_frame(
                progress=self._progress,
                status=self._status,
                frame_index=self._frame_index,
                label=self.label,
                error=self._error,
            )
            if advance:
                self._frame_index += 1
            prev_lines = self._drawn_lines

        # Clamp visual width cleanly if terminal is narrower than FRAME_WIDTH.
        cols = shutil.get_terminal_size(fallback=(80, 24)).columns
        rendered = [_to_ascii(line)[:cols] for line in lines] if cols < FRAME_WIDTH else lines

        chunks: list[str] = []
        if prev_lines > 0:
            chunks.append(f"\x1b[{prev_lines}A")
        for line in rendered:
            chunks.append(f"{_CLEAR_LINE}{line}\n")

        try:
            self._stream.write("".join(chunks))
            self._stream.flush()
        except OSError:
            return

        with self._lock:
            self._drawn_lines = len(rendered)

    def _emit_plain(
        self,
        status: str,
        progress: float | None,
        error: str | None,
        *,
        force: bool = False,
    ) -> None:
        bucket = int(progress * 10) if progress is not None else None
        status_changed = status != self._last_plain_status
        pct_changed = bucket is not None and bucket != self._last_plain_pct_bucket and (bucket % 2 == 0 or bucket == 10)
        if not force and not status_changed and not pct_changed:
            return
        self._last_plain_status = status
        if bucket is not None:
            self._last_plain_pct_bucket = bucket

        if status.upper() == "FAILED" and error:
            line = f"FAILED: {_to_ascii(error)}"
        elif progress is not None:
            line = f"{_to_ascii(status)} ({int(round(progress * 100))}%)"
        else:
            line = _to_ascii(status)
        try:
            self._stream.write(f"{line}\n")
            self._stream.flush()
        except OSError:
            pass


def run_demo(*, duration_s: float = 6.0, fail: bool = False, stream: TextIO | None = None) -> int:
    """Play the cassette animation without real audio."""
    display = CassetteDisplay(stream=stream)
    try:
        display.start(status="TRANSCRIBING")
        # Brief indeterminate warm-up (spinning reels, no percentage).
        time.sleep(0.8)
        steps = 40
        step_sleep = max(0.02, duration_s / steps)
        for i in range(steps + 1):
            frac = i / steps
            if fail and frac >= 0.65:
                display.stop(status="FAILED", error="Demo simulated error")
                return 1
            display.update(progress=frac, status="TRANSCRIBING")
            time.sleep(step_sleep)
        display.update(progress=1.0, status="WRITING MINUTES")
        time.sleep(1.2)
        display.stop(status="COMPLETE")
        return 0
    except KeyboardInterrupt:
        display.stop(status="FAILED", error="Cancelled (Ctrl+C)")
        return 130


if __name__ == "__main__":
    raise SystemExit(run_demo(fail="--fail" in sys.argv[1:]))
