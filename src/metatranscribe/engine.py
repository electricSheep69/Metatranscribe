"""Transcription engine protocol and MLX Whisper implementation."""

from __future__ import annotations

import os
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from metatranscribe.models import Segment

FrameProgressCallback = Callable[[float], None]


class EngineError(RuntimeError):
    """Raised when the transcription backend fails or is unavailable."""


def resolve_cached_hf_snapshot(model: str, *, cache_root: Path | None = None) -> Path | None:
    """Resolve a local path or cached Hugging Face snapshot directory without network access."""
    direct = Path(model).expanduser()
    if direct.exists():
        return direct
    if "/" not in model:
        return None
    hub = cache_root or (Path(os.environ.get("HF_HOME", Path.home() / ".cache" / "huggingface")) / "hub")
    repo_dir = hub / f"models--{model.replace('/', '--')}"
    snapshots_dir = repo_dir / "snapshots"
    if not snapshots_dir.is_dir():
        return None
    refs_main = repo_dir / "refs" / "main"
    if refs_main.is_file():
        rev = refs_main.read_text(encoding="utf-8").strip()
        candidate = snapshots_dir / rev
        if candidate.is_dir():
            return candidate
    snapshots = sorted((p for p in snapshots_dir.iterdir() if p.is_dir()), reverse=True)
    return snapshots[0] if snapshots else None


@contextmanager
def _hf_offline_env(enabled: bool) -> Iterator[None]:
    if not enabled:
        yield
        return
    prev = os.environ.get("HF_HUB_OFFLINE")
    os.environ["HF_HUB_OFFLINE"] = "1"
    try:
        yield
    finally:
        if prev is None:
            os.environ.pop("HF_HUB_OFFLINE", None)
        else:
            os.environ["HF_HUB_OFFLINE"] = prev


@dataclass(frozen=True)
class TranscribeOptions:
    """Backend-agnostic transcription parameters for one audio file/chunk."""

    model: str
    language: str | None
    task: str = "transcribe"
    condition_on_previous_text: bool = False
    initial_prompt: str | None = None
    no_speech_threshold: float | None = None
    compression_ratio_threshold: float | None = None
    logprob_threshold: float | None = None
    verbose: bool = False
    offline: bool = False


@contextmanager
def _capture_tqdm_progress(on_progress: FrameProgressCallback | None) -> Iterator[None]:
    """Intercept mlx_whisper's internal tqdm frame progress bar without modifying it."""
    if on_progress is None:
        yield
        return
    try:
        import tqdm  # type: ignore[import-not-found]
    except ImportError:
        yield
        return

    original_tqdm = tqdm.tqdm

    class _ProgressProxy:
        def __init__(self, *args: Any, total: float | None = None, **kwargs: Any) -> None:
            self.total = float(total) if total else 0.0
            self.n = 0.0

        def __enter__(self) -> _ProgressProxy:
            return self

        def __exit__(self, *_: object) -> None:
            return None

        def update(self, n: float = 1) -> None:
            self.n += float(n)
            if self.total > 0:
                on_progress(max(0.0, min(1.0, self.n / self.total)))

    tqdm.tqdm = _ProgressProxy
    try:
        yield
    finally:
        tqdm.tqdm = original_tqdm


class TranscriptionEngine(Protocol):
    """Protocol implemented by MLX Whisper and test fakes."""

    def transcribe(
        self,
        audio_path: Path,
        options: TranscribeOptions,
        *,
        on_progress: FrameProgressCallback | None = None,
    ) -> list[Segment]:
        ...


def parse_whisper_segments(result: dict[str, Any], *, chunk_index: int = 0) -> list[Segment]:
    """Convert raw mlx_whisper result dict into Segment dataclasses."""
    raw_segments = result.get("segments")
    segments: list[Segment] = []
    if isinstance(raw_segments, list) and raw_segments:
        for item in raw_segments:
            if not isinstance(item, dict):
                continue
            start = float(item.get("start", 0.0) or 0.0)
            end = float(item.get("end", start) or start)
            text = str(item.get("text", "") or "")
            no_speech = item.get("no_speech_prob")
            avg_logprob = item.get("avg_logprob")
            compression = item.get("compression_ratio")
            segments.append(
                Segment(
                    start=start,
                    end=end,
                    text=text,
                    no_speech_prob=float(no_speech) if no_speech is not None else None,
                    avg_logprob=float(avg_logprob) if avg_logprob is not None else None,
                    compression_ratio=float(compression) if compression is not None else None,
                    chunk_index=chunk_index,
                )
            )
    elif result.get("text"):
        segments.append(Segment(start=0.0, end=0.0, text=str(result["text"]), chunk_index=chunk_index))
    return segments


class MLXWhisperEngine:
    """Thin adapter around mlx_whisper.transcribe (lazy-imported)."""

    def transcribe(
        self,
        audio_path: Path,
        options: TranscribeOptions,
        *,
        on_progress: FrameProgressCallback | None = None,
    ) -> list[Segment]:
        try:
            import mlx_whisper  # type: ignore[import-not-found]
        except ImportError as exc:
            raise EngineError(
                "mlx-whisper is not installed. Run `uv sync` on an Apple Silicon Mac."
            ) from exc

        model_ref = options.model
        if options.offline:
            snapshot = resolve_cached_hf_snapshot(options.model)
            if snapshot is None:
                raise EngineError(
                    f"Offline mode enabled, but model {options.model!r} is not cached locally."
                )
            model_ref = str(snapshot)

        kwargs: dict[str, Any] = {
            "path_or_hf_repo": model_ref,
            "task": options.task,
            "condition_on_previous_text": options.condition_on_previous_text,
            "verbose": options.verbose,
        }
        if options.language is not None:
            kwargs["language"] = options.language
        if options.initial_prompt:
            kwargs["initial_prompt"] = options.initial_prompt
        if options.no_speech_threshold is not None:
            kwargs["no_speech_threshold"] = options.no_speech_threshold
        if options.compression_ratio_threshold is not None:
            kwargs["compression_ratio_threshold"] = options.compression_ratio_threshold
        if options.logprob_threshold is not None:
            kwargs["logprob_threshold"] = options.logprob_threshold

        try:
            with _hf_offline_env(options.offline), _capture_tqdm_progress(on_progress):
                result = mlx_whisper.transcribe(str(audio_path), **kwargs)
        except Exception as exc:
            raise EngineError(f"mlx-whisper failed on {audio_path}: {exc}") from exc

        return parse_whisper_segments(result)
