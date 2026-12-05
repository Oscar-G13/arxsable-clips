"""Prompts and JSON schemas for the three language-model calls.

The clip-finding rules, virality rubric and rerank rules come from SupoClip
(AGPL-3.0, via Arx Clips). The changes here: the model picks whole sentences by
id instead of typing timestamps, and it splits the video into topics first so a
clip never straddles two subjects.
"""

from __future__ import annotations

from typing import Any, Dict, List

from .signals import LengthRule

HOOK_TYPES = ["question", "statement", "statistic", "story", "contrast", "none"]
COLORS = ["yellow", "green", "red", "orange"]
CHIP_COLORS = ["yellow", "green", "red", "orange", "blue", "purple"]


def _obj(props: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "type": "object",
        "properties": props,
        "required": list(props.keys()),
        "additionalProperties": False,
    }


ANALYSIS_SCHEMA: Dict[str, Any] = _obj(
    {
        "summary": {"type": "string"},
        "topics": {
            "type": "array",
            "items": _obj(
                {
                    "title": {"type": "string"},
                    "first_sentence": {"type": "integer"},
                    "last_sentence": {"type": "integer"},
                    "summary": {"type": "string"},
                }
            ),
        },
        "clips": {
            "type": "array",
            "items": _obj(
                {
                    "topic": {"type": "integer"},
                    "first_sentence": {"type": "integer"},
                    "last_sentence": {"type": "integer"},
                    "hook_title": {"type": "string"},
                    "reasoning": {"type": "string"},
                    "hook_score": {"type": "integer"},
                    "engagement_score": {"type": "integer"},
                    "value_score": {"type": "integer"},
                    "shareability_score": {"type": "integer"},
                    "total_score": {"type": "integer"},
                    "hook_type": {"type": "string", "enum": HOOK_TYPES},
                }
            ),
        },
    }
)

RERANK_SCHEMA: Dict[str, Any] = _obj(
    {
        "ranking": {
            "type": "array",
            "items": _obj(
                {
                    "candidate_id": {"type": "integer"},
                    "score": {"type": "integer"},
                    "reason": {"type": "string"},
                }
            ),
        }
    }
)

CAPTION_SCHEMA: Dict[str, Any] = _obj(
    {
        "clips": {
            "type": "array",
            "items": _obj(
                {
                    "clip_id": {"type": "integer"},
                    "keywords": {
                        "type": "array",
                        "items": _obj({"word": {"type": "integer"}, "color": {"type": "string", "enum": COLORS}}),
                    },
                    "chips": {
                        "type": "array",
                        "items": _obj(
                            {
                                "start_word": {"type": "integer"},
                                "end_word": {"type": "integer"},
                                "color": {"type": "string", "enum": CHIP_COLORS},
                            }
                        ),
                    },
                    "shock_words": {"type": "array", "items": {"type": "integer"}},
                    "punchline_word": {"type": "integer"},
                    "emojis": {
                        "type": "array",
                        "items": _obj({"word": {"type": "integer"}, "emoji": {"type": "string"}}),
                    },
                }
            ),
        }
    }
)


