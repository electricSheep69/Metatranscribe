"""Hallucination filtering, repetition collapsing, timestamp cleanup, and gap reporting."""

from __future__ import annotations

import re
import unicodedata
from collections import Counter

from metatranscribe.config import FilterConfig
from metatranscribe.models import DroppedSegment, GapRange, QualityReport, Segment

_WHITESPACE_RE = re.compile(r"\s+")
# Strip punctuation/symbols while preserving letters (including Devanagari), digits, and marks.
_PUNCT_STRIP_RE = re.compile(r"[^\w\u0900-\u097F]+", re.UNICODE)

# Known phantom phrases Whisper emits on silence/noise (normalized lowercase, punctuation stripped).
PHANTOM_PHRASES = frozenset(
    {
        "foreign",
        "thank you for watching",
        "thanks for watching",
        "please subscribe",
        "like and subscribe",
        "subtitles by the amara org community",
        "transcribed by",
        "you",
    }
)


def normalize_whitespace(text: str) -> str:
    return _WHITESPACE_RE.sub(" ", text).strip()


def _canonical(text: str) -> str:
    """Case-fold and strip punctuation while keeping Devanagari combining marks."""
    normalized = unicodedata.normalize("NFC", text).casefold()
    cleaned = _PUNCT_STRIP_RE.sub(" ", normalized)
    return _WHITESPACE_RE.sub(" ", cleaned).strip()


def is_placeholder_only(text: str) -> bool:
    """Detect segments composed solely of repeating placeholder tokens like 'foreign'."""
    tokens = _canonical(text).split()
    if not tokens:
        return True
    unique = set(tokens)
    return unique == {"foreign"} or unique == {"music"} or unique == {"applause"} or unique == {"silence"}


def is_known_phantom(seg: Segment, *, strict_no_speech: float = 0.5) -> bool:
    """Identify common Whisper silence/outro hallucinations."""
    canon = _canonical(seg.text)
    if not canon:
        return True
    if is_placeholder_only(seg.text):
        return True
    if canon in PHANTOM_PHRASES:
        # "you" is a real word in conversation; only drop it when low-confidence/silent.
        if canon == "you":
            return seg.no_speech_prob is not None and seg.no_speech_prob >= strict_no_speech
        # Longer outro spam is dropped if Whisper isn't confident or no prob is attached.
        if seg.no_speech_prob is None:
            return True
        return seg.no_speech_prob >= 0.35 or (seg.avg_logprob is not None and seg.avg_logprob < -0.7)
    return False


def _has_repetition_anomaly(text: str) -> bool:
    """Return True when a segment contains excessive token/phrase repetition."""
    tokens = _canonical(text).split()
    if len(tokens) >= 6 and (len(set(tokens)) / len(tokens)) < 0.4:
        return True
    _, changed = collapse_ngram_repetitions(text, max_repeats=3)
    return changed


def collapse_ngram_repetitions(text: str, max_repeats: int = 3) -> tuple[str, bool]:
    """Collapse runaway consecutive repeated words/phrases (Latin & Devanagari).

    Example: "हाँ हाँ हाँ हाँ हाँ ठीक है" -> "हाँ हाँ ठीक है" (keeps up to max_repeats - 1?
    Actually caps consecutive identical n-grams at max_repeats - 1? No, keeps 1 copy when clearly
    a runaway loop >= max_repeats so prose stays readable while preserving normal emphasis).
    """
    tokens = text.split()
    if len(tokens) < max_repeats:
        return text, False

    changed = False
    # Check phrase lengths from 1 up to 6 words.
    for n in range(1, 7):
        if len(tokens) < n * max_repeats:
            continue
        out: list[str] = []
        i = 0
        while i < len(tokens):
            if i + n > len(tokens):
                out.extend(tokens[i:])
                break
            unit = [_canonical(tok) for tok in tokens[i : i + n]]
            if not any(unit):
                out.extend(tokens[i : i + n])
                i += n
                continue
            count = 1
            while i + (count + 1) * n <= len(tokens):
                nxt = [_canonical(tok) for tok in tokens[i + count * n : i + (count + 1) * n]]
                if nxt == unit:
                    count += 1
                else:
                    break
            if count >= max_repeats:
                out.extend(tokens[i : i + n])
                i += count * n
                changed = True
            else:
                out.append(tokens[i])
                i += 1
        tokens = out

    return " ".join(tokens), changed


def _merge_gaps(dropped: list[DroppedSegment], merge_distance_s: float) -> list[GapRange]:
    if not dropped:
        return []
    ordered = sorted(dropped, key=lambda d: (d.start, d.end))
    merged: list[GapRange] = []
    cur_start = ordered[0].start
    cur_end = max(ordered[0].start, ordered[0].end)
    cur_reasons = {ordered[0].reason}

    for item in ordered[1:]:
        end = max(item.start, item.end)
        if item.start <= cur_end + merge_distance_s:
            cur_end = max(cur_end, end)
            cur_reasons.add(item.reason)
        else:
            merged.append(GapRange(start=cur_start, end=cur_end, reasons=tuple(sorted(cur_reasons))))
            cur_start = item.start
            cur_end = end
            cur_reasons = {item.reason}

    merged.append(GapRange(start=cur_start, end=cur_end, reasons=tuple(sorted(cur_reasons))))
    return merged


