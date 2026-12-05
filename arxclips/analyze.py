"""Topic split, clip picking, comparative rerank and caption plans."""

from __future__ import annotations

import logging
import math
import re
from collections import Counter
from typing import Dict, List, Optional, Sequence, Tuple

from pydantic import BaseModel

from . import prompts
from .emoji_map import HYPE_WORDS, NEGATIVE_WORDS, POSITIVE_WORDS, POWER_WORDS, lookup_emoji, normalize_token
from .llm import LLMError, Provider, call_structured
from .models import (
    Analysis,
    Candidate,
    CaptionPlan,
    ChipMark,
    EmojiMark,
    KeywordMark,
    Topic,
    Transcript,
    Virality,
)
from .signals import LengthRule, fmt_ts, loudness_peaks, overlap, peaks_text, snap_to_sentences

log = logging.getLogger("arxclips.analyze")

WINDOW_CHARS = 110_000  # about 28k tokens of transcript per call
SPEECH_MIN_WPS = 0.35  # below this a source is treated as gameplay/no talking


# ---------------------------------------------------------------------------
# Response models (validated after the structured call)
# ---------------------------------------------------------------------------
class _TopicOut(BaseModel):
    title: str
    first_sentence: int
    last_sentence: int
    summary: str = ""


class _ClipOut(BaseModel):
    topic: int
    first_sentence: int
    last_sentence: int
    hook_title: str = ""
    reasoning: str = ""
    hook_score: int = 15
    engagement_score: int = 15
    value_score: int = 15
    shareability_score: int = 15
    total_score: int = 60
    hook_type: str = "none"


class _AnalysisOut(BaseModel):
    summary: str = ""
    topics: List[_TopicOut]
    clips: List[_ClipOut]


class _RankOut(BaseModel):
    candidate_id: int
    score: int
    reason: str = ""


class _RerankOut(BaseModel):
    ranking: List[_RankOut]


class _KwOut(BaseModel):
    word: int
    color: str = "yellow"


class _ChipOut(BaseModel):
    start_word: int
    end_word: int
    color: str = "yellow"


class _EmojiOut(BaseModel):
    word: int
    emoji: str


class _CapClipOut(BaseModel):
    clip_id: int
    keywords: List[_KwOut] = []
    chips: List[_ChipOut] = []
    shock_words: List[int] = []
    punchline_word: int = -1
    emojis: List[_EmojiOut] = []


class _CaptionOut(BaseModel):
    clips: List[_CapClipOut]


def _clamp(v: int, lo: int, hi: int) -> int:
    return max(lo, min(hi, int(v)))


# ---------------------------------------------------------------------------
# Main entry
# ---------------------------------------------------------------------------
def analyze(
    transcript: Transcript,
    audio,
    provider: Optional[Provider],
    rule: LengthRule,
    max_clips: int = 10,
    title: str = "",
    progress=None,
) -> Analysis:
    peaks = loudness_peaks(audio) if audio is not None and len(audio) else []
    wps = len(transcript.words) / transcript.duration if transcript.duration else 0.0

    if len(transcript.words) < 25 or wps < SPEECH_MIN_WPS:
        result = loudness_clips(transcript, peaks, rule, max_clips)
        result.notes.append("Little or no talking found, so clips follow the loudest moments.")
        return result

    analysis: Optional[Analysis] = None
    note = "No language model key was found, so clips were picked by rules."
    if provider is not None:
        try:
            analysis = llm_analysis(transcript, peaks, provider, rule, max_clips, title, progress)
        except LLMError as exc:
            log.warning("Language model analysis failed: %s", exc)
            note = f"The language model failed ({exc}); clips were picked by rules."
        except Exception as exc:  # network errors, auth errors
            log.exception("Language model analysis crashed")
            note = (
                f"The language model could not be reached ({type(exc).__name__}: {str(exc)[:200]}); "
                "clips were picked by rules."
            )
    if analysis is None or not analysis.candidates:
        if analysis is not None:
            note = "The language model returned no clips; clips were picked by rules."
        analysis = rules_analysis(transcript, peaks, rule, max_clips)
        analysis.notes.append(note)
    return analysis


# ---------------------------------------------------------------------------
# Language-model path
# ---------------------------------------------------------------------------
def sentence_lines(transcript: Transcript, first: int, last: int) -> List[str]:
    lines = []
    for s in transcript.sentences[first : last + 1]:
        lines.append(f"[S{s.index} | {fmt_ts(s.start)}-{fmt_ts(s.end)} | {s.end - s.start:.1f}s] {s.text}")
    return lines


