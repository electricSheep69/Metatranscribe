"""Command-line interface for Metatranscribe."""

from __future__ import annotations

import argparse
import importlib.util
import json
import platform
import sys
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path

from metatranscribe import __version__
from metatranscribe.cassette import CassetteDisplay, run_demo
from metatranscribe.config import (
    Config,
    ConfigError,
    config_path,
    config_to_dict,
    load_config,
    parse_formats,
    state_db_path,
    write_default_config,
)
from metatranscribe.formats import (
    atomic_write_text,
    format_report_text,
    read_transcript,
    render_format,
)
from metatranscribe.macos import find_binary
from metatranscribe.pipeline import run_pipeline
from metatranscribe.watch import watch_directory


def _apply_overrides(cfg: Config, args: argparse.Namespace) -> Config:
    updated = cfg
    if getattr(args, "model", None):
        updated = replace(updated, model=args.model)
    if getattr(args, "language", None):
        updated = replace(updated, language=args.language.lower())
    if getattr(args, "preset", None) is not None:
        raw = args.preset.strip().lower()
        updated = replace(updated, preset=None if raw == "none" else raw)
    if getattr(args, "task", None):
        updated = replace(updated, task=args.task)
    if getattr(args, "format", None):
        updated = replace(updated, formats=parse_formats(args.format))
    if getattr(args, "output_dir", None):
        updated = replace(updated, output_dir=Path(args.output_dir).expanduser())
    if getattr(args, "initial_prompt", None) is not None:
        updated = replace(updated, initial_prompt=args.initial_prompt or None)
    if getattr(args, "overwrite", False):
        updated = replace(updated, overwrite=True)
    if getattr(args, "trash_source", False):
        updated = replace(updated, trash_source=True)
    if getattr(args, "notify", False):
        updated = replace(updated, notify=True)
    if getattr(args, "reveal", False):
        updated = replace(updated, reveal=True)
    if getattr(args, "verbose", False):
        updated = replace(updated, verbose=True)
    if getattr(args, "offline", None) is not None:
        updated = replace(updated, offline=args.offline)
    if getattr(args, "resume", None) is not None:
        updated = replace(updated, resume=args.resume)
    if getattr(args, "vad", None) is not None:
        updated = replace(updated, vad=replace(updated.vad, enabled=args.vad))
    if getattr(args, "loudnorm", None) is not None:
        updated = replace(updated, audio=replace(updated.audio, loudnorm=args.loudnorm))
    if getattr(args, "chunk", None) is not None:
        updated = replace(updated, chunking=replace(updated.chunking, enabled=args.chunk))
    if getattr(args, "preprocess", None) is not None:
        updated = replace(updated, audio=replace(updated.audio, preprocess=args.preprocess))
    if getattr(args, "filter", None) is not None:
        updated = replace(updated, filtering=replace(updated.filtering, enabled=args.filter))
    return updated


def _cmd_transcribe(args: argparse.Namespace) -> int:
    cfg = _apply_overrides(load_config(args.config), args)
    use_cassette = (
        not args.dry_run
        and (args.cassette if args.cassette is not None else sys.stdout.isatty())
    )
    display = CassetteDisplay(label="METATRANSCRIBE 90") if use_cassette else None
    result = run_pipeline(
        Path(args.file),
        cfg,
        dry_run=args.dry_run,
        clear_cache=args.clear_cache,
        on_progress=print,
        display=display,
    )
    if args.dry_run:
        return 0
    for path in result.written_files:
        print(f"Wrote: {path}")
    if args.report:
        print("")
        print(format_report_text(result.transcript.report))
    return 0


def _cmd_demo(args: argparse.Namespace) -> int:
    return run_demo(duration_s=args.duration, fail=args.fail)


def _cmd_watch(args: argparse.Namespace) -> int:
    cfg = _apply_overrides(load_config(args.config), args)
    target = Path(args.dir).expanduser() if args.dir else cfg.watch_dir
    watch_directory(
        target,
        cfg,
        retry_failed=args.retry_failed,
        scan_existing=args.scan_existing,
        on_progress=print,
    )
    return 0


def _cmd_convert(args: argparse.Namespace) -> int:
    transcript = read_transcript(Path(args.file).expanduser())
    rendered = render_format(transcript, args.to)
    if args.output:
        out_path = Path(args.output).expanduser()
        atomic_write_text(out_path, rendered)
        print(f"Wrote: {out_path}")
    else:
        sys.stdout.write(rendered)
    return 0


