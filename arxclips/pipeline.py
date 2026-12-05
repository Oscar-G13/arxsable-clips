"""Job pipeline: ingest -> transcribe -> topics and clips -> caption plans -> render."""

from __future__ import annotations

import json
import logging
import shutil
import time
import traceback
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from . import analyze as analyze_mod
from .captions import CaptionStyle
from .config import get_settings
from .db import Database
from .framing import plan_framing
from .ingest import Source, from_file, from_url, is_url, parse_time, trim_local
from .llm import get_provider
from .media import extract_audio, load_wav, probe
from .overlays import clip_brand, resolve_brand, resolve_credit
from .models import Analysis, CaptionPlan, ChipMark, EmojiMark, KeywordMark, Transcript
from .render import RenderJob, render_clip
from .signals import length_rule
from .transcribe import load_fixture, transcribe, unload_model

log = logging.getLogger("arxclips.pipeline")


class JobCancelled(Exception):
    pass


def job_dir(job_id: str) -> Path:
    return get_settings().data_dir / "jobs" / job_id


class Pipeline:
    def __init__(self, db: Database):
        self.db = db

    # ------------------------------------------------------------------
    def _progress(self, job_id: str, lo: float, hi: float, stage: str):
        last = [0.0]

        def fn(frac: float, message: str = "") -> None:
            now = time.time()
            if now - last[0] < 0.5 and frac < 0.999:
                return
            last[0] = now
            if self.db.get_job(job_id) is None:
                raise JobCancelled()
            self.db.update_job(job_id, stage=stage, progress=round(lo + (hi - lo) * max(0.0, min(1.0, frac)), 4), message=message or stage)

        return fn

    def _check(self, job_id: str) -> Dict[str, Any]:
        job = self.db.get_job(job_id)
        if job is None:
            raise JobCancelled()
        return job

    # ------------------------------------------------------------------
    def process_job(self, job_id: str) -> None:
        job = self._check(job_id)
        opts: Dict[str, Any] = job["options"]
        settings = get_settings()
        folder = job_dir(job_id)
        folder.mkdir(parents=True, exist_ok=True)
        self.db.update_job(job_id, status="running", stage="Getting the video", progress=0.01, error="")
        try:
            # 1. Source -------------------------------------------------------
            start = parse_time(opts.get("start"))
            end = parse_time(opts.get("end"))
            if job["source_kind"] == "url":
                src = from_url(job["source"], folder, start, end, self._progress(job_id, 0.0, 0.15, "Downloading"))
            else:
                src = from_file(Path(job["source"]), folder)
                src = trim_local(src, start, end, folder)
            info = probe(src.path)
            credit = resolve_credit(opts, job["source_kind"], src.credit if job["source_kind"] == "url" else "", settings)
            has_brand = bool(any(resolve_brand(opts, job["source_kind"], settings).values()))
            self.db.update_job(
                job_id, title=src.title or Path(job["source"]).stem, creator=src.creator or src.handle,
                credit=credit, duration=info.duration, stage="Reading the audio", progress=0.15,
            )
            (folder / "source.json").write_text(json.dumps({
                "path": str(src.path), "title": src.title, "creator": src.creator, "handle": src.handle,
                "platform": src.platform, "url": src.url, "offset": src.offset, "meta": src.meta,
            }, indent=2, default=str), encoding="utf-8")

            # 2. Transcript ---------------------------------------------------
            self._check(job_id)
            if info.has_audio:
                wav = extract_audio(src.path, folder / "audio.wav")
                audio, _ = load_wav(wav)
            else:
                import numpy as np

                audio = np.zeros(int(info.duration * 16000), dtype="float32")
            fixture = opts.get("transcript_fixture")
            if fixture:
                transcript = load_fixture(Path(fixture), info.duration)
            elif info.has_audio:
                self.db.update_job(job_id, stage="Transcribing", progress=0.16, message="Loading Whisper")
                transcript = transcribe(
                    audio, settings["whisper_model"], settings["whisper_device"],
                    opts.get("language") or settings["whisper_language"],
                    self._progress(job_id, 0.16, 0.45, "Transcribing"),
                )
                unload_model()  # hand the VRAM back (games, NVENC) until the next job
            else:
                transcript = Transcript(duration=info.duration)
            transcript.duration = info.duration
            (folder / "transcript.json").write_text(transcript.model_dump_json(indent=1), encoding="utf-8")

            # 3. Topics and clips -------------------------------------------
            self._check(job_id)
            self.db.update_job(job_id, stage="Finding topics and clips", progress=0.46, message="Asking the model")
            provider = get_provider()
            rule = length_rule(opts.get("clip_length") or settings["clip_length"])
            max_clips = int(opts.get("max_clips") or settings["max_clips"])
            analysis = analyze_mod.analyze(
                transcript, audio, provider, rule, max_clips, src.title,
                self._progress(job_id, 0.46, 0.62, "Finding topics and clips"),
            )
            min_score = int(opts.get("min_score", settings["min_score"]) or 0)
            if min_score:
                kept = [c for c in analysis.candidates if c.score >= min_score]
                analysis.candidates = kept or analysis.candidates[:1]
            (folder / "analysis.json").write_text(analysis.model_dump_json(indent=1), encoding="utf-8")

            # 4. Caption plans ----------------------------------------------
            self._check(job_id)
            self.db.update_job(job_id, stage="Planning captions", progress=0.63, message="Picking keywords, chips and emojis")
            spans = [transcript.words_between(c.start, c.end) for c in analysis.candidates]
            clip_words = [[transcript.words[i].text for i in span] for span in spans]
            meta = [
                {"duration": c.end - c.start, "topic": analysis.topics[c.topic_index].title if c.topic_index < len(analysis.topics) else ""}
                for c in analysis.candidates
            ]
            plans = analyze_mod.caption_plans(clip_words, meta, provider)

            # 5. Clip rows ----------------------------------------------------
            rows = []
            for cand, span, plan in zip(analysis.candidates, spans, plans):
                first_word = span[0] if span else 0
                rows.append({
                    "start": cand.start, "end": cand.end, "orig_start": cand.start, "orig_end": cand.end,
                    "title": cand.title, "text": cand.text, "topic_index": cand.topic_index,
                    "topic_title": analysis.topics[cand.topic_index].title if cand.topic_index < len(analysis.topics) else "",
                    "score": cand.score, "virality": cand.virality.model_dump(), "reasoning": cand.reasoning,
                    "rank_reason": cand.rank_reason, "origin": cand.origin,
                    "framing": opts.get("framing") or settings["framing"],
                    "captions": bool(opts.get("captions", settings["captions_enabled"])),
                    "emojis": bool(opts.get("emojis", settings["emojis_enabled"])),
                    "credit": bool(credit),
                    "brand": has_brand,
                    "caption_plan": json.dumps(plan_to_absolute(plan, first_word)),
                    "status": "pending",
                })
            clip_ids = self.db.replace_clips(job_id, rows)
            self.db.update_job(
                job_id, summary=analysis.summary, topics=[t.model_dump() for t in analysis.topics],
                notes=analysis.notes + ([f"Scored by {analysis.provider} {analysis.model}".strip()] if analysis.provider else []),
            )

            # 6. Render -------------------------------------------------------
            if opts.get("render", True):
                n = len(clip_ids)
                for k, clip_id in enumerate(clip_ids):
                    self._check(job_id)
                    lo = 0.65 + 0.35 * k / max(1, n)
                    hi = 0.65 + 0.35 * (k + 1) / max(1, n)
                    self.db.update_job(job_id, stage=f"Rendering clip {k + 1} of {n}", progress=lo)
                    self.render_clip_row(clip_id, self._progress(job_id, lo, hi, f"Rendering clip {k + 1} of {n}"))
            self.db.update_job(job_id, status="done", stage="Done", progress=1.0, message=f"{len(clip_ids)} clips ready")
        except JobCancelled:
            log.info("Job %s was deleted while running", job_id)
        except Exception as exc:
            log.error("Job %s failed: %s", job_id, traceback.format_exc())
            if self.db.get_job(job_id) is not None:
                self.db.update_job(job_id, status="failed", error=f"{type(exc).__name__}: {exc}"[:2000], message="Failed")

    # ------------------------------------------------------------------
    def render_clip_row(self, clip_id: str, progress=None) -> Dict[str, Any]:
        clip = self.db.get_clip(clip_id)
        if clip is None:
            raise JobCancelled()
        job = self.db.get_job(clip["job_id"])
        if job is None:
            raise JobCancelled()
        settings = get_settings()
        folder = job_dir(job["id"])
        src_info = json.loads((folder / "source.json").read_text(encoding="utf-8"))
        src = Path(src_info["path"])
        transcript = Transcript.model_validate_json((folder / "transcript.json").read_text(encoding="utf-8"))
        self.db.update_clip(clip_id, status="rendering", error="")
        try:
            start, end = float(clip["start"]), float(clip["end"])
            span = transcript.words_between(start, end)
            words = [(transcript.words[i].text, transcript.words[i].start - start, transcript.words[i].end - start) for i in span]
            plan = plan_from_absolute(clip.get("caption_plan") or "", span[0] if span else 0, len(span))
            framing = plan_framing(src, start, end - start, clip.get("framing") or "auto")
            (folder / "framing").mkdir(exist_ok=True)
            (folder / "framing" / f"{clip_id}.json").write_text(framing.model_dump_json(), encoding="utf-8")
            style = CaptionStyle(
                font=settings["caption_font"], size=int(settings["caption_font_size"]),
                y_center=float(settings["caption_y"]), tilt_deg=float(settings["caption_tilt_deg"]),
            )
            brand = clip_brand(job["options"], job["source_kind"], settings, bool(clip.get("brand", 1)))
            out = folder / "clips" / f"{clip_id}.mp4"
            thumb = folder / "thumbs" / f"{clip_id}.jpg"
            stats = render_clip(
                RenderJob(
                    src=src, start=start, end=end, plan=framing, out=out, words=words,
                    caption_plan=plan, captions=bool(clip["captions"]), emojis=bool(clip["emojis"]),
                    credit_text=job["credit"] if clip["credit"] else "",
                    brand_text=brand["text"], brand_logo=brand["logo"],
                    brand_position=settings["brand_position"], style=style,
                    fps_cap=float(settings["output_fps_cap"]), bitrate=str(settings["video_bitrate"]),
                    loudness=float(settings["loudness_lufs"]), thumb=thumb,
                ),
                progress,
            )
            self.db.update_clip(clip_id, status="ready", file=str(out), thumb=str(thumb), layout_used=framing.layout, error="")
            stats["reason"] = framing.reason
            return stats
        except JobCancelled:
            raise
        except Exception as exc:
            log.error("Clip %s failed: %s", clip_id, traceback.format_exc())
            self.db.update_clip(clip_id, status="failed", error=f"{type(exc).__name__}: {exc}"[:2000])
            raise


