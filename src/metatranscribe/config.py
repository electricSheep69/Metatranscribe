"""XDG-compliant TOML configuration loading and validation."""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

VALID_FORMATS = ("srt", "vtt", "txt", "tsv", "json")
VALID_TASKS = ("transcribe", "translate")
SUPPORTED_MEDIA_EXTENSIONS = frozenset(
    {".mkv", ".mp4", ".mov", ".m4a", ".mp3", ".wav", ".flac", ".aac", ".ogg", ".webm"}
)
DEFAULT_MODEL = "mlx-community/whisper-large-v3-turbo"


class ConfigError(ValueError):
    """Raised when configuration loading or validation fails."""


def config_dir() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME")
    return (Path(base).expanduser() if base else Path.home() / ".config") / "metatranscribe"


def config_path() -> Path:
    return config_dir() / "config.toml"


def state_dir() -> Path:
    base = os.environ.get("XDG_STATE_HOME")
    return (Path(base).expanduser() if base else Path.home() / ".local" / "state") / "metatranscribe"


def state_db_path() -> Path:
    return state_dir() / "state.db"


def lock_file_path() -> Path:
    return state_dir() / "transcribe.lock"


def cache_dir() -> Path:
    return state_dir() / "chunks"


@dataclass(frozen=True)
class AudioConfig:
    preprocess: bool = True
    sample_rate: int = 16000
    highpass_hz: int = 80
    loudnorm: bool = True


@dataclass(frozen=True)
class VadConfig:
    enabled: bool = True
    noise_db: float = -35.0
    min_silence_s: float = 2.0
    pad_s: float = 0.25
    min_saved_s: float = 1.0


@dataclass(frozen=True)
class ChunkingConfig:
    enabled: bool = True
    max_duration_s: float = 600.0
    search_window_s: float = 60.0
    silence_noise_db: float = -35.0
    silence_min_duration_s: float = 0.6


@dataclass(frozen=True)
class FilterConfig:
    enabled: bool = True
    no_speech_prob_threshold: float = 0.85
    avg_logprob_threshold: float = -1.2
    compression_ratio_threshold: float = 2.4
    max_consecutive_repeats: int = 2
    max_ngram_repeats: int = 3
    drop_known_phantoms: bool = True
    gap_merge_distance_s: float = 3.0


@dataclass(frozen=True)
class WatchConfig:
    settle_seconds: float = 5.0
    poll_interval_seconds: float = 1.0
    max_wait_seconds: float = 1800.0


@dataclass(frozen=True)
class Config:
    model: str = DEFAULT_MODEL
    language: str = "hi"
    preset: str | None = "hinglish"
    task: str = "transcribe"
    formats: tuple[str, ...] = ("srt",)
    watch_dir: Path = field(default_factory=lambda: Path.home() / "Movies")
    output_dir: Path = field(default_factory=lambda: Path.home() / "Documents")
    trash_source: bool = False
    overwrite: bool = False
    notify: bool = False
    reveal: bool = False
    verbose: bool = False
    offline: bool = False
    resume: bool = True
    initial_prompt: str | None = None
    condition_on_previous_text: bool = False
    audio: AudioConfig = field(default_factory=AudioConfig)
    vad: VadConfig = field(default_factory=VadConfig)
    chunking: ChunkingConfig = field(default_factory=ChunkingConfig)
    filtering: FilterConfig = field(default_factory=FilterConfig)
    watch: WatchConfig = field(default_factory=WatchConfig)


def parse_formats(raw: str | list[str] | tuple[str, ...]) -> tuple[str, ...]:
    """Parse format list or comma-separated string, expanding 'all'."""
    items = [part.strip().lower() for part in raw.split(",")] if isinstance(raw, str) else [
        str(part).strip().lower() for part in raw
    ]
    items = [item for item in items if item]
    if not items:
        raise ConfigError("At least one output format is required.")
    result: list[str] = []
    for item in items:
        if item == "all":
            for fmt in VALID_FORMATS:
                if fmt not in result:
                    result.append(fmt)
        elif item in VALID_FORMATS:
            if item not in result:
                result.append(item)
        else:
            allowed = ", ".join((*VALID_FORMATS, "all"))
            raise ConfigError(f"Unsupported output format {item!r}. Expected one of: {allowed}.")
    return tuple(result)