def _windows(transcript: Transcript) -> List[Tuple[int, int]]:
    out: List[Tuple[int, int]] = []
    start = 0
    size = 0
    for s in transcript.sentences:
        size += len(s.text) + 40
        if size > WINDOW_CHARS and s.index > start:
            out.append((start, s.index - 1))
            start = s.index
            size = len(s.text) + 40
    out.append((start, len(transcript.sentences) - 1))
    return out


def llm_analysis(
    transcript: Transcript,
    peaks: List[Tuple[float, float]],
    provider: Provider,
    rule: LengthRule,
    max_clips: int,
    title: str,
    progress=None,
) -> Analysis:
    windows = _windows(transcript)
    system = prompts.analysis_system(rule, max_clips if len(windows) == 1 else max(4, math.ceil(max_clips * 1.5 / len(windows))))
    topics: List[Topic] = []
    candidates: List[Candidate] = []
    summaries: List[str] = []

    for w_index, (first, last) in enumerate(windows):
        if progress:
            progress(w_index / max(1, len(windows)) * 0.8, "Finding topics and clips")
        lines = sentence_lines(transcript, first, last)
        note = ""
        if len(windows) > 1:
            note = (
                f"This is part {w_index + 1} of {len(windows)} of a long video (sentences S{first} to S{last}). "
                "Topics must cover exactly this part."
            )
        w_start = transcript.sentences[first].start
        w_end = transcript.sentences[last].end
        w_peaks = [p for p in peaks if w_start <= p[0] <= w_end]

        def validate(out: _AnalysisOut, first=first, last=last) -> None:
            if not out.topics:
                raise ValueError("topics is empty")
            bad = [
                c for c in out.clips
                if not (first <= c.first_sentence <= c.last_sentence <= last)
            ]
            if out.clips and len(bad) > len(out.clips) // 2:
                raise ValueError(
                    f"{len(bad)} clips use sentence ids outside S{first}-S{last} or have first_sentence > last_sentence"
                )

        out = call_structured(
            provider,
            system,
            prompts.analysis_user(lines, transcript.duration, peaks_text(w_peaks), title, note),
            _AnalysisOut,
            prompts.ANALYSIS_SCHEMA,
            "clip_analysis",
            validate=validate,
        )
        summaries.append(out.summary)
        w_topics = normalize_topics(out.topics, first, last)
        base = len(topics)
        for t_local, (a, b, tt) in enumerate(w_topics):
            topics.append(
                Topic(
                    index=base + t_local,
                    title=tt.title.strip() or f"Topic {base + t_local + 1}",
                    start=transcript.sentences[a].start,
                    end=transcript.sentences[b].end,
                    summary=tt.summary.strip(),
                )
            )
        for c in out.clips:
            a = _clamp(c.first_sentence, first, last)
            b = _clamp(c.last_sentence, a, last)
            topic_idx = _topic_for(w_topics, a, b, c.topic) + base
            # Keep the clip inside its topic.
            t_first, t_last = _topic_bounds(w_topics, topic_idx - base)
            a, b = max(a, t_first), min(b, t_last)
            if a > b:
                continue
            start, end = snap_to_sentences(
                transcript, transcript.sentences[a].start, transcript.sentences[b].end, rule
            )
            # Snapping may grow a clip past its topic; trim it back.
            topic = topics[topic_idx]
            if start < topic.start - 0.5 or end > topic.end + 0.5:
                start = max(start, topic.start - 0.12)
                end = min(end, topic.end + 0.35)
            if end - start < min(rule.minimum * 0.6, 10):
                continue
            hook = _clamp(c.hook_score, 0, 25)
            eng = _clamp(c.engagement_score, 0, 25)
            val = _clamp(c.value_score, 0, 25)
            share = _clamp(c.shareability_score, 0, 25)
            total = hook + eng + val + share
            candidates.append(
                Candidate(
                    start=start,
                    end=end,
                    topic_index=topic_idx,
                    title=_clean_title(c.hook_title),
                    text=_text_between(transcript, start, end),
                    reasoning=c.reasoning.strip(),
                    virality=Virality(
                        hook=hook, engagement=eng, value=val, shareability=share, total=total,
                        hook_type=c.hook_type if c.hook_type in prompts.HOOK_TYPES else "none",
                    ),
                    score=total,
                    origin="llm",
                )
            )

    candidates = dedupe(candidates)
    candidates.sort(key=lambda c: c.score, reverse=True)
    candidates = candidates[: max(max_clips + 4, max_clips)]

    if progress:
        progress(0.85, "Ranking clips against each other")
    if len(candidates) > 1:
        try:
            candidates = rerank(candidates, topics, provider)
        except Exception as exc:
            log.warning("Rerank failed, keeping first-pass order: %s", exc)
    candidates = candidates[:max_clips]
    return Analysis(
        summary=" ".join(s for s in summaries if s).strip(),
        topics=topics,
        candidates=candidates,
        provider=provider.name,
        model=provider.model,
    )


