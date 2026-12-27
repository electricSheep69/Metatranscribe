from __future__ import annotations

from metatranscribe.config import FilterConfig
from metatranscribe.models import Segment
from metatranscribe.postprocess import (
    collapse_ngram_repetitions,
    is_placeholder_only,
    postprocess_segments,
    shift_segments,
)


def test_placeholder_detection() -> None:
    assert is_placeholder_only("foreign foreign foreign") is True
    assert is_placeholder_only("Foreign.") is True
    assert is_placeholder_only("[Music]") is True
    assert is_placeholder_only("मीटिंग शुरू करते हैं") is False


def test_collapse_ngram_repetitions_latin_and_devanagari() -> None:
    latin, changed = collapse_ngram_repetitions("okay thank you thank you thank you thank you let's start")
    assert changed is True
    assert latin == "okay thank you let's start"

    hindi, changed_hi = collapse_ngram_repetitions("हाँ हाँ हाँ हाँ हाँ ठीक है")
    assert changed_hi is True
    assert hindi == "हाँ ठीक है"

    clean, unchanged = collapse_ngram_repetitions("yes yes we agree")
    assert unchanged is False
    assert clean == "yes yes we agree"


def test_postprocess_filters_hallucinations_and_merges_gaps() -> None:
    cfg = FilterConfig(
        enabled=True,
        no_speech_prob_threshold=0.85,
        avg_logprob_threshold=-1.2,
        compression_ratio_threshold=2.4,
        max_consecutive_repeats=2,
        max_ngram_repeats=3,
        gap_merge_distance_s=3.0,
    )
    segments = [
        Segment(0.0, 4.0, "मीटिंग शुरू करते हैं"),
        Segment(4.0, 8.0, "foreign foreign foreign"),
        Segment(9.0, 12.0, "Thank you for watching.", no_speech_prob=0.6),
        Segment(12.0, 16.0, "noise", no_speech_prob=0.95, avg_logprob=-1.0),
        Segment(16.0, 20.0, "garbled garbled garbled garbled", compression_ratio=3.1),
        Segment(20.0, 24.0, "यह सामान्य हिंदी वाक्य है", compression_ratio=3.1, avg_logprob=-0.3),
        Segment(25.0, 28.0, "ठीक है"),
        Segment(28.0, 30.0, "ठीक है"),
        Segment(30.0, 32.0, "ठीक है"),  # 3rd consecutive -> dropped
        Segment(32.0, 36.0, "अगला पॉइंट बजट है बजट है बजट है बजट है"),
    ]
    kept, report = postprocess_segments(segments, cfg)

    assert [s.text for s in kept] == [
        "मीटिंग शुरू करते हैं",
        "यह सामान्य हिंदी वाक्य है",
        "ठीक है",
        "ठीक है",
        "अगला पॉइंट बजट है",
    ]
    assert report.input_segments == 10
    assert report.kept_segments == 5
    assert report.dropped_segments == 5
    assert report.trimmed_repetitions == 1
    assert report.dropped_by_reason == {
        "high_compression": 1,
        "no_speech": 1,
        "phantom": 2,
        "repeat_segment": 1,
    }
    # Dropped 4-20s merged into one gap; 30-32s is separate.
    assert len(report.gaps) == 2
    assert (report.gaps[0].start, report.gaps[0].end) == (4.0, 20.0)
    assert (report.gaps[1].start, report.gaps[1].end) == (30.0, 32.0)


def test_shift_segments_adds_chunk_offset() -> None:
    shifted = shift_segments([Segment(1.5, 4.0, "hello")], offset_s=600.0, chunk_index=1)
    assert shifted[0].start == 601.5
    assert shifted[0].end == 604.0
    assert shifted[0].chunk_index == 1