def shift_segments(segments: list[Segment], offset_s: float, chunk_index: int = 0) -> list[Segment]:
    """Shift chunk-relative segment timestamps by offset_s."""
    return [
        Segment(
            start=max(0.0, seg.start + offset_s),
            end=max(0.0, seg.end + offset_s),
            text=seg.text,
            no_speech_prob=seg.no_speech_prob,
            avg_logprob=seg.avg_logprob,
            compression_ratio=seg.compression_ratio,
            chunk_index=chunk_index,
        )
        for seg in segments
    ]


def _normalize_timestamps(segments: list[Segment]) -> list[Segment]:
    ordered = sorted(segments, key=lambda s: (s.start, s.end))
    cleaned: list[Segment] = []
    prev_end = 0.0
    for seg in ordered:
        start = max(0.0, seg.start)
        end = max(start, seg.end)
        if cleaned and start < prev_end:
            # Clamp minor overlaps caused by chunk boundaries without discarding text.
            if prev_end <= end:
                start = prev_end
            else:
                end = start
        cleaned.append(
            Segment(
                start=start,
                end=end,
                text=seg.text,
                no_speech_prob=seg.no_speech_prob,
                avg_logprob=seg.avg_logprob,
                compression_ratio=seg.compression_ratio,
                chunk_index=seg.chunk_index,
            )
        )
        prev_end = max(prev_end, end)
    return cleaned


def postprocess_segments(
    segments: list[Segment],
    cfg: FilterConfig,
) -> tuple[list[Segment], QualityReport]:
    """Clean segments, filter hallucinations/repetitions, and build a QualityReport."""
    report = QualityReport(input_segments=len(segments))
    if not segments:
        return [], report

    normalized = _normalize_timestamps(
        [
            Segment(
                start=s.start,
                end=s.end,
                text=normalize_whitespace(s.text),
                no_speech_prob=s.no_speech_prob,
                avg_logprob=s.avg_logprob,
                compression_ratio=s.compression_ratio,
                chunk_index=s.chunk_index,
            )
            for s in segments
        ]
    )

    if not cfg.enabled:
        kept = [s for s in normalized if s.text]
        report.kept_segments = len(kept)
        report.dropped_segments = len(normalized) - len(kept)
        if report.dropped_segments:
            report.dropped_by_reason["empty"] = report.dropped_segments
        return kept, report

    kept: list[Segment] = []
    dropped: list[DroppedSegment] = []
    reason_counts: Counter[str] = Counter()
    last_canon = ""
    repeat_run = 0

    for seg in normalized:
        reason: str | None = None
        if not seg.text:
            reason = "empty"
        elif cfg.drop_known_phantoms and is_known_phantom(seg):
            reason = "phantom"
        elif (
            seg.no_speech_prob is not None
            and seg.no_speech_prob >= cfg.no_speech_prob_threshold
            and (seg.avg_logprob is None or seg.avg_logprob < -0.5)
        ):
            reason = "no_speech"
        elif (
            seg.avg_logprob is not None
            and seg.avg_logprob < cfg.avg_logprob_threshold
        ):
            reason = "low_confidence"
        elif (
            seg.compression_ratio is not None
            and seg.compression_ratio > cfg.compression_ratio_threshold
            and (
                _has_repetition_anomaly(seg.text)
                or (seg.avg_logprob is not None and seg.avg_logprob < -1.0)
            )
        ):
            reason = "high_compression"

        if reason is not None:
            dropped.append(DroppedSegment(seg.start, seg.end, seg.text, reason))
            reason_counts[reason] += 1
            continue

        collapsed_text, was_trimmed = collapse_ngram_repetitions(
            seg.text, max_repeats=cfg.max_ngram_repeats
        )
        if was_trimmed:
            report.trimmed_repetitions += 1

        canon = _canonical(collapsed_text)
        if not canon:
            dropped.append(DroppedSegment(seg.start, seg.end, seg.text, "empty"))
            reason_counts["empty"] += 1
            continue

        if canon == last_canon:
            repeat_run += 1
            if repeat_run >= cfg.max_consecutive_repeats:
                dropped.append(DroppedSegment(seg.start, seg.end, collapsed_text, "repeat_segment"))
                reason_counts["repeat_segment"] += 1
                continue
        else:
            last_canon = canon
            repeat_run = 0

        kept.append(
            Segment(
                start=seg.start,
                end=seg.end,
                text=collapsed_text,
                no_speech_prob=seg.no_speech_prob,
                avg_logprob=seg.avg_logprob,
                compression_ratio=seg.compression_ratio,
                chunk_index=seg.chunk_index,
            )
        )

    report.kept_segments = len(kept)
    report.dropped_segments = len(dropped)
    report.dropped_by_reason = dict(sorted(reason_counts.items()))
    report.gaps = _merge_gaps(dropped, cfg.gap_merge_distance_s)

    if report.dropped_segments and report.input_segments > 0:
        ratio = report.dropped_segments / report.input_segments
        if ratio >= 0.25:
            report.warnings.append(
                f"Filtered {report.dropped_segments}/{report.input_segments} segments ({ratio:.0%}). "
                "Check source audio levels or try whisper-large-v3."
            )
    if reason_counts.get("phantom"):
        report.warnings.append(
            f"Removed {reason_counts['phantom']} placeholder/phantom segment(s) (e.g. 'foreign' loops)."
        )

    return kept, report