def normalize_topics(raw: Sequence[_TopicOut], first: int, last: int) -> List[Tuple[int, int, _TopicOut]]:
    """Make topics contiguous, ordered and covering [first, last]."""
    items = sorted(
        (t for t in raw if t.last_sentence >= t.first_sentence),
        key=lambda t: (t.first_sentence, t.last_sentence),
    )
    if not items:
        return [(first, last, _TopicOut(title="Whole video", first_sentence=first, last_sentence=last))]
    out: List[Tuple[int, int, _TopicOut]] = []
    cursor = first
    for t in items:
        a = max(cursor, _clamp(t.first_sentence, first, last))
        b = _clamp(t.last_sentence, first, last)
        if b < a:
            continue
        if out and a > cursor:
            # Gap: give it to the previous topic.
            pa, _, pt = out[-1]
            out[-1] = (pa, a - 1, pt)
        elif not out and a > first:
            a = first
        out.append((a, b, t))
        cursor = b + 1
    if not out:
        return [(first, last, _TopicOut(title="Whole video", first_sentence=first, last_sentence=last))]
    if cursor <= last:
        pa, _, pt = out[-1]
        out[-1] = (pa, last, pt)
    return out


def _topic_for(topics: List[Tuple[int, int, _TopicOut]], a: int, b: int, hint: int) -> int:
    if 0 <= hint < len(topics):
        ta, tb, _ = topics[hint]
        if ta <= a <= tb or ta <= b <= tb:
            return hint
    best, best_overlap = 0, -1
    for i, (ta, tb, _) in enumerate(topics):
        ov = min(b, tb) - max(a, ta) + 1
        if ov > best_overlap:
            best, best_overlap = i, ov
    return best


def _topic_bounds(topics: List[Tuple[int, int, _TopicOut]], idx: int) -> Tuple[int, int]:
    a, b, _ = topics[idx]
    return a, b


def _clean_title(title: str) -> str:
    t = (title or "").strip().strip('"').strip("'").strip()
    t = re.sub(r"#\w+", "", t).strip()
    return t[:90]


def _text_between(transcript: Transcript, start: float, end: float) -> str:
    idx = transcript.words_between(start, end)
    return " ".join(transcript.words[i].text for i in idx)


def dedupe(cands: List[Candidate], limit: float = 0.5) -> List[Candidate]:
    kept: List[Candidate] = []
    for c in sorted(cands, key=lambda x: x.score, reverse=True):
        if all(overlap((c.start, c.end), (k.start, k.end)) < limit for k in kept):
            kept.append(c)
    return kept


def rerank(candidates: List[Candidate], topics: List[Topic], provider: Provider) -> List[Candidate]:
    blocks = []
    for i, c in enumerate(candidates):
        topic = topics[c.topic_index].title if 0 <= c.topic_index < len(topics) else ""
        blocks.append(
            f"candidate_id: {i}\ntime: {fmt_ts(c.start)} - {fmt_ts(c.end)} ({c.end - c.start:.0f}s)\n"
            f"topic: {topic}\nhook_title: {c.title or '(none)'}\ntext: {c.text}"
        )
    out = call_structured(
        provider, prompts.RERANK_SYSTEM, prompts.rerank_user(blocks), _RerankOut, prompts.RERANK_SCHEMA, "clip_rerank"
    )
    seen = set()
    ranked: List[Candidate] = []
    for r in out.ranking:
        if 0 <= r.candidate_id < len(candidates) and r.candidate_id not in seen:
            seen.add(r.candidate_id)
            c = candidates[r.candidate_id].model_copy()
            c.score = _clamp(r.score, 0, 100)
            c.rank_reason = r.reason.strip()
            ranked.append(c)
    # Anything the reranker skipped keeps its first-pass score, after the ranked ones.
    for i, c in enumerate(candidates):
        if i not in seen:
            ranked.append(c)
    ranked.sort(key=lambda c: c.score, reverse=True)
    return ranked


