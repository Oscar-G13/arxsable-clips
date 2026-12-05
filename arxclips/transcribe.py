"""Speech to text with word timings (faster-whisper on the GPU)."""

from __future__ import annotations

import json
import logging
import re
import threading
from pathlib import Path
from typing import Callable, List, Optional

import numpy as np

from .gpu import add_cuda_dll_dirs, cuda_device_count
from .models import Sentence, Transcript, Word

log = logging.getLogger("arxclips.transcribe")

ProgressFn = Callable[[float, str], None]

_model_lock = threading.Lock()
_model_cache: dict = {}

SENTENCE_END = re.compile(r"[.!?…]+[\"')\]]*$")
PAUSE_SPLIT = 0.9  # seconds of silence that also ends a sentence
MAX_SENTENCE_WORDS = 45


def pick_device(setting: str) -> tuple[str, str]:
    """(device, compute_type) for the whisper_device setting."""
    if setting == "cpu":
        return "cpu", "int8"
    if setting in ("cuda", "auto") and cuda_device_count() > 0:
        return "cuda", "float16"
    if setting == "cuda":
        raise RuntimeError("whisper_device is 'cuda' but no CUDA device is visible.")
    return "cpu", "int8"


def load_model(name: str, device_setting: str = "auto"):
    add_cuda_dll_dirs()
    device, compute_type = pick_device(device_setting)
    key = (name, device, compute_type)
    with _model_lock:
        if key not in _model_cache:
            from faster_whisper import WhisperModel

            log.info("Loading Whisper %s on %s (%s)", name, device, compute_type)
            _model_cache.clear()  # one model in VRAM at a time
            _model_cache[key] = WhisperModel(name, device=device, compute_type=compute_type)
        return _model_cache[key], device


def unload_model() -> None:
    with _model_lock:
        _model_cache.clear()


def transcribe(
    audio: np.ndarray,
    model_name: str = "large-v3",
    device_setting: str = "auto",
    language: str = "",
    progress: Optional[ProgressFn] = None,
) -> Transcript:
    from faster_whisper import BatchedInferencePipeline

    model, device = load_model(model_name, device_setting)
    duration = float(len(audio)) / 16000.0
    kwargs = dict(
        word_timestamps=True,
        vad_filter=True,
        language=language or None,
        beam_size=5,
        condition_on_previous_text=False,
    )
    if device == "cuda":
        pipeline = BatchedInferencePipeline(model=model)
        segments, info = pipeline.transcribe(audio, batch_size=8, **kwargs)
    else:
        segments, info = model.transcribe(audio, **kwargs)

    words: List[Word] = []
    for seg in segments:
        for w in seg.words or []:
            text = (w.word or "").strip()
            if not text:
                continue
            words.append(Word(text=text, start=float(w.start), end=float(w.end), prob=float(w.probability or 0.0)))
        if progress and duration > 0:
            progress(min(0.99, float(seg.end) / duration), "Transcribing")
    words = clean_words(words)
    transcript = Transcript(language=str(info.language or ""), duration=duration, words=words, source="whisper")
    transcript.sentences = build_sentences(words)
    return transcript


def clean_words(words: List[Word]) -> List[Word]:
    """Fix overlaps and zero-length words so caption timing never jumps backwards."""
    out: List[Word] = []
    for w in words:
        start, end = w.start, max(w.end, w.start + 0.04)
        if out and start < out[-1].end:
            start = out[-1].end
            end = max(end, start + 0.04)
        out.append(Word(text=w.text, start=round(start, 3), end=round(end, 3), prob=w.prob))
    return out


def build_sentences(words: List[Word]) -> List[Sentence]:
    sentences: List[Sentence] = []
    begin = 0
    for i, w in enumerate(words):
        last = i == len(words) - 1
        gap = (words[i + 1].start - w.end) if not last else 0.0
        count = i - begin + 1
        ends = bool(SENTENCE_END.search(w.text)) or gap >= PAUSE_SPLIT or count >= MAX_SENTENCE_WORDS
        if ends or last:
            chunk = words[begin : i + 1]
            sentences.append(
                Sentence(
                    index=len(sentences),
                    start=chunk[0].start,
                    end=chunk[-1].end,
                    text=" ".join(x.text for x in chunk),
                    word_start=begin,
                    word_end=i + 1,
                )
            )
            begin = i + 1
    return sentences


def load_fixture(path: Path, duration: float) -> Transcript:
    """Word timings from a JSON file (tests and the bundled sample)."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    words = clean_words([Word(**w) for w in data["words"]])
    t = Transcript(language=data.get("language", "en"), duration=duration, words=words, source="fixture")
    t.sentences = build_sentences(words)
    return t


def speech_density(transcript: Transcript) -> float:
    """Words per second over the whole source."""
    if transcript.duration <= 0:
        return 0.0
    return len(transcript.words) / transcript.duration
