"""Write samples/selftest_llm.json: canned language-model answers for the quick self test.

They match samples/selftest_words.json sentence for sentence, so the quick self test
exercises the whole pipeline (topic split, clip clamping, rerank, caption plans)
with no API key and no network. Run after make_samples.py:

    uv run python scripts/dev/make_llm_fixture.py
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import numpy as np

from arxclips import analyze, llm
from arxclips.signals import length_rule
from arxclips.transcribe import load_fixture

ROOT = Path(__file__).resolve().parents[2]
SAMPLES = ROOT / "samples"
OUT = SAMPLES / "selftest_llm.json"


def find_sentence(transcript, needle: str) -> int:
    for s in transcript.sentences:
        if needle.lower() in s.text.lower():
            return s.index
    raise SystemExit(f"No sentence contains {needle!r}")


def main() -> None:
    words = json.loads((SAMPLES / "selftest_words.json").read_text(encoding="utf-8"))["words"]
    duration = words[-1]["end"] + 0.4
    t = load_fixture(SAMPLES / "selftest_words.json", duration)
    S = lambda needle: find_sentence(t, needle)  # noqa: E731

    topics = [
        {"title": "Trump's broken promises", "first_sentence": S("talk about Trump"), "last_sentence": S("vibes and a hat"),
         "summary": "Trump promised prices would drop on day one and they did not."},
        {"title": "News media spin", "first_sentence": S("really gets me"), "last_sentence": S("half the story"),
         "summary": "CNN and Fox cut the same clip in opposite directions and sell outrage."},
        {"title": "GTA 6 price and hype", "first_sentence": S("switching gears"), "last_sentence": S("let them know"),
         "summary": "A $70 GTA 6 is fair; locking the map behind microtransactions is not."},
    ]
    clips = [
        {"topic": 0, "first_sentence": S("talk about Trump"), "last_sentence": S("vibes and a hat"),
         "hook_title": "Trump Said Prices Would Drop On Day One", "reasoning": "Names Trump, gives a concrete broken promise and lands a one-line burn.",
         "hook_score": 20, "engagement_score": 19, "value_score": 17, "shareability_score": 19, "total_score": 75, "hook_type": "statement"},
        {"topic": 1, "first_sentence": S("The news networks"), "last_sentence": S("half the story"),
         "hook_title": "CNN And Fox Cut The Same Clip", "reasoning": "Names both networks, shows the trick, ends on a clear takeaway.",
         "hook_score": 21, "engagement_score": 20, "value_score": 20, "shareability_score": 20, "total_score": 81, "hook_type": "contrast"},
        {"topic": 2, "first_sentence": S("GTA six"), "last_sentence": S("let them know"),
         "hook_title": "Is $70 Fair For GTA 6?", "reasoning": "Price number, a strong opinion and a call out to Rockstar in under 30 seconds.",
         "hook_score": 23, "engagement_score": 22, "value_score": 20, "shareability_score": 22, "total_score": 87, "hook_type": "statistic"},
    ]
    analysis = {
        "summary": "A rant in three parts: Trump's day-one price promise, how CNN and Fox spin the same clip, and what GTA 6 should cost.",
        "topics": topics,
        "clips": clips,
    }
    rerank = {
        "ranking": [
            {"candidate_id": 0, "score": 90, "reason": "Biggest audience and a hard number in the first line."},
            {"candidate_id": 1, "score": 83, "reason": "Clear contrast that works without the rest of the video."},
            {"candidate_id": 2, "score": 74, "reason": "Strong burn, but the setup leans on context."},
        ]
    }
    data = {"clip_analysis": analysis, "clip_rerank": rerank, "ping": {"ok": True}}
    OUT.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")

    # Run the analysis with these answers to learn each clip's words, then plan captions for them.
    llm.use_fixture(OUT)
    provider = llm.get_provider()
    result = analyze.analyze(t, np.zeros(int(duration * 16000), np.float32), provider, length_rule("auto"), 4, "selftest")
    plans = []
    for cid, cand in enumerate(result.candidates):
        ws = [t.words[i].text for i in t.words_between(cand.start, cand.end)]
        norm = [re.sub(r"[^a-z0-9$]", "", w.lower()) for w in ws]

        def idx(token: str, nth: int = 0) -> int:
            hits = [i for i, w in enumerate(norm) if w == token]
            return hits[nth] if len(hits) > nth else -1

        plan = {"clip_id": cid, "keywords": [], "chips": [], "shock_words": [], "punchline_word": -1, "emojis": []}

        def kw(token, color, nth=0):
            i = idx(token, nth)
            if i >= 0:
                plan["keywords"].append({"word": i, "color": color})

        def chip(token, color, length=1):
            i = idx(token)
            if i >= 0:
                plan["chips"].append({"start_word": i, "end_word": i + length - 1, "color": color})

        def emoji(token, e, nth=0):
            i = idx(token, nth)
            if i >= 0:
                plan["emojis"].append({"word": i, "emoji": e})

        if "rockstar" in norm:  # GTA clip
            chip("gta", "orange", 2)
            chip("rockstar", "yellow")
            chip("youtube", "red")
            chip("vice", "blue", 2)
            kw("seventy", "green")
            kw("fair", "green")
            kw("microtransactions", "red")
            kw("record", "orange")
            kw("unbelievable", "orange")
            plan["shock_words"] = [idx("greedy")]
            plan["punchline_word"] = idx("seventy", 1)
            emoji("gta", "🎮")
            emoji("seventy", "💵")
            emoji("microtransactions", "🤑")
            emoji("trailer", "🔥")
            emoji("greedy", "😤")
        elif "cnn" in norm:  # media clip
            chip("cnn", "red")
            chip("fox", "blue")
            kw("opposite", "yellow")
            kw("context", "yellow")
            kw("information", "yellow")
            kw("outrage", "red")
            kw("clicks", "green", 1)
            kw("bills", "green")
            plan["shock_words"] = [idx("shocked")]
            plan["punchline_word"] = idx("half")
            emoji("networks", "📺")
            emoji("video", "✂️")
            emoji("shocked", "😱")
            emoji("outrage", "😡")
            emoji("bills", "💰")
        else:  # Trump clip
            chip("trump", "red")
            kw("prices", "green")
            kw("groceries", "red")
            kw("slogan", "red")
            kw("receipts", "yellow")
            kw("president", "orange")
            kw("check", "green")
            plan["shock_words"] = [idx("disappears")]
            plan["punchline_word"] = idx("hat")
            emoji("prices", "💸")
            emoji("slogan", "🤡")
            emoji("receipts", "🧾")
            emoji("camera", "🎥")
            emoji("hat", "🧢")
        plan["shock_words"] = [i for i in plan["shock_words"] if i >= 0]
        plans.append(plan)
        print(f"clip {cid}: {cand.start:.1f}-{cand.end:.1f} [{cand.score}] {cand.title} | {len(ws)} words")
    data["caption_plan"] = {"clips": plans}
    OUT.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