def _expand_path(value: Any, fallback: Path) -> Path:
    if value is None or str(value).strip() == "":
        return fallback
    return Path(os.path.expandvars(str(value))).expanduser()


def _check_keys(section: str, data: dict[str, Any], allowed: set[str]) -> None:
    unknown = sorted(set(data) - allowed)
    if unknown:
        joined = ", ".join(unknown)
        raise ConfigError(f"Unknown key(s) in [{section}]: {joined}")


def _validate_config(cfg: Config) -> Config:
    if not cfg.model.strip():
        raise ConfigError("model must be a non-empty Hugging Face repo ID or local path.")
    if not cfg.language.strip():
        raise ConfigError("language must be a non-empty ISO language code or 'auto'.")
    if cfg.task not in VALID_TASKS:
        raise ConfigError(f"Unsupported task {cfg.task!r}. Expected 'transcribe' or 'translate'.")
    if not cfg.formats:
        raise ConfigError("formats must contain at least one format.")
    if cfg.audio.sample_rate <= 0:
        raise ConfigError("audio.sample_rate must be positive.")
    if cfg.audio.highpass_hz < 0:
        raise ConfigError("audio.highpass_hz must be >= 0.")
    if cfg.vad.min_silence_s <= 0:
        raise ConfigError("vad.min_silence_s must be > 0.")
    if cfg.vad.pad_s < 0:
        raise ConfigError("vad.pad_s must be >= 0.")
    if cfg.vad.min_saved_s < 0:
        raise ConfigError("vad.min_saved_s must be >= 0.")
    if cfg.chunking.max_duration_s <= 0:
        raise ConfigError("chunking.max_duration_s must be > 0.")
    if cfg.chunking.search_window_s < 0:
        raise ConfigError("chunking.search_window_s must be >= 0.")
    if cfg.chunking.search_window_s >= cfg.chunking.max_duration_s:
        raise ConfigError("chunking.search_window_s must be smaller than chunking.max_duration_s.")
    if cfg.chunking.silence_min_duration_s <= 0:
        raise ConfigError("chunking.silence_min_duration_s must be > 0.")
    if not (0.0 <= cfg.filtering.no_speech_prob_threshold <= 1.0):
        raise ConfigError("filtering.no_speech_prob_threshold must be between 0 and 1.")
    if cfg.filtering.compression_ratio_threshold <= 1.0:
        raise ConfigError("filtering.compression_ratio_threshold must be > 1.0.")
    if cfg.filtering.max_consecutive_repeats < 1:
        raise ConfigError("filtering.max_consecutive_repeats must be >= 1.")
    if cfg.filtering.max_ngram_repeats < 2:
        raise ConfigError("filtering.max_ngram_repeats must be >= 2.")
    if cfg.filtering.gap_merge_distance_s < 0:
        raise ConfigError("filtering.gap_merge_distance_s must be >= 0.")
    if cfg.watch.settle_seconds < 0:
        raise ConfigError("watch.settle_seconds must be >= 0.")
    if cfg.watch.poll_interval_seconds <= 0:
        raise ConfigError("watch.poll_interval_seconds must be > 0.")
    if cfg.watch.max_wait_seconds <= 0:
        raise ConfigError("watch.max_wait_seconds must be > 0.")
    return cfg