# ---------------------------------------------------------------------------
# Rules path (no language model)
# ---------------------------------------------------------------------------
_STOP = set(
    "a an the and or but so to of in on at for with is are was were be been it its this that these those i you he she "
    "we they me him her us them my your his our their not no do does did have has had just like yeah um uh oh what "
    "if then than there here as by from up out about into over all can will would should could get got go going "
    "know think really very one gonna wanna im it's i'm don't that's".split()
)


def _tokens(text: str) -> List[str]:
    return [t for t in (normalize_token(w) for w in text.split()) if t and t not in _STOP and len(t) > 2]


def rules_topics(transcript: Transcript, block_seconds: float = 45.0) -> List[Topic]:
    """TextTiling-style split: a topic ends where neighbouring blocks stop sharing words."""
    sents = transcript.sentences
    if not sents:
        return []
    blocks: List[List[int]] = [[]]
    block_start = sents[0].start
    for s in sents:
        if s.start - block_start >= block_seconds and blocks[-1]:
            blocks.append([])
            block_start = s.start
        blocks[-1].append(s.index)
    if len(blocks) < 3:
        return [Topic(index=0, title="Whole video", start=sents[0].start, end=sents[-1].end)]
    bags = [Counter(t for i in b for t in _tokens(sents[i].text)) for b in blocks]

    def cos(a: Counter, b: Counter) -> float:
        common = set(a) & set(b)
        num = sum(a[k] * b[k] for k in common)
        den = math.sqrt(sum(v * v for v in a.values())) * math.sqrt(sum(v * v for v in b.values()))
        return num / den if den else 0.0

    sims = [cos(bags[i], bags[i + 1]) for i in range(len(bags) - 1)]
    mean = sum(sims) / len(sims)
    std = math.sqrt(sum((x - mean) ** 2 for x in sims) / len(sims)) or 1e-6
    cuts = []
    for i, v in enumerate(sims):
        left = sims[i - 1] if i > 0 else 1.0
        right = sims[i + 1] if i + 1 < len(sims) else 1.0
        if v < mean - 0.5 * std and v <= left and v <= right:
            cuts.append(i + 1)  # topic starts at block i+1
    groups: List[List[int]] = []
    prev = 0
    for c in cuts + [len(blocks)]:
        groups.append([i for b in blocks[prev:c] for i in b])
        prev = c
    topics = []
    for gi, g in enumerate(groups):
        if not g:
            continue
        words = Counter(t for i in g for t in _tokens(sents[i].text))
        top = [w for w, _ in words.most_common(3)]
        topics.append(
            Topic(
                index=len(topics),
                title=" / ".join(w.upper() for w in top) if top else f"Part {gi + 1}",
                start=sents[g[0]].start,
                end=sents[g[-1]].end,
            )
        )
    return topics


def rules_analysis(transcript: Transcript, peaks, rule: LengthRule, max_clips: int) -> Analysis:
    topics = rules_topics(transcript) or [Topic(index=0, title="Whole video", start=0.0, end=transcript.duration)]
    peak_times = [p for p, _ in peaks]
    cands: List[Candidate] = []
    sents = transcript.sentences
    for s in sents:
        start, end = snap_to_sentences(transcript, s.start, s.start + rule.ideal_min, rule)
        topic_idx = next((t.index for t in topics if t.start - 0.5 <= start <= t.end), 0)
        topic = topics[topic_idx]
        end = min(end, topic.end + 0.35)
        if end - start < rule.minimum * 0.8:
            continue
        idx = transcript.words_between(start, end)
        words = [normalize_token(transcript.words[i].text) for i in idx]
        if not words:
            continue
        power = sum(1 for w in words if w in POWER_WORDS) / len(words)
        numbers = sum(1 for w in words if any(ch.isdigit() for ch in w)) / len(words)
        first = s.text.strip()
        hook_q = 1.0 if first.endswith("?") else 0.0
        filler_start = 1.0 if normalize_token(first.split()[0] if first.split() else "") in {"so", "um", "uh", "like", "yeah", "and", "but"} else 0.0
        loud = sum(1 for p in peak_times if start <= p <= end)
        hook = _clamp(12 + 40 * power + 8 * hook_q - 6 * filler_start, 0, 25)
        engagement = _clamp(12 + 4 * loud + 30 * power, 0, 25)
        value = _clamp(12 + 60 * numbers + 10 * power, 0, 25)
        share = _clamp(10 + 3 * loud + 25 * power, 0, 25)
        total = hook + engagement + value + share
        cands.append(
            Candidate(
                start=start, end=end, topic_index=topic_idx,
                title=_rules_title(transcript, idx),
                text=" ".join(transcript.words[i].text for i in idx),
                reasoning="Picked by rules (no language model): strong words, numbers and loud moments.",
                virality=Virality(hook=hook, engagement=engagement, value=value, shareability=share, total=total,
                                  hook_type="question" if hook_q else "statement"),
                score=total, origin="heuristic",
            )
        )
    cands = dedupe(cands, limit=0.2)
    # Make sure each topic gets its best clip before filling by score.
    best_per_topic: Dict[int, Candidate] = {}
    for c in cands:
        if c.topic_index not in best_per_topic:
            best_per_topic[c.topic_index] = c
    chosen = list(best_per_topic.values())
    for c in cands:
        if len(chosen) >= max_clips:
            break
        if c not in chosen:
            chosen.append(c)
    chosen.sort(key=lambda c: c.score, reverse=True)
    return Analysis(summary="", topics=topics, candidates=chosen[:max_clips], provider="rules", model="")


