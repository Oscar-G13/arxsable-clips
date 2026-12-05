"""Plain data shapes shared across the pipeline (stored as JSON in the job folder)."""

from __future__ import annotations

from typing import List, Optional

from pydantic import BaseModel, Field


class Word(BaseModel):
    text: str
    start: float
    end: float
    prob: float = 1.0


class Sentence(BaseModel):
    """A run of words that ends on sentence punctuation or a long pause."""

    index: int
    start: float
    end: float
    text: str
    word_start: int  # index of the first word in Transcript.words
    word_end: int  # index one past the last word


class Transcript(BaseModel):
    language: str = ""
    duration: float = 0.0
    words: List[Word] = Field(default_factory=list)
    sentences: List[Sentence] = Field(default_factory=list)
    source: str = "whisper"  # whisper | fixture

    def words_between(self, start: float, end: float) -> List[int]:
        """Indexes of words whose midpoint falls inside [start, end]."""
        out = []
        for i, w in enumerate(self.words):
            mid = (w.start + w.end) / 2.0
            if start <= mid <= end:
                out.append(i)
        return out


class Virality(BaseModel):
    hook: int = 15
    engagement: int = 15
    value: int = 15
    shareability: int = 15
    total: int = 60
    hook_type: str = "none"


class Topic(BaseModel):
    index: int
    title: str
    start: float
    end: float
    summary: str = ""


class Candidate(BaseModel):
    """A clip the analyser proposes, before it becomes a database row."""

    start: float
    end: float
    topic_index: int = 0
    title: str = ""
    text: str = ""
    reasoning: str = ""
    virality: Virality = Field(default_factory=Virality)
    score: int = 60  # final, after rerank
    rank_reason: str = ""
    origin: str = "llm"  # llm | heuristic | loudness


class Analysis(BaseModel):
    summary: str = ""
    topics: List[Topic] = Field(default_factory=list)
    candidates: List[Candidate] = Field(default_factory=list)
    provider: str = ""
    model: str = ""
    notes: List[str] = Field(default_factory=list)


class KeywordMark(BaseModel):
    word: int  # index into the clip's word list
    color: str = "yellow"  # yellow | green | red | orange


class ChipMark(BaseModel):
    start_word: int
    end_word: int  # inclusive
    color: str = "yellow"  # yellow | green | red | orange | blue | purple


class EmojiMark(BaseModel):
    word: int
    emoji: str


class CaptionPlan(BaseModel):
    """Which words get colour, chips, shake, the giant punchline and emojis."""

    keywords: List[KeywordMark] = Field(default_factory=list)
    chips: List[ChipMark] = Field(default_factory=list)
    shock: List[int] = Field(default_factory=list)
    punchline: Optional[int] = None
    emojis: List[EmojiMark] = Field(default_factory=list)
    origin: str = "llm"  # llm | heuristic


class FramingPlan(BaseModel):
    """How a clip is cropped to 9:16."""

    layout: str  # face | action | split | fit | fill
    src_w: int
    src_h: int
    fps: float
    # Crop-x keyframes [(t, x_left)] in source pixels, clip-local time.
    keys: List[List[float]] = Field(default_factory=list)
    crop_w: int = 0
    # Split layout: facecam box in source px (x, y, w, h).
    cam_box: Optional[List[int]] = None
    # Split layout: height of the facecam panel (the gameplay panel gets the rest of 1920).
    top_h: int = 768
    reason: str = ""