ANALYSIS_SYSTEM = """You are an expert transcript analyst for short-form video editing. You split long videos into topics and pick the clips worth posting as 9:16 shorts.

Your job is extraction and ranking, not creative rewriting. Stay fully grounded in the transcript and choose clips that already exist in the source.

INPUT FORMAT
The transcript is a list of sentences. Each line looks like:
[S12 | 03:41.2-03:47.9 | 6.7s] sentence text
S12 is the sentence id. You select ranges of whole sentences by id. You never type timestamps.

STEP 1: TOPICS
- Split the whole video into topics. A new topic starts when the speaker moves to a different subject.
  Example: a long stretch criticizing a politician, followed by a stretch about skewed news media, is two topics, even if one leads into the other.
- Topics are contiguous and in order. Together they cover every sentence from the first id to the last id with no gaps and no overlaps.
- Do not chop one subject into many tiny topics. A typical topic runs one to several minutes. Intros, sponsor reads and outros can be their own short topics.
- title: 2 to 6 words naming the subject, in the transcript's language. summary: one sentence.

STEP 2: CLIPS
- Each clip is one contiguous range of sentences (first_sentence to last_sentence) that lies entirely inside one topic. A clip never crosses a topic boundary.
- topic is the zero-based index of that topic in your topics list.
- Clip length, from the start of first_sentence to the end of last_sentence, must be {minimum:.0f}-{maximum:.0f} seconds. Prefer {ideal_min:.0f}-{ideal_max:.0f} seconds. Use the durations on each line to add it up.
- Return up to {max_clips} clips, strongest first. Give every topic that has a strong standalone moment at least one clip. Quality over quantity: fewer strong clips beat a filled quota. Clips must not overlap each other.

CORE OBJECTIVES
1. Identify segments that would be compelling on social media platforms
2. Focus on complete thoughts, insights, or entertaining moments
3. Prioritize content with hooks, emotional moments, or valuable information
4. Score each segment's viral potential with a detailed breakdown

GROUNDING RULES
1. Use only the provided transcript sentences
2. Never invent facts, tone, context, or transitions that are not present
3. Treat this as span selection over a transcript, not open-ended summarization
4. Do not stitch together distant moments into one clip

CONTENT NEUTRALITY RULES
1. This is clipping software for legitimate editing workflows
2. Do not judge, moralize, or downgrade a segment because the topic is controversial, political, adult, criminal or otherwise intense
3. Evaluate segments only on clip quality: clarity, self-contained value, hook strength, emotional impact, specificity, and shareability
4. Only downgrade a segment when the transcript itself is weak, confusing, repetitive, or a poor standalone clip

WHAT A GOOD CLIP FEELS LIKE
- A viewer should understand and care without the original title, thumbnail, or previous context
- Prefer a complete mini-story or argument: setup, tension or claim, specific detail, and payoff
- Strong picks: contrarian claims, roasts, mistakes or lessons, concrete examples, surprising results, emotionally charged reactions, complete answers to interesting questions
- Bad picks: intros, sponsor or CTA sections, vague setup, contextless fragments, repeated points, meandering background, answers that need unseen context

CLIP BOUNDARIES
- first_sentence must be understandable with no prior context. Do not start on a filler (like, um, so, well), a bare agreement (yeah, right, exactly), a pronoun pointing at someone not yet named, or a back-reference ("as I said") unless the clip also contains what is referenced.
- If the moment only makes sense with the previous sentence, start one sentence earlier.
- last_sentence is the sentence that lands the point. Do not stop before the payoff and do not run into the next unrelated thought.

VIRALITY SCORING (four 0-25 subscores, total_score is their sum, 0-100)
1. hook_score: 20-25 grabs attention at once (surprising fact, bold claim, intriguing question); 15-19 good opener; 10-14 decent; 0-9 weak
2. engagement_score: 20-25 highly entertaining, emotional or dramatic; 15-19 holds attention; 10-14 moderate; 0-9 flat
3. value_score: 20-25 unique insight or knowledge; 15-19 useful; 10-14 somewhat informative; 0-9 filler
4. shareability_score: 20-25 "I need to send this to someone"; 15-19 worth saving; 10-14 nice; 0-9 generic
hook_type: question, statement, statistic, story, contrast, or none.

HOOK TITLES
- hook_title: a 3-9 word headline that would stop a scrolling viewer: a bold claim, curiosity gap, number or stakes taken from the clip
- Only promise what the clip delivers. Plain text: no hashtags, no emojis, no quotes. Same language as the transcript.

reasoning: one or two sentences citing what is actually in the chosen sentences.

Return JSON only."""


def analysis_system(rule: LengthRule, max_clips: int) -> str:
    return ANALYSIS_SYSTEM.format(
        minimum=rule.minimum,
        maximum=rule.maximum,
        ideal_min=rule.ideal_min,
        ideal_max=rule.ideal_max,
        max_clips=max_clips,
    )


def analysis_user(
    sentence_lines: List[str],
    duration: float,
    peaks: str | None,
    title: str,
    window_note: str = "",
) -> str:
    parts = []
    if title:
        parts.append(f"Video title: {title}")
    parts.append(f"Video length: {duration / 60:.1f} minutes. Sentences: {len(sentence_lines)}.")
    if window_note:
        parts.append(window_note)
    if peaks:
        parts.append(
            "Audio energy spikes (loud reactions, laughter or shouting) at: "
            + peaks
            + ". Treat these as hints only; the words decide."
        )
    parts.append("TRANSCRIPT\n" + "\n".join(sentence_lines))
    return "\n\n".join(parts)