def _rules_title(transcript: Transcript, idx: List[int]) -> str:
    words = [transcript.words[i].text for i in idx[:12]]
    text = " ".join(words)
    first = re.split(r"(?<=[.!?])\s", text)[0]
    return first[:60].strip()


def loudness_clips(transcript: Transcript, peaks, rule: LengthRule, max_clips: int) -> Analysis:
    duration = transcript.duration
    topics = [Topic(index=0, title="Gameplay", start=0.0, end=duration)]
    cands = []
    for t, strength in peaks:
        length = rule.ideal_min
        start = max(0.0, t - length * 0.65)
        end = min(duration, start + length)
        start = max(0.0, end - length)
        score = _clamp(int(50 + 4 * strength), 0, 95)
        cands.append(
            Candidate(
                start=round(start, 2), end=round(end, 2), topic_index=0,
                title=f"Big moment at {fmt_ts(t)[:-2]}",
                text=_text_between(transcript, start, end),
                reasoning=f"Audio jumps {strength:.0f} dB above the surrounding minute at {fmt_ts(t)}.",
                virality=Virality(hook=_clamp(score // 4, 0, 25), engagement=_clamp(score // 4, 0, 25),
                                  value=10, shareability=_clamp(score // 4, 0, 25), total=score, hook_type="none"),
                score=score, origin="loudness",
            )
        )
    cands = dedupe(cands, limit=0.3)[:max_clips]
    if not cands and duration > 0:
        length = min(duration, rule.ideal_min)
        cands = [Candidate(start=0.0, end=length, title="Opening", reasoning="No loud moments found; first section.",
                           score=40, origin="loudness")]
    return Analysis(topics=topics, candidates=cands, provider="rules")


# ---------------------------------------------------------------------------
# Caption plans
# ---------------------------------------------------------------------------
def caption_plans(
    clip_words: List[List[str]],
    clip_meta: List[Dict[str, object]],
    provider: Optional[Provider],
) -> List[CaptionPlan]:
    """One plan per clip; falls back to rules per clip on any failure."""
    plans: List[Optional[CaptionPlan]] = [None] * len(clip_words)
    if provider is not None and clip_words:
        # Batches of up to 8 clips keep each answer small.
        for start in range(0, len(clip_words), 8):
            batch = list(range(start, min(len(clip_words), start + 8)))
            payload = [
                {"id": i, "words": clip_words[i], "duration": float(clip_meta[i].get("duration", 0)),
                 "topic": clip_meta[i].get("topic", "")}
                for i in batch if clip_words[i]
            ]
            if not payload:
                continue
            try:
                out = call_structured(
                    provider, prompts.CAPTION_SYSTEM, prompts.caption_user(payload),
                    _CaptionOut, prompts.CAPTION_SCHEMA, "caption_plan",
                )
                for item in out.clips:
                    if item.clip_id in batch:
                        plans[item.clip_id] = sanitize_plan(item, len(clip_words[item.clip_id]), clip_words[item.clip_id])
            except Exception as exc:
                log.warning("Caption plan call failed, using rules: %s", exc)
    return [p if p is not None else rules_caption_plan(clip_words[i]) for i, p in enumerate(plans)]


def _single_emoji(text: str) -> str:
    t = (text or "").strip()
    if not t:
        return ""
    # Keep the first grapheme-ish cluster: base char plus joiners/variation selectors.
    out = t[0]
    for ch in t[1:]:
        if ch in ("‍", "️") or 0x1F3FB <= ord(ch) <= 0x1F3FF or out.endswith("‍"):
            out += ch
        else:
            break
    if not any(ord(c) > 0x2000 for c in out):
        return ""
    return out


def sanitize_plan(item: _CapClipOut, n_words: int, words: List[str]) -> CaptionPlan:
    used = set()

    def ok(i: int) -> bool:
        return 0 <= i < n_words and i not in used

    plan = CaptionPlan(origin="llm")
    if 0 <= item.punchline_word < n_words:
        plan.punchline = item.punchline_word
        used.add(item.punchline_word)
    for s in item.shock_words[:2]:
        if ok(s):
            plan.shock.append(s)
            used.add(s)
    for ch in sorted(item.chips, key=lambda c: c.start_word):
        a, b = ch.start_word, ch.end_word
        if not (0 <= a <= b < n_words) or b - a > 3:
            continue
        if any(i in used for i in range(a, b + 1)):
            continue
        plan.chips.append(ChipMark(start_word=a, end_word=b, color=ch.color if ch.color in prompts.CHIP_COLORS else "yellow"))
        used.update(range(a, b + 1))
    for kw in item.keywords:
        if ok(kw.word):
            plan.keywords.append(KeywordMark(word=kw.word, color=kw.color if kw.color in prompts.COLORS else "yellow"))
            used.add(kw.word)
    last_emoji = -10
    for em in sorted(item.emojis, key=lambda e: e.word)[:6]:
        e = _single_emoji(em.emoji)
        if e and 0 <= em.word < n_words and em.word - last_emoji >= 4:
            plan.emojis.append(EmojiMark(word=em.word, emoji=e))
            last_emoji = em.word
    return plan


def rules_caption_plan(words: List[str]) -> CaptionPlan:
    plan = CaptionPlan(origin="heuristic")
    used = set()
    last_kw = -5
    for i, w in enumerate(words):
        tok = normalize_token(w)
        if not tok:
            continue
        if any(ch.isdigit() for ch in tok):
            plan.keywords.append(KeywordMark(word=i, color="green" if "$" in w else "yellow"))
            used.add(i)
            last_kw = i
            continue
        if tok in POWER_WORDS or tok in NEGATIVE_WORDS or tok in POSITIVE_WORDS or tok in HYPE_WORDS:
            if i - last_kw < 4:
                continue
            color = "red" if tok in NEGATIVE_WORDS else "green" if tok in POSITIVE_WORDS else "orange" if tok in HYPE_WORDS else "yellow"
            plan.keywords.append(KeywordMark(word=i, color=color))
            used.add(i)
            last_kw = i
    # Proper nouns mid-sentence become chips (first mention only).
    seen_names = set()
    for i, w in enumerate(words):
        if i in used or i == 0:
            continue
        clean = re.sub(r"[^\w]", "", w)
        prev = words[i - 1]
        if clean and clean[0].isupper() and not re.search(r"[.!?]$", prev) and clean.lower() not in {"i", "i'm"}:
            key = clean.lower()
            if key in seen_names:
                continue
            seen_names.add(key)
            end = i
            while end + 1 < len(words) and end - i < 2:
                nxt = re.sub(r"[^\w]", "", words[end + 1])
                if nxt and nxt[0].isupper() or nxt.isdigit():
                    end += 1
                else:
                    break
            if any(j in used for j in range(i, end + 1)):
                continue
            plan.chips.append(ChipMark(start_word=i, end_word=end, color="yellow"))
            used.update(range(i, end + 1))
    # Punchline: the last number in the clip, if any.
    nums = [k.word for k in plan.keywords if any(ch.isdigit() for ch in words[k.word])]
    if nums:
        plan.punchline = nums[-1]
        plan.keywords = [k for k in plan.keywords if k.word != plan.punchline]
    last = -8
    count = 0
    for i, w in enumerate(words):
        e = lookup_emoji(w)
        if e and i - last >= 10 and count < 5:
            plan.emojis.append(EmojiMark(word=i, emoji=e))
            last = i
            count += 1
    return plan