def _cmd_config(args: argparse.Namespace) -> int:
    if args.action == "path":
        print(config_path())
        return 0
    if args.action == "init":
        path, created = write_default_config(args.config, overwrite=args.force)
        if created:
            print(f"Created config: {path}")
        else:
            print(f"Config already exists: {path} (use --force to overwrite)")
        return 0
    if args.action == "show":
        cfg = load_config(args.config)
        print(json.dumps(config_to_dict(cfg), indent=2))
        return 0
    raise ConfigError(f"Unknown config action: {args.action}")


def _safe_exists(path: Path) -> tuple[bool | None, str]:
    try:
        return path.exists(), ""
    except PermissionError:
        return None, "permission denied (grant Full Disk Access if needed)"
    except OSError as exc:
        return None, str(exc)


def _cmd_doctor(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    checks: list[tuple[str, bool, str]] = []

    is_darwin = platform.system() == "Darwin"
    is_arm64 = platform.machine() == "arm64"
    checks.append(("platform", is_darwin and is_arm64, f"{platform.system()} {platform.machine()}"))
    checks.append(("python", sys.version_info >= (3, 11), platform.python_version()))

    for tool in ("ffmpeg", "ffprobe"):
        found = find_binary(tool)
        checks.append((tool, found is not None, found or "missing (brew install ffmpeg)"))

    has_mlx = importlib.util.find_spec("mlx_whisper") is not None
    checks.append(("mlx_whisper", has_mlx, "installed" if has_mlx else "missing (uv sync)"))

    has_watchdog = importlib.util.find_spec("watchdog") is not None
    checks.append(("watchdog", has_watchdog, "installed" if has_watchdog else "missing (uv sync)"))

    cfg_file = args.config or config_path()
    cfg_exists, cfg_err = _safe_exists(cfg_file)
    cfg_note = cfg_err or ("present" if cfg_exists else "using defaults")
    checks.append(("config", cfg_exists is not None, f"{cfg_file} ({cfg_note})"))
    checks.append(("state_db", True, str(state_db_path())))

    watch_exists, watch_err = _safe_exists(cfg.watch_dir)
    watch_note = f"{cfg.watch_dir} ({watch_err})" if watch_err else str(cfg.watch_dir)
    checks.append(("watch_dir", watch_exists is True, watch_note))

    out_exists, out_err = _safe_exists(cfg.output_dir)
    out_note = out_err or ("exists" if out_exists else "will be created")
    checks.append(("output_dir", out_exists is not None, f"{cfg.output_dir} ({out_note})"))

    hf_cache = Path.home() / ".cache" / "huggingface" / "hub"
    hf_exists, hf_err = _safe_exists(hf_cache)
    hf_detail = f"{hf_cache} ({hf_err})" if hf_err else (
        str(hf_cache) if hf_exists else "not populated yet (downloads on first run)"
    )
    checks.append(("hf_cache", True, hf_detail))

    failed = False
    for name, ok, detail in checks:
        tag = "OK  " if ok else "FAIL"
        if not ok:
            failed = True
        print(f"[{tag}] {name:<12} {detail}")
    return 1 if failed else 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="metatranscribe",
        description="Hardened local meeting transcription CLI for Apple Silicon Macs.",
    )
    parser.add_argument("--version", action="version", version=f"metatranscribe {__version__}")
    parser.add_argument("--config", type=Path, default=None, help="Path to config.toml")

    sub = parser.add_subparsers(dest="command", required=True)

    # transcribe
    p_tx = sub.add_parser("transcribe", help="Transcribe a single media file.")
    p_tx.add_argument("file", help="Path to audio or video file.")
    p_tx.add_argument("-l", "--language", help="Explicit ISO code (e.g. hi, en) or 'auto'.")
    p_tx.add_argument("--preset", help="Preset profile: hinglish, hi, en, or none.")
    p_tx.add_argument("--task", choices=("transcribe", "translate"), help="Whisper task.")
    p_tx.add_argument("-m", "--model", help="MLX Whisper Hugging Face repo or local path.")
    p_tx.add_argument("-f", "--format", help="Output format(s): srt,vtt,txt,tsv,json or all.")
    p_tx.add_argument("-o", "--output-dir", help="Directory to write transcript files.")
    p_tx.add_argument("--initial-prompt", help="Domain terms/names hint for Whisper.")
    p_tx.add_argument("--chunk", action=argparse.BooleanOptionalAction, default=None, help="Enable/disable pause-aware chunking.")
    p_tx.add_argument("--vad", action=argparse.BooleanOptionalAction, default=None, help="Enable/disable pre-Whisper dead-air silence trimming (VAD).")
    p_tx.add_argument("--resume", action=argparse.BooleanOptionalAction, default=None, help="Enable/disable crash-safe chunk resume caching.")
    p_tx.add_argument("--clear-cache", action="store_true", help="Discard any cached chunks for this file before starting.")
    p_tx.add_argument("--preprocess", action=argparse.BooleanOptionalAction, default=None, help="Enable/disable ffmpeg 16 kHz mono WAV normalization.")
    p_tx.add_argument("--loudnorm", action=argparse.BooleanOptionalAction, default=None, help="Enable/disable ffmpeg loudnorm filter during preprocessing.")
    p_tx.add_argument("--filter", action=argparse.BooleanOptionalAction, default=None, help="Enable/disable hallucination and repetition filtering.")
    p_tx.add_argument("--offline", action=argparse.BooleanOptionalAction, default=None, help="Strictly block Hugging Face Hub network checks (use cached snapshot only).")
    p_tx.add_argument("-v", "--verbose", action="store_true", help="Print live decoded segments from mlx-whisper (use with --no-cassette on a TTY).")
    p_tx.add_argument("--cassette", action=argparse.BooleanOptionalAction, default=None, help="Show/hide the animated ASCII cassette progress display.")
    p_tx.add_argument("--reveal", action="store_true", help="Reveal the generated transcript in Finder when done.")
    p_tx.add_argument("--report", action="store_true", help="Print post-processing quality report.")
    p_tx.add_argument("--overwrite", action="store_true", help="Overwrite existing output files.")
    p_tx.add_argument("--trash-source", action="store_true", help="Move source recording to Trash after success.")
    p_tx.add_argument("--notify", action="store_true", help="Send a macOS notification when done.")
    p_tx.add_argument("--dry-run", action="store_true", help="Probe file and show plan without transcribing.")
    p_tx.set_defaults(func=_cmd_transcribe)

    # watch
    p_watch = sub.add_parser("watch", help="Watch a folder and transcribe new recordings.")
    p_watch.add_argument("dir", nargs="?", help="Directory to watch (defaults to config watch_dir).")
    p_watch.add_argument("-l", "--language", help="Explicit ISO code override.")
    p_watch.add_argument("--preset", help="Preset profile override.")
    p_watch.add_argument("-m", "--model", help="MLX Whisper model override.")
    p_watch.add_argument("-f", "--format", help="Output format(s) override.")
    p_watch.add_argument("-o", "--output-dir", help="Output directory override.")
    p_watch.add_argument("--retry-failed", action="store_true", help="Retry previously failed files.")
    p_watch.add_argument("--scan-existing", action="store_true", help="Also enqueue existing unprocessed files on startup.")
    p_watch.set_defaults(func=_cmd_watch)

    # convert
    p_conv = sub.add_parser("convert", help="Convert an existing .srt, .vtt, or .json transcript.")
    p_conv.add_argument("file", help="Path to source transcript file.")
    p_conv.add_argument("--to", required=True, choices=("srt", "vtt", "txt", "tsv", "json"), help="Target format.")
    p_conv.add_argument("-o", "--output", help="Output file path (prints to stdout if omitted).")
    p_conv.set_defaults(func=_cmd_convert)

    # config
    p_cfg = sub.add_parser("config", help="Manage configuration file.")
    p_cfg.add_argument("action", choices=("init", "show", "path"), help="Config action.")
    p_cfg.add_argument("--force", action="store_true", help="Overwrite existing config on init.")
    p_cfg.set_defaults(func=_cmd_config)

    # doctor
    p_doc = sub.add_parser("doctor", help="Check system dependencies and configuration.")
    p_doc.set_defaults(func=_cmd_doctor)

    # demo
    p_demo = sub.add_parser("demo", help="Play the ASCII cassette animation without real audio.")
    p_demo.add_argument("--duration", type=float, default=6.0, help="Demo progress duration in seconds.")
    p_demo.add_argument("--fail", action="store_true", help="Simulate a FAILED state mid-run.")
    p_demo.set_defaults(func=_cmd_demo)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except KeyboardInterrupt:
        print("\nCancelled.", file=sys.stderr)
        return 130
    except ConfigError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
