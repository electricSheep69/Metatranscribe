"""End-to-end hardened transcription pipeline orchestrator."""

from __future__ import annotations

import tempfile
import time
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

from metatranscribe.audio import extract_wav, probe_media
from metatranscribe.cache import ChunkCache, compute_job_key
from metatranscribe.cassette import CassetteDisplay
from metatranscribe.chunking import detect_silences, plan_chunks, slice_wav_chunks
from metatranscribe.config import Config
from metatranscribe.engine import MLXWhisperEngine, TranscribeOptions, TranscriptionEngine
from metatranscribe.formats import write_transcript
from metatranscribe.language import resolve_language
from metatranscribe.macos import (
    ensure_homebrew_path,
    move_to_trash,
    notify,
    reveal_in_finder,
    transcription_lock,
)
from metatranscribe.models import (
    AudioChunk,
    PipelineResult,
    QualityReport,
    Segment,
    Transcript,
    TranscriptMetadata,
)
from metatranscribe.postprocess import postprocess_segments, shift_segments
from metatranscribe.vad import (
    TimelineSegment,
    compact_wav_to_speech,
    filter_silences_min_duration,
    invert_silences_to_speech,
    remap_segments,
)

ProgressCallback = Callable[[str], None]


def run_pipeline(
    source: Path,
    cfg: Config,
    *,
    engine: TranscriptionEngine | None = None,
    dry_run: bool = False,
    clear_cache: bool = False,
    on_progress: ProgressCallback | None = None,
    display: CassetteDisplay | None = None,
    lock_path: Path | None = None,
    trash_dir: Path | None = None,
    cache_root: Path | None = None,
    use_lock: bool = True,
) -> PipelineResult:
    """Run the full local transcription pipeline on one media file."""
    ensure_homebrew_path()
    source_path = source.expanduser().resolve()
    if not source_path.is_file():
        raise FileNotFoundError(f"Media file not found: {source_path}")

    # Suppress raw line prints on TTY while cassette owns the terminal rows.
    raw_emit = on_progress or (lambda _msg: None)
    emit = (lambda _msg: None) if (display is not None and display.is_tty) else raw_emit
    resolved_lang = resolve_language(
        cfg.language,
        cfg.preset,
        condition_on_previous_text=cfg.condition_on_previous_text,
        initial_prompt=cfg.initial_prompt,
        base_filter=cfg.filtering,
    )
    for warning in resolved_lang.warnings:
        emit(f"Warning: {warning}")

    if dry_run:
        info = probe_media(source_path)
        boundaries = plan_chunks(info.duration_s, cfg.chunking)
        meta = TranscriptMetadata(
            source_file=source_path.name,
            model=cfg.model,
            language=resolved_lang.display_language,
            preset=resolved_lang.preset,
            task=cfg.task,
            duration_s=info.duration_s,
            chunks=len(boundaries),
            preprocessed=cfg.audio.preprocess,
            filtered=resolved_lang.filter_overrides.enabled,
            initial_prompt=resolved_lang.initial_prompt,
        )
        transcript = Transcript(segments=[], metadata=meta, report=QualityReport())
        emit(
            f"Dry run: {source_path.name} ({info.duration_s:.1f}s) -> "
            f"{len(boundaries)} chunk(s), model={cfg.model}, "
            f"lang={resolved_lang.display_language}, formats={','.join(cfg.formats)}, "
            f"vad={'on' if cfg.vad.enabled else 'off'}, "
            f"resume={'on' if cfg.resume else 'off'}"
        )
        return PipelineResult(source=source_path, transcript=transcript, written_files=[], dry_run=True)

    active_engine = engine or MLXWhisperEngine()
    started = time.monotonic()

    def _job_params() -> dict[str, object]:
        return {
            "model": cfg.model,
            "language": resolved_lang.whisper_language,
            "preset": resolved_lang.preset,
            "task": cfg.task,
            "condition_on_previous_text": resolved_lang.condition_on_previous_text,
            "initial_prompt": resolved_lang.initial_prompt,
            "no_speech_threshold": resolved_lang.filter_overrides.no_speech_prob_threshold,
            "compression_ratio_threshold": resolved_lang.filter_overrides.compression_ratio_threshold,
            "logprob_threshold": resolved_lang.filter_overrides.avg_logprob_threshold,
            "audio": {
                "preprocess": cfg.audio.preprocess,
                "sample_rate": cfg.audio.sample_rate,
                "highpass_hz": cfg.audio.highpass_hz,
                "loudnorm": cfg.audio.loudnorm,
            },
            "vad": {
                "enabled": cfg.vad.enabled,
                "noise_db": cfg.vad.noise_db,
                "min_silence_s": cfg.vad.min_silence_s,
                "pad_s": cfg.vad.pad_s,
                "min_saved_s": cfg.vad.min_saved_s,
            },
            "chunking": {
                "enabled": cfg.chunking.enabled,
                "max_duration_s": cfg.chunking.max_duration_s,
                "search_window_s": cfg.chunking.search_window_s,
                "silence_noise_db": cfg.chunking.silence_noise_db,
                "silence_min_duration_s": cfg.chunking.silence_min_duration_s,
            },
        }

    def _execute() -> PipelineResult:
        info = probe_media(source_path)
        emit(f"Source: {source_path.name} ({info.duration_s:.1f}s)")

        cache: ChunkCache | None = None
        if cfg.resume or clear_cache:
            key = compute_job_key(source_path, _job_params())
            cache = ChunkCache(key, root=cache_root)
            if clear_cache:
                cache.clear()
                if not cfg.resume:
                    cache = None

        raw_segments: list[Segment] = []
        timeline: list[TimelineSegment] = []
        vad_trimmed_s = 0.0
        resumed_chunks = 0
        chunk_count = 0
        all_silent = False

        with tempfile.TemporaryDirectory(prefix="metatranscribe-") as tmp_root:
            tmp_dir = Path(tmp_root)
            if cfg.audio.preprocess:
                emit("Preprocessing audio (16 kHz mono WAV)...")
                working_wav = extract_wav(source_path, tmp_dir / "audio.wav", cfg.audio)
            else:
                working_wav = source_path

            is_wav = working_wav.suffix.lower() == ".wav"
            shared_silences: list[tuple[float, float]] | None = None
            need_vad = cfg.vad.enabled and is_wav
            need_chunk_silences = (
                cfg.chunking.enabled and is_wav and info.duration_s > cfg.chunking.max_duration_s
            )

            # Reuse a single ffmpeg silencedetect pass when VAD and chunking share noise_db.
            if need_vad and need_chunk_silences and cfg.vad.noise_db == cfg.chunking.silence_noise_db:
                emit("Detecting speech/silence intervals...")
                probe_cfg = replace(
                    cfg.chunking,
                    silence_noise_db=cfg.vad.noise_db,
                    silence_min_duration_s=min(cfg.vad.min_silence_s, cfg.chunking.silence_min_duration_s),
                )
                shared_silences = detect_silences(
                    working_wav, probe_cfg, total_duration_s=info.duration_s
                )

            working_duration_s = info.duration_s
            chunk_silences: list[tuple[float, float]] | None = None

            if need_vad:
                if shared_silences is not None:
                    vad_silences = filter_silences_min_duration(shared_silences, cfg.vad.min_silence_s)
                else:
                    emit("Detecting long dead-air stretches (VAD)...")
                    vad_cfg = replace(
                        cfg.chunking,
                        silence_noise_db=cfg.vad.noise_db,
                        silence_min_duration_s=cfg.vad.min_silence_s,
                    )
                    vad_silences = detect_silences(
                        working_wav, vad_cfg, total_duration_s=info.duration_s
                    )
                speech_spans = invert_silences_to_speech(
                    info.duration_s,
                    vad_silences,
                    pad_s=cfg.vad.pad_s,
                )
                if not speech_spans:
                    all_silent = True
                    vad_trimmed_s = info.duration_s
                    emit("Audio appears silent — skipping Whisper.")
                else:
                    kept_s = sum(e - s for s, e in speech_spans)
                    saved_s = max(0.0, info.duration_s - kept_s)
                    if saved_s >= cfg.vad.min_saved_s:
                        trimmed_wav = tmp_dir / "audio-vad.wav"
                        timeline = compact_wav_to_speech(working_wav, speech_spans, trimmed_wav)
                        working_wav = trimmed_wav
                        working_duration_s = timeline[-1].trimmed_end_s if timeline else kept_s
                        vad_trimmed_s = max(0.0, info.duration_s - working_duration_s)
                        emit(
                            f"VAD trimmed {vad_trimmed_s:.1f}s of dead air "
                            f"({info.duration_s:.1f}s -> {working_duration_s:.1f}s)."
                        )
                        # After compacting, silence positions shifted, so re-detect only if still chunking.
                        shared_silences = None

            if not all_silent:
                if cfg.chunking.enabled and is_wav and working_duration_s > cfg.chunking.max_duration_s:
                    if shared_silences is not None:
                        chunk_silences = filter_silences_min_duration(
                            shared_silences, cfg.chunking.silence_min_duration_s
                        )
                    else:
                        emit("Detecting speech pauses for chunking...")
                        chunk_silences = detect_silences(
                            working_wav, cfg.chunking, total_duration_s=working_duration_s
                        )
                    boundaries = plan_chunks(
                        working_duration_s, cfg.chunking, silences=chunk_silences
                    )
                    chunks = slice_wav_chunks(working_wav, boundaries, tmp_dir / "chunks")
                else:
                    boundaries = [(0.0, working_duration_s)]
                    chunks = [
                        AudioChunk(
                            index=0, start_s=0.0, end_s=working_duration_s, path=working_wav
                        )
                    ]

                chunk_count = len(chunks)
                if cache is not None:
                    reused = cache.prepare(boundaries)
                    if reused:
                        emit("Resume cache matched — reusing any completed chunks.")

                options = TranscribeOptions(
                    model=cfg.model,
                    language=resolved_lang.whisper_language,
                    task=cfg.task,
                    condition_on_previous_text=resolved_lang.condition_on_previous_text,
                    initial_prompt=resolved_lang.initial_prompt,
                    no_speech_threshold=resolved_lang.filter_overrides.no_speech_prob_threshold,
                    compression_ratio_threshold=resolved_lang.filter_overrides.compression_ratio_threshold,
                    logprob_threshold=resolved_lang.filter_overrides.avg_logprob_threshold,
                    verbose=False if (display is not None and display.is_tty) else cfg.verbose,
                    offline=cfg.offline,
                )

                total_dur = max(working_duration_s, 1e-6)
                for chunk in chunks:
                    cached_segs = cache.load_chunk(chunk.index) if cache is not None else None
                    if cached_segs is not None:
                        resumed_chunks += 1
                        emit(
                            f"Resumed chunk {chunk.index + 1}/{len(chunks)} from cache "
                            f"({len(cached_segs)} segments)"
                        )
                        if display is not None:
                            display.update(progress=chunk.end_s / total_dur, status="TRANSCRIBING")
                        raw_segments.extend(cached_segs)
                        continue

                    if len(chunks) > 1:
                        emit(
                            f"Transcribing chunk {chunk.index + 1}/{len(chunks)} "
                            f"({chunk.start_s:.0f}s–{chunk.end_s:.0f}s)..."
                        )
                    else:
                        emit(
                            f"Transcribing with {cfg.model} "
                            f"(language={resolved_lang.display_language})..."
                        )
                    try:
                        if display is not None:
                            c_start = chunk.start_s
                            c_dur = chunk.duration_s

                            def _on_frame(
                                frac: float,
                                _s: float = c_start,
                                _d: float = c_dur,
                            ) -> None:
                                display.update(
                                    progress=(_s + _d * frac) / total_dur,
                                    status="TRANSCRIBING",
                                )

                            try:
                                chunk_segs = active_engine.transcribe(
                                    chunk.path, options, on_progress=_on_frame
                                )
                            except TypeError:
                                chunk_segs = active_engine.transcribe(chunk.path, options)
                        else:
                            chunk_segs = active_engine.transcribe(chunk.path, options)
                    except Exception:
                        if cache is not None and chunk.index > 0:
                            emit(
                                f"Interrupted on chunk {chunk.index + 1}/{len(chunks)}. "
                                f"Completed chunks are cached at {cache.job_dir} — re-run to resume."
                            )
                        raise
                    if display is not None:
                        display.update(progress=chunk.end_s / total_dur, status="TRANSCRIBING")
                    shifted = shift_segments(chunk_segs, chunk.start_s, chunk_index=chunk.index)
                    if cache is not None:
                        cache.save_chunk(chunk.index, shifted)
                    raw_segments.extend(shifted)

        if timeline:
            raw_segments = remap_segments(raw_segments, timeline)

        cleaned_segments, report = postprocess_segments(raw_segments, resolved_lang.filter_overrides)
        if all_silent:
            report.warnings.append("No speech detected after VAD silence trimming.")

        elapsed_s = time.monotonic() - started
        metadata = TranscriptMetadata(
            source_file=source_path.name,
            model=cfg.model,
            language=resolved_lang.display_language,
            preset=resolved_lang.preset,
            task=cfg.task,
            duration_s=info.duration_s,
            chunks=chunk_count,
            preprocessed=cfg.audio.preprocess,
            filtered=resolved_lang.filter_overrides.enabled,
            initial_prompt=resolved_lang.initial_prompt,
            elapsed_s=elapsed_s,
            vad_trimmed_s=vad_trimmed_s,
            resumed_chunks=resumed_chunks,
        )
        transcript = Transcript(segments=cleaned_segments, metadata=metadata, report=report)

        written = write_transcript(
            transcript,
            cfg.output_dir,
            source_path.stem,
            cfg.formats,
            overwrite=cfg.overwrite,
        )

        # Clean up resume cache only after final outputs are safely persisted.
        if cache is not None:
            cache.clear()

        trashed_to: Path | None = None
        if cfg.trash_source:
            trashed_to = move_to_trash(source_path, trash_dir=trash_dir)
            emit(f"Moved source recording to Trash: {trashed_to}")

        if cfg.notify:
            notify(f"Transcript ready: {source_path.name}")

        if cfg.reveal and written:
            reveal_in_finder(written[0])

        return PipelineResult(
            source=source_path,
            transcript=transcript,
            written_files=written,
            trashed_to=trashed_to,
        )

    def _run_with_optional_lock() -> PipelineResult:
        if use_lock:
            with transcription_lock(path=lock_path):
                return _execute()
        return _execute()

    if display is None:
        return _run_with_optional_lock()

    display.start(status="TRANSCRIBING")
    try:
        result = _run_with_optional_lock()
    except KeyboardInterrupt:
        display.stop(status="FAILED", error="Cancelled (Ctrl+C)")
        raise
    except Exception as exc:
        display.stop(status="FAILED", error=str(exc) or type(exc).__name__)
        raise
    display.stop(status="COMPLETE")
    return result
