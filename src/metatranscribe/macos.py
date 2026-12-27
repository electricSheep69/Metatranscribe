"""macOS helpers: collision-safe Trash, notifications, locking, and tool PATH lookup."""

from __future__ import annotations

import fcntl
import os
import shutil
import subprocess
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from datetime import datetime
from pathlib import Path

from metatranscribe.config import lock_file_path

HOMEBREW_PATHS = ("/opt/homebrew/bin", "/usr/local/bin")


class LockError(RuntimeError):
    """Raised when another transcription holds the exclusive lock."""


def ensure_homebrew_path() -> None:
    """Ensure Homebrew bin directories are on PATH (launchd/Shortcuts omit them)."""
    current = os.environ.get("PATH", "")
    parts = [p for p in current.split(os.pathsep) if p]
    additions = [p for p in HOMEBREW_PATHS if p not in parts and Path(p).is_dir()]
    if additions:
        os.environ["PATH"] = os.pathsep.join((*additions, *parts))


def find_binary(name: str) -> str | None:
    """Locate a binary on PATH or inside standard Homebrew directories."""
    ensure_homebrew_path()
    return shutil.which(name)


def move_to_trash(source: Path, trash_dir: Path | None = None) -> Path:
    """Move a file to macOS Trash without overwriting an existing entry."""
    if not source.exists():
        raise FileNotFoundError(f"Cannot move missing file to Trash: {source}")
    target_dir = trash_dir or (Path.home() / ".Trash")
    target_dir.mkdir(parents=True, exist_ok=True)
    candidate = target_dir / source.name
    if candidate.exists():
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        candidate = target_dir / f"{source.stem}-{stamp}{source.suffix}"
        counter = 2
        while candidate.exists():
            candidate = target_dir / f"{source.stem}-{stamp}-{counter}{source.suffix}"
            counter += 1
    shutil.move(str(source), str(candidate))
    return candidate


def _escape_applescript(text: str) -> str:
    return text.replace("\\", "\\\\").replace('"', '\\"')


def notify(message: str, title: str = "Metatranscribe") -> bool:
    """Send a best-effort macOS notification via osascript."""
    osascript = shutil.which("osascript")
    if not osascript:
        return False
    script = f'display notification "{_escape_applescript(message)}" with title "{_escape_applescript(title)}"'
    try:
        subprocess.run(
            [osascript, "-e", script],
            check=False,
            capture_output=True,
            text=True,
            timeout=5,
        )
        return True
    except (OSError, subprocess.SubprocessError):
        return False


def reveal_in_finder(path: Path) -> bool:
    """Reveal a file in macOS Finder via `open -R`."""
    opener = shutil.which("open")
    if not opener or not path.exists():
        return False
    try:
        proc = subprocess.run(
            [opener, "-R", str(path)],
            check=False,
            capture_output=True,
            text=True,
            timeout=5,
        )
        return proc.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


@contextmanager
def transcription_lock(path: Path | None = None, *, blocking: bool = True) -> Iterator[Path]:
    """Serialize MLX Whisper runs with an advisory flock lock."""
    target = path or lock_file_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("a+", encoding="utf-8") as handle:
        flags = fcntl.LOCK_EX if blocking else (fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            fcntl.flock(handle.fileno(), flags)
        except BlockingIOError as exc:
            raise LockError(f"Another transcription is already running (lock: {target}).") from exc
        handle.seek(0)
        handle.truncate()
        handle.write(f"{os.getpid()}\n")
        handle.flush()
        try:
            yield target
        finally:
            with suppress(OSError):
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