def plan_to_absolute(plan: CaptionPlan, first_word: int) -> Dict[str, Any]:
    """Store word indexes against the whole transcript so start/end nudges keep them."""
    return {
        "origin": plan.origin,
        "keywords": [{"word": k.word + first_word, "color": k.color} for k in plan.keywords],
        "chips": [{"start_word": c.start_word + first_word, "end_word": c.end_word + first_word, "color": c.color} for c in plan.chips],
        "shock": [s + first_word for s in plan.shock],
        "punchline": (plan.punchline + first_word) if plan.punchline is not None else None,
        "emojis": [{"word": e.word + first_word, "emoji": e.emoji} for e in plan.emojis],
    }


def plan_from_absolute(raw: str, first_word: int, n_words: int) -> CaptionPlan:
    if not raw:
        return CaptionPlan()
    try:
        data = json.loads(raw)
    except ValueError:
        return CaptionPlan()

    def local(i: Optional[int]) -> Optional[int]:
        if i is None:
            return None
        j = int(i) - first_word
        return j if 0 <= j < n_words else None

    plan = CaptionPlan(origin=data.get("origin", "llm"))
    for k in data.get("keywords", []):
        j = local(k.get("word"))
        if j is not None:
            plan.keywords.append(KeywordMark(word=j, color=k.get("color", "yellow")))
    for c in data.get("chips", []):
        a, b = local(c.get("start_word")), local(c.get("end_word"))
        if a is not None and b is not None and b >= a:
            plan.chips.append(ChipMark(start_word=a, end_word=b, color=c.get("color", "yellow")))
    plan.shock = [j for j in (local(s) for s in data.get("shock", [])) if j is not None]
    plan.punchline = local(data.get("punchline"))
    for e in data.get("emojis", []):
        j = local(e.get("word"))
        if j is not None:
            plan.emojis.append(EmojiMark(word=j, emoji=e.get("emoji", "")))
    return plan


def delete_job_files(job_id: str) -> None:
    folder = job_dir(job_id)
    if folder.is_dir():
        shutil.rmtree(folder, ignore_errors=True)
