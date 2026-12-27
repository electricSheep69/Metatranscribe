from __future__ import annotations

import pytest

from metatranscribe.config import FilterConfig
from metatranscribe.language import resolve_language


def test_hinglish_preset_sets_hi_and_warns_on_auto() -> None:
    resolved = resolve_language(
        "auto",
        "hinglish",
        condition_on_previous_text=False,
        initial_prompt="OKR, Bengaluru",
        base_filter=FilterConfig(),
    )
    assert resolved.whisper_language == "hi"
    assert resolved.preset == "hinglish"
    assert resolved.initial_prompt == "OKR, Bengaluru"
    assert resolved.filter_overrides.compression_ratio_threshold == 3.0
    assert resolved.filter_overrides.avg_logprob_threshold == -1.5
    assert any("hinglish" in w.lower() for w in resolved.warnings)


def test_auto_without_preset_emits_warning() -> None:
    resolved = resolve_language(
        "auto",
        None,
        condition_on_previous_text=False,
        initial_prompt=None,
        base_filter=FilterConfig(),
    )
    assert resolved.whisper_language is None
    assert any("30s" in w for w in resolved.warnings)


def test_unknown_preset_raises() -> None:
    with pytest.raises(ValueError, match="Unknown preset"):
        resolve_language(
            "en",
            "klingon",
            condition_on_previous_text=False,
            initial_prompt=None,
            base_filter=FilterConfig(),
        )
