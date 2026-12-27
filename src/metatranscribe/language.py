"""Language resolution and Hindi/Hinglish/English presets."""

from __future__ import annotations

from dataclasses import dataclass

from metatranscribe.config import FilterConfig


@dataclass(frozen=True)
class LanguagePreset:
    """Tuning profile applied on top of user config."""

    name: str
    default_language: str
    condition_on_previous_text: bool = False
    no_speech_prob_threshold: float | None = None
    avg_logprob_threshold: float | None = None
    compression_ratio_threshold: float | None = None
    default_prompt: str | None = None
    notes: str = ""


PRESETS: dict[str, LanguagePreset] = {
    "en": LanguagePreset(
        name="en",
        default_language="en",
        condition_on_previous_text=False,
        no_speech_prob_threshold=0.85,
        avg_logprob_threshold=-1.2,
        compression_ratio_threshold=2.4,
        notes="Clear English speech with repetition protection.",
    ),
    "hi": LanguagePreset(
        name="hi",
        default_language="hi",
        condition_on_previous_text=False,
        no_speech_prob_threshold=0.85,
        avg_logprob_threshold=-1.5,
        compression_ratio_threshold=2.8,
        notes="Hindi (Devanagari): higher compression threshold accounts for 3-byte UTF-8 Devanagari.",
    ),
    "hinglish": LanguagePreset(
        name="hinglish",
        default_language="hi",
        condition_on_previous_text=False,
        no_speech_prob_threshold=0.85,
        avg_logprob_threshold=-1.5,
        compression_ratio_threshold=3.0,
        notes=(
            "Code-switched Hindi/English meetings: forces Whisper language='hi', "
            "disables previous-text conditioning, and relaxes Devanagari UTF-8 compression ratio "
            "to avoid dropping valid Hindi speech or triggering fallback retry storms."
        ),
    ),
}


@dataclass(frozen=True)
class ResolvedLanguage:
    """Final Whisper language settings and warnings for a run."""

    whisper_language: str | None
    display_language: str
    preset: str | None
    condition_on_previous_text: bool
    initial_prompt: str | None
    filter_overrides: FilterConfig
    warnings: tuple[str, ...] = ()


def resolve_language(
    language: str,
    preset_name: str | None,
    *,
    condition_on_previous_text: bool,
    initial_prompt: str | None,
    base_filter: FilterConfig,
) -> ResolvedLanguage:
    """Resolve effective Whisper language, prompt, and filter settings."""
    lang = language.strip().lower()
    preset: LanguagePreset | None = None
    warnings: list[str] = []

    if preset_name:
        key = preset_name.strip().lower()
        if key != "none":
            if key not in PRESETS:
                allowed = ", ".join((*PRESETS.keys(), "none"))
                raise ValueError(f"Unknown preset {preset_name!r}. Expected one of: {allowed}.")
            preset = PRESETS[key]

    if preset and preset.name == "hinglish" and lang != "hi":
        if lang == "auto":
            warnings.append(
                "Preset 'hinglish' works best with explicit language 'hi'; "
                "using language='hi' instead of 'auto'."
            )
            lang = "hi"
        else:
            warnings.append(
                f"Preset 'hinglish' is tuned for language='hi' (got {lang!r}). "
                "Keeping your explicit language."
            )

    if lang == "auto":
        whisper_language: str | None = None
        warnings.append(
            "Language auto-detection only samples the first 30s and can lock onto "
            "the wrong language on mixed-language meetings. Prefer --language hi or --language en."
        )
    else:
        whisper_language = lang

    effective_conditioning = condition_on_previous_text
    if preset and effective_conditioning and not preset.condition_on_previous_text:
        warnings.append(
            f"condition_on_previous_text=True may cause repeating hallucination loops "
            f"with preset {preset.name!r}."
        )

    filter_cfg = base_filter
    if preset:
        filter_cfg = FilterConfig(
            enabled=base_filter.enabled,
            no_speech_prob_threshold=(
                preset.no_speech_prob_threshold
                if preset.no_speech_prob_threshold is not None
                else base_filter.no_speech_prob_threshold
            ),
            avg_logprob_threshold=(
                preset.avg_logprob_threshold
                if preset.avg_logprob_threshold is not None
                else base_filter.avg_logprob_threshold
            ),
            compression_ratio_threshold=(
                preset.compression_ratio_threshold
                if preset.compression_ratio_threshold is not None
                else base_filter.compression_ratio_threshold
            ),
            max_consecutive_repeats=base_filter.max_consecutive_repeats,
            max_ngram_repeats=base_filter.max_ngram_repeats,
            drop_known_phantoms=base_filter.drop_known_phantoms,
            gap_merge_distance_s=base_filter.gap_merge_distance_s,
        )

    prompt_parts = [p.strip() for p in (preset.default_prompt if preset else None, initial_prompt) if p and p.strip()]
    merged_prompt = " ".join(prompt_parts) if prompt_parts else None

    return ResolvedLanguage(
        whisper_language=whisper_language,
        display_language=lang,
        preset=preset.name if preset else None,
        condition_on_previous_text=effective_conditioning,
        initial_prompt=merged_prompt,
        filter_overrides=filter_cfg,
        warnings=tuple(warnings),
    )