def load_config(path: Path | None = None) -> Config:
    """Load config from TOML file; return defaults if the default file doesn't exist."""
    target = path or config_path()
    if not target.exists():
        if path is not None:
            raise ConfigError(f"Config file not found: {target}")
        return _validate_config(Config())

    try:
        raw = tomllib.loads(target.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise ConfigError(f"Failed to parse config file {target}: {exc}") from exc

    defaults = Config()
    top_allowed = {
        "model",
        "language",
        "preset",
        "task",
        "formats",
        "watch_dir",
        "output_dir",
        "trash_source",
        "overwrite",
        "notify",
        "reveal",
        "verbose",
        "offline",
        "resume",
        "initial_prompt",
        "condition_on_previous_text",
        "audio",
        "vad",
        "chunking",
        "filtering",
        "watch",
    }
    _check_keys("root", raw, top_allowed)

    audio_raw = raw.get("audio", {})
    vad_raw = raw.get("vad", {})
    chunk_raw = raw.get("chunking", {})
    filter_raw = raw.get("filtering", {})
    watch_raw = raw.get("watch", {})

    for name, section in (
        ("audio", audio_raw),
        ("vad", vad_raw),
        ("chunking", chunk_raw),
        ("filtering", filter_raw),
        ("watch", watch_raw),
    ):
        if not isinstance(section, dict):
            raise ConfigError(f"[{name}] must be a TOML table.")

    _check_keys("audio", audio_raw, {"preprocess", "sample_rate", "highpass_hz", "loudnorm"})
    _check_keys(
        "vad",
        vad_raw,
        {"enabled", "noise_db", "min_silence_s", "pad_s", "min_saved_s"},
    )
    _check_keys(
        "chunking",
        chunk_raw,
        {
            "enabled",
            "max_duration_s",
            "search_window_s",
            "silence_noise_db",
            "silence_min_duration_s",
        },
    )
    _check_keys(
        "filtering",
        filter_raw,
        {
            "enabled",
            "no_speech_prob_threshold",
            "avg_logprob_threshold",
            "compression_ratio_threshold",
            "max_consecutive_repeats",
            "max_ngram_repeats",
            "drop_known_phantoms",
            "gap_merge_distance_s",
        },
    )
    _check_keys(
        "watch",
        watch_raw,
        {"settle_seconds", "poll_interval_seconds", "max_wait_seconds"},
    )

    formats = parse_formats(raw["formats"]) if "formats" in raw else defaults.formats
    preset_raw = raw.get("preset", defaults.preset)
    preset = None if preset_raw in (None, "", "none") else str(preset_raw).strip().lower()
    prompt_raw = raw.get("initial_prompt", defaults.initial_prompt)
    initial_prompt = None if prompt_raw in (None, "") else str(prompt_raw)

    cfg = Config(
        model=str(raw.get("model", defaults.model)).strip(),
        language=str(raw.get("language", defaults.language)).strip().lower(),
        preset=preset,
        task=str(raw.get("task", defaults.task)).strip().lower(),
        formats=formats,
        watch_dir=_expand_path(raw.get("watch_dir"), defaults.watch_dir),
        output_dir=_expand_path(raw.get("output_dir"), defaults.output_dir),
        trash_source=bool(raw.get("trash_source", defaults.trash_source)),
        overwrite=bool(raw.get("overwrite", defaults.overwrite)),
        notify=bool(raw.get("notify", defaults.notify)),
        reveal=bool(raw.get("reveal", defaults.reveal)),
        verbose=bool(raw.get("verbose", defaults.verbose)),
        offline=bool(raw.get("offline", defaults.offline)),
        resume=bool(raw.get("resume", defaults.resume)),
        initial_prompt=initial_prompt,
        condition_on_previous_text=bool(
            raw.get("condition_on_previous_text", defaults.condition_on_previous_text)
        ),
        audio=AudioConfig(
            preprocess=bool(audio_raw.get("preprocess", defaults.audio.preprocess)),
            sample_rate=int(audio_raw.get("sample_rate", defaults.audio.sample_rate)),
            highpass_hz=int(audio_raw.get("highpass_hz", defaults.audio.highpass_hz)),
            loudnorm=bool(audio_raw.get("loudnorm", defaults.audio.loudnorm)),
        ),
        vad=VadConfig(
            enabled=bool(vad_raw.get("enabled", defaults.vad.enabled)),
            noise_db=float(vad_raw.get("noise_db", defaults.vad.noise_db)),
            min_silence_s=float(vad_raw.get("min_silence_s", defaults.vad.min_silence_s)),
            pad_s=float(vad_raw.get("pad_s", defaults.vad.pad_s)),
            min_saved_s=float(vad_raw.get("min_saved_s", defaults.vad.min_saved_s)),
        ),
        chunking=ChunkingConfig(
            enabled=bool(chunk_raw.get("enabled", defaults.chunking.enabled)),
            max_duration_s=float(chunk_raw.get("max_duration_s", defaults.chunking.max_duration_s)),
            search_window_s=float(
                chunk_raw.get("search_window_s", defaults.chunking.search_window_s)
            ),
            silence_noise_db=float(
                chunk_raw.get("silence_noise_db", defaults.chunking.silence_noise_db)
            ),
            silence_min_duration_s=float(
                chunk_raw.get("silence_min_duration_s", defaults.chunking.silence_min_duration_s)
            ),
        ),
        filtering=FilterConfig(
            enabled=bool(filter_raw.get("enabled", defaults.filtering.enabled)),
            no_speech_prob_threshold=float(
                filter_raw.get(
                    "no_speech_prob_threshold", defaults.filtering.no_speech_prob_threshold
                )
            ),
            avg_logprob_threshold=float(
                filter_raw.get("avg_logprob_threshold", defaults.filtering.avg_logprob_threshold)
            ),
            compression_ratio_threshold=float(
                filter_raw.get(
                    "compression_ratio_threshold", defaults.filtering.compression_ratio_threshold
                )
            ),
            max_consecutive_repeats=int(
                filter_raw.get(
                    "max_consecutive_repeats", defaults.filtering.max_consecutive_repeats
                )
            ),
            max_ngram_repeats=int(
                filter_raw.get("max_ngram_repeats", defaults.filtering.max_ngram_repeats)
            ),
            drop_known_phantoms=bool(
                filter_raw.get("drop_known_phantoms", defaults.filtering.drop_known_phantoms)
            ),
            gap_merge_distance_s=float(
                filter_raw.get("gap_merge_distance_s", defaults.filtering.gap_merge_distance_s)
            ),
        ),
        watch=WatchConfig(
            settle_seconds=float(watch_raw.get("settle_seconds", defaults.watch.settle_seconds)),
            poll_interval_seconds=float(
                watch_raw.get("poll_interval_seconds", defaults.watch.poll_interval_seconds)
            ),
            max_wait_seconds=float(
                watch_raw.get("max_wait_seconds", defaults.watch.max_wait_seconds)
            ),
        ),
    )
    return _validate_config(cfg)


def default_config_toml() -> str:
    """Return a documented default config.toml template."""
    return """# Metatranscribe configuration
# Location: ~/.config/metatranscribe/config.toml (honors $XDG_CONFIG_HOME)

# Hugging Face repo ID of the MLX Whisper model.
#   mlx-community/whisper-tiny
#   mlx-community/whisper-small
#   mlx-community/whisper-large-v3-turbo  (recommended)
#   mlx-community/whisper-large-v3
model = "mlx-community/whisper-large-v3-turbo"

# Explicit ISO language code. Avoid "auto" on mixed-language meetings.
language = "hi"

# Preset: "hinglish" | "hi" | "en" | "none"
preset = "hinglish"

# "transcribe" | "translate"
task = "transcribe"

# Any combination of: "srt", "vtt", "txt", "tsv", "json", or "all"
formats = ["srt"]

# Folder monitored by `metatranscribe watch`
watch_dir = "~/Movies"

# Directory where transcripts are written
output_dir = "~/Documents"

# Move source recording to macOS Trash after successful transcription
trash_source = false

# Overwrite existing transcript files instead of adding a numeric suffix
overwrite = false

# Show a macOS desktop notification when transcription finishes
notify = false

# Reveal the generated transcript in Finder when finished
reveal = false

# Print live decoded segments from mlx-whisper
verbose = false

# Strictly block Hugging Face Hub network checks (uses cached snapshot only)
offline = false

# Save completed chunks under ~/.local/state/metatranscribe/chunks so long runs resume on crash/cancel
resume = true

# Optional vocabulary/names hint passed to Whisper
# initial_prompt = "Q3 review, OKR, Kubernetes, Bengaluru"

# Keep false to prevent one garbled segment from poisoning the rest
condition_on_previous_text = false

[audio]
# Extract 16 kHz mono WAV once via ffmpeg before transcribing
preprocess = true
sample_rate = 16000
highpass_hz = 80
loudnorm = true

[vad]
# Trim long dead-air stretches before calling Whisper (timestamps remapped back accurately)
enabled = true
noise_db = -35.0
min_silence_s = 2.0
pad_s = 0.25
min_saved_s = 1.0

[chunking]
# Split long recordings near pauses to prevent drift on multi-hour calls
enabled = true
max_duration_s = 600.0
search_window_s = 60.0
silence_noise_db = -35.0
silence_min_duration_s = 0.6

[filtering]
enabled = true
no_speech_prob_threshold = 0.85
avg_logprob_threshold = -1.2
compression_ratio_threshold = 2.4
max_consecutive_repeats = 2
max_ngram_repeats = 3
drop_known_phantoms = true
gap_merge_distance_s = 3.0

[watch]
settle_seconds = 5.0
poll_interval_seconds = 1.0
max_wait_seconds = 1800.0
"""


def write_default_config(path: Path | None = None, *, overwrite: bool = False) -> tuple[Path, bool]:
    """Write the default config file if missing (or when overwrite=True).

    Returns (path, created).
    """
    target = path or config_path()
    if target.exists() and not overwrite:
        return target, False
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(default_config_toml(), encoding="utf-8")
    return target, True


def config_to_dict(cfg: Config) -> dict[str, Any]:
    """Serialize a Config object for display."""
    return {
        "model": cfg.model,
        "language": cfg.language,
        "preset": cfg.preset,
        "task": cfg.task,
        "formats": list(cfg.formats),
        "watch_dir": str(cfg.watch_dir),
        "output_dir": str(cfg.output_dir),
        "trash_source": cfg.trash_source,
        "overwrite": cfg.overwrite,
        "notify": cfg.notify,
        "reveal": cfg.reveal,
        "verbose": cfg.verbose,
        "offline": cfg.offline,
        "resume": cfg.resume,
        "initial_prompt": cfg.initial_prompt,
        "condition_on_previous_text": cfg.condition_on_previous_text,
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
        "filtering": {
            "enabled": cfg.filtering.enabled,
            "no_speech_prob_threshold": cfg.filtering.no_speech_prob_threshold,
            "avg_logprob_threshold": cfg.filtering.avg_logprob_threshold,
            "compression_ratio_threshold": cfg.filtering.compression_ratio_threshold,
            "max_consecutive_repeats": cfg.filtering.max_consecutive_repeats,
            "max_ngram_repeats": cfg.filtering.max_ngram_repeats,
            "drop_known_phantoms": cfg.filtering.drop_known_phantoms,
            "gap_merge_distance_s": cfg.filtering.gap_merge_distance_s,
        },
        "watch": {
            "settle_seconds": cfg.watch.settle_seconds,
            "poll_interval_seconds": cfg.watch.poll_interval_seconds,
            "max_wait_seconds": cfg.watch.max_wait_seconds,
        },
    }
