"""Audio energy peaks, clip length rules and sentence-boundary snapping."""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional, Tuple

import numpy as np

from .models import Transcript


@dataclass(frozen=True)
class LengthRule:
    minimum: float
    maximum: float
    ideal_min: float
    ideal_max: float


LENGTHS = {
    "auto": LengthRule(15, 60, 25, 45),
    "short": LengthRule(15, 30, 18, 28),
    "medium": LengthRule(30, 60, 35, 55),
    "long": LengthRule(60, 90, 65, 85),
}


def length_rule(name: str) -> LengthRule:
    return LENGTHS.get((name or "auto").lower(), LENGTHS["auto"])


def loudness_envelope(audio: np.ndarray, rate: int = 16000, hop: float = 0.5) -> Tuple[np.ndarray, np.ndarray]:
    """(times, dBFS) at `hop` second steps."""
    step = max(1, int(rate * hop))
    n = len(audio) // step
    if n == 0:
        return np.zeros(0), np.zeros(0)
    frames = audio[: n * step].reshape(n, step)
    rms = np.sqrt(np.mean(frames.astype(np.float64) ** 2, axis=1) + 1e-12)
    db = 20 * np.log10(rms + 1e-9)
    times = (np.arange(n) + 0.5) * hop
    return times, db


def loudness_peaks(audio: np.ndarray, rate: int = 16000, top: int = 12, min_gap: float = 20.0) -> List[Tuple[float, float]]:
    """Moments that are clearly louder than the surrounding minute.

    Returns [(time, strength)] with strength in dB above the local median,
    strongest first. Used as hints for the language model and as the clip
    finder for gameplay with no talking.
    """
    times, db = loudness_envelope(audio, rate, hop=0.5)
    if len(db) < 8:
        return []
    # Local baseline: rolling median over ~60 s.
    win = 120
    pad = np.pad(db, (win // 2, win // 2), mode="edge")
    baseline = np.array([np.median(pad[i : i + win]) for i in range(len(db))])
    # Short smoothing so a single click does not count.
    kernel = np.ones(3) / 3.0
    smooth = np.convolve(np.pad(db, 1, mode="edge"), kernel, mode="valid")  # edge pad: no fake peaks at the ends
    excess = smooth - baseline
    order = np.argsort(-excess)
    picks: List[Tuple[float, float]] = []
    for idx in order:
        if excess[idx] < 4.0:
            break
        t = float(times[idx])
        if all(abs(t - p) >= min_gap for p, _ in picks):
            picks.append((t, float(excess[idx])))
        if len(picks) >= top:
            break
    return picks


def snap_to_sentences(
    transcript: Transcript,
    start: float,
    end: float,
    rule: LengthRule,
    head_pad: float = 0.12,
    tail_pad: float = 0.35,
) -> Tuple[float, float]:
    """Move a rough range onto whole sentences, then pad a hair.

    The start goes to the beginning of the sentence it falls in; the end goes
    to the end of the sentence it falls in. The result is kept inside the
    length rule where the sentences allow it.
    """
    sents = transcript.sentences
    if not sents:
        return max(0.0, start), min(transcript.duration or end, end)

    def sentence_at(t: float) -> int:
        best = 0
        for s in sents:
            if s.start <= t + 0.05:
                best = s.index
            else:
                break
        return best

    i0 = sentence_at(start)
    # If the start sits in the last 30% of a sentence, begin at the next one.
    s0 = sents[i0]
    if s0.end - s0.start > 0 and (start - s0.start) / (s0.end - s0.start) > 0.7 and i0 + 1 < len(sents):
        i0 += 1
    i1 = sentence_at(end - 0.05)
    s1 = sents[i1]
    # If the end only clips the first 25% of a sentence, finish on the previous one.
    if i1 > i0 and s1.end - s1.start > 0 and (end - s1.start) / (s1.end - s1.start) < 0.25:
        i1 -= 1
    i1 = max(i1, i0)

    def span(a: int, b: int) -> float:
        return sents[b].end - sents[a].start

    # Grow toward the minimum, preferring to add after (payoff) then before.
    while span(i0, i1) < rule.minimum:
        grew = False
        if i1 + 1 < len(sents) and span(i0, i1 + 1) <= rule.maximum:
            i1 += 1
            grew = True
        elif i0 > 0 and span(i0 - 1, i1) <= rule.maximum:
            i0 -= 1
            grew = True
        if not grew:
            break
    # Shrink when over the maximum, dropping from the end first.
    while span(i0, i1) > rule.maximum and i1 > i0:
        i1 -= 1

    first_word = transcript.words[sents[i0].word_start]
    last_word = transcript.words[sents[i1].word_end - 1]
    prev_end = transcript.words[sents[i0].word_start - 1].end if sents[i0].word_start > 0 else 0.0
    next_start = (
        transcript.words[sents[i1].word_end].start
        if sents[i1].word_end < len(transcript.words)
        else (transcript.duration or last_word.end + 1.0)
    )
    s = max(prev_end, first_word.start - head_pad, 0.0)
    e = min(next_start, last_word.end + tail_pad)
    if transcript.duration:
        e = min(e, transcript.duration)
    # Hard cap: never exceed the maximum even if one sentence is huge.
    if e - s > rule.maximum + 2:
        e = s + rule.maximum
    return round(s, 3), round(e, 3)


def overlap(a: Tuple[float, float], b: Tuple[float, float]) -> float:
    """Overlap of two ranges as a share of the shorter one."""
    inter = max(0.0, min(a[1], b[1]) - max(a[0], b[0]))
    shorter = max(1e-6, min(a[1] - a[0], b[1] - b[0]))
    return inter / shorter


def peaks_text(peaks: List[Tuple[float, float]]) -> Optional[str]:
    if not peaks:
        return None
    return ", ".join(f"{fmt_ts(t)} (+{s:.0f} dB)" for t, s in sorted(peaks))


def fmt_ts(seconds: float) -> str:
    seconds = max(0.0, float(seconds))
    h = int(seconds // 3600)
    m = int((seconds % 3600) // 60)
    s = seconds % 60
    if h:
        return f"{h}:{m:02d}:{s:04.1f}"
    return f"{m:02d}:{s:04.1f}"