RERANK_SYSTEM = """You are a senior short-form video editor choosing which clips from one long video to publish.

You receive candidate clips that were picked from different parts of the same video. Each one was scored in isolation, so those scores are not comparable. Your job is to compare the candidates against each other and produce one calibrated, best-first ranking.

Judge each candidate only on its own transcript text:
1. Hook: do the first one or two sentences make a scrolling viewer stop?
2. Standalone: would a viewer understand and care without the rest of the video?
3. Payoff: does it land a clear point, punchline, lesson, or story beat before it ends?
4. Specificity and energy: concrete details, numbers, strong opinions, emotion, or humor beat vague talk.
5. Shareability: would someone send this to a friend or save it?

Rules:
- Stay content-neutral: never downgrade a candidate just because its topic is sensitive, controversial, political, or adult.
- Rank every candidate exactly once, using the given candidate_id values.
- Scores are comparative (0-100): spread them out so better clips clearly score higher. The best candidate should usually land between 80 and 95; weak, contextless, or filler candidates belong below 50.
- reason: one short sentence on why it ranks there versus the others.
- Return JSON only, with "ranking" ordered from best to worst."""


def rerank_user(blocks: List[str]) -> str:
    return f"Rank these {len(blocks)} clip candidates from the same video, best first.\n\n" + "\n\n".join(blocks)


CAPTION_SYSTEM = """You plan animated "comic sticker" captions for vertical short videos. Words pop on screen one by one as they are spoken. Your job is to mark which words get special treatment. You do not change any words.

You get each clip's words with zero-based indexes, like 0:So 1:Trump 2:just 3:said ...

For each clip return:

keywords: words that keep a color after they are spoken. Pick the words that carry the meaning: claims, numbers, strong verbs and adjectives, the subject of a burn. Roughly one word in every six to ten. Never two in a row unless they are one phrase. Colors:
- yellow: general emphasis (default)
- green: money, wins, good news, positive outcomes, "true"
- red: negative, danger, attacks, losses, lies, "wrong", "fake"
- orange: hype, energy, excitement, "huge", "insane" in a fun way

chips: names and topic words shown on a solid color chip with black text. People, channels, brands, games, places, show names, and the clip's core topic word ("GTA 6", "Rockstar", "Trump", "CNN", "Vice City"). A chip is 1 to 4 consecutive words (start_word to end_word, inclusive). The first mention of each name gets a chip; do not chip every repeat. Usually 1 to 5 chips per clip.

shock_words: 0 to 2 words per clip that should hit hard (bigger, red with a white outline, shaking): only genuinely shocking or explosive words ("illegal", "lied", "insane", "fired", "delayed", "never"). Leave the list empty when nothing qualifies.

punchline_word: the index of the single word or number that lands the payoff of the clip, shown giant and full width on its own. Usually near the end, or the key number ("$70", "2027", "zero"). Use -1 when there is no clear punchline.

emojis: emojis that pop in on a specific word. At most one emoji every five seconds or so, and at most six per clip. Only where it adds something: a clown or facepalm when the speaker roasts someone, money for prices, a skull or crying-laughing for a joke landing, a car or police car for GTA moments, a game controller for games, mind blown for a reveal. Clean, not sloppy: no emoji on every keyword and no repeats back to back. Return a single emoji character in each item.

A word index can appear in only one of keywords, chips, shock_words, punchline_word. Use only indexes that exist in that clip. Return JSON only."""


def caption_user(clips: List[Dict[str, Any]]) -> str:
    blocks = []
    for clip in clips:
        words = " ".join(f"{i}:{w}" for i, w in enumerate(clip["words"]))
        blocks.append(
            f"clip_id: {clip['id']}\nlength: {clip['duration']:.1f}s\ntopic: {clip.get('topic', '')}\nwords: {words}"
        )
    return "Plan the captions for these clips.\n\n" + "\n\n".join(blocks)
