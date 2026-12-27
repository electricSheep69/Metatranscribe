"""Reliable watchdog folder watcher with settle polling and SQLite deduplication."""

from __future__ import annotations

import queue
import threading
import time
from collections.abc import Callable
from pathlib import Path

from metatranscribe.config import SUPPORTED_MEDIA_EXTENSIONS, Config, WatchConfig
from metatranscribe.engine import TranscriptionEngine
from metatranscribe.macos import notify
from metatranscribe.pipeline import run_pipeline
from metatranscribe.state import StateStore

ProgressCallback = Callable[[str], None]


def is_supported_media(path: Path) -> bool:
    """Return True for non-hidden files with a supported media extension."""
    return not path.name.startswith(".") and path.suffix.lower() in SUPPORTED_MEDIA_EXTENSIONS


def wait_for_file_stable(
    path: Path,
    cfg: WatchConfig,
    *,
    stop_event: threading.Event | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
    clock_fn: Callable[[], float] = time.monotonic,
) -> tuple[int, int] | None:
    """Wait until file size and mtime stop changing for settle_seconds.

    Returns (size, mtime_ns) once stable, or None if the file vanished, timed out,
    or stop_event was set.
    """
    deadline = clock_fn() + cfg.max_wait_seconds
    last_sig: tuple[int, int] | None = None
    stable_since: float | None = None

    while clock_fn() <= deadline:
        if stop_event and stop_event.is_set():
            return None
        try:
            stat = path.stat()
        except FileNotFoundError:
            return None
        sig = (stat.st_size, stat.st_mtime_ns)
        now = clock_fn()
        if sig[0] > 0 and sig == last_sig:
            if stable_since is None:
                stable_since = now
            if now - stable_since >= cfg.settle_seconds:
                return sig
        else:
            last_sig = sig
            stable_since = now if sig[0] > 0 else None
        sleep_fn(cfg.poll_interval_seconds)

    return None


def process_file(
    path: Path,
    cfg: Config,
    store: StateStore,
    *,
    engine: TranscriptionEngine | None = None,
    retry_failed: bool = False,
    stop_event: threading.Event | None = None,
    on_progress: ProgressCallback | None = None,
    wait_fn: Callable[[Path, WatchConfig], tuple[int, int] | None] | None = None,
) -> bool:
    """Settle, deduplicate, and transcribe a single queued file.

    Returns True if a transcription ran and succeeded.
    """
    emit = on_progress or (lambda _msg: None)
    if not is_supported_media(path):
        return False

    waiter = wait_fn or (lambda p, w: wait_for_file_stable(p, w, stop_event=stop_event))
    sig = waiter(path, cfg.watch)
    if sig is None:
        emit(f"Skipped (removed or never stabilized): {path.name}")
        return False

    size, mtime_ns = sig
    if not store.should_process(path, size=size, mtime_ns=mtime_ns, retry_failed=retry_failed):
        emit(f"Already processed: {path.name}")
        return False

    emit(f"Processing: {path.name}")
    try:
        result = run_pipeline(path, cfg, engine=engine, on_progress=emit)
    except Exception as exc:
        store.mark_failed(path, size=size, mtime_ns=mtime_ns, error=str(exc))
        emit(f"Failed: {path.name} — {exc}")
        if cfg.notify:
            notify(f"Transcription failed: {path.name}")
        return False

    store.mark_done(path, size=size, mtime_ns=mtime_ns, outputs=result.written_files)
    emit(f"Done: {path.name} -> {', '.join(p.name for p in result.written_files)}")
    if not cfg.notify:
        # Watch mode notifies on completion by default even if notify=false in CLI config.
        notify(f"Transcript ready: {path.name}")
    return True


def watch_directory(
    watch_dir: Path,
    cfg: Config,
    *,
    db_path: Path | None = None,
    retry_failed: bool = False,
    scan_existing: bool = False,
    engine: TranscriptionEngine | None = None,
    on_progress: ProgressCallback | None = None,
    stop_event: threading.Event | None = None,
) -> None:
    """Watch watch_dir for newly created or moved recordings and transcribe sequentially."""
    from watchdog.events import FileSystemEvent, FileSystemEventHandler
    from watchdog.observers import Observer

    emit = on_progress or (lambda _msg: None)
    target = watch_dir.expanduser().resolve()
    if not target.is_dir():
        raise FileNotFoundError(f"Watch folder does not exist: {target}")

    stop = stop_event or threading.Event()
    work_queue: queue.Queue[Path] = queue.Queue()

    class _Handler(FileSystemEventHandler):
        def on_created(self, event: FileSystemEvent) -> None:
            if not event.is_directory:
                candidate = Path(str(event.src_path))
                if is_supported_media(candidate):
                    work_queue.put(candidate)

        def on_moved(self, event: FileSystemEvent) -> None:
            if not event.is_directory and hasattr(event, "dest_path"):
                candidate = Path(str(event.dest_path))
                if is_supported_media(candidate):
                    work_queue.put(candidate)

    observer = Observer()
    observer.schedule(_Handler(), str(target), recursive=False)
    observer.start()
    emit(f"Watching {target} -> {cfg.output_dir} (Ctrl-C to stop)")

    try:
        with StateStore(db_path) as store:
            if scan_existing:
                for entry in sorted(target.iterdir()):
                    if entry.is_file() and is_supported_media(entry):
                        work_queue.put(entry)

            while not stop.is_set():
                try:
                    item = work_queue.get(timeout=0.5)
                except queue.Empty:
                    continue
                process_file(
                    item,
                    cfg,
                    store,
                    engine=engine,
                    retry_failed=retry_failed,
                    stop_event=stop,
                    on_progress=emit,
                )
    except KeyboardInterrupt:
        emit("Stopping watcher...")
    finally:
        stop.set()
        observer.stop()
        observer.join(timeout=5)
