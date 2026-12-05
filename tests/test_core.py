"""Unit tests for the pure parts: timing, topics, caption plans, framing maths, storage."""

from __future__ import annotations

import json

import numpy as np
import pytest

from arxclips import analyze
from arxclips.analyze import _CapClipOut, _ChipOut, _EmojiOut, _KwOut, _TopicOut, normalize_topics, sanitize_plan
from arxclips.db import Database
from arxclips.framing import ClipScan, FaceStats, cam_box_for, crop_x_at, detect_cam_window, split_top_height
from arxclips.models import FramingPlan, Transcript, Word
from arxclips.pipeline import plan_from_absolute, plan_to_absolute
from arxclips.signals import LENGTHS, length_rule, loudness_peaks, overlap, snap_to_sentences
from arxclips.transcribe import build_sentences


def make_transcript(sentences, gap=0.3, word_len=0.3):
    words, t = [], 0.5
    for s in sentences:
        for w in s.split():
            words.append(Word(text=w, start=round(t, 3), end=round(t + word_len, 3)))
            t += word_len + 0.02
        t += gap
    tr = Transcript(words=words, duration=t + 1)
    tr.sentences = build_sentences(words)
    return tr


# ---------------------------------------------------------------- sentences
def test_build_sentences_splits_on_punctuation_and_pauses():
    words = [Word(text="Hello", start=0, end=0.3), Word(text="there.", start=0.35, end=0.7),
             Word(text="Next", start=0.8, end=1.0), Word(text="bit", start=1.05, end=1.3),
             Word(text="after", start=2.5, end=2.8), Word(text="pause", start=2.85, end=3.1)]
    s = build_sentences(words)
    assert [x.text for x in s] == ["Hello there.", "Next bit", "after pause"]
    assert s[1].word_start == 2 and s[1].word_end == 4


def test_long_run_without_punctuation_is_cut():
    words = [Word(text=f"w{i}", start=i * 0.3, end=i * 0.3 + 0.25) for i in range(100)]
    s = build_sentences(words)
    assert all(x.word_end - x.word_start <= 45 for x in s)
    assert s[-1].word_end == 100


# ---------------------------------------------------------------- snapping
def test_snap_lands_on_sentence_edges_with_padding():
    tr = make_transcript([f"Sentence number {i} has five words." for i in range(40)], gap=0.6)
    rule = length_rule("auto")
    s0, s1 = tr.sentences[3], tr.sentences[12]
    start, end = snap_to_sentences(tr, s0.start + 0.4, s1.end - 0.2, rule)
    starts = [s.start for s in tr.sentences]
    ends = [s.end for s in tr.sentences]
    assert any(abs(start - (x - 0.12)) < 1e-6 for x in starts)
    assert any(abs(end - (x + 0.35)) < 1e-6 for x in ends)
    assert rule.minimum <= end - start <= rule.maximum + 1


def test_tail_pad_never_runs_into_next_word():
    tr = make_transcript([f"Sentence number {i} has five words." for i in range(40)], gap=0.1)
    start, end = snap_to_sentences(tr, 5.0, 30.0, length_rule("auto"))
    nxt = [w.start for w in tr.words if w.start >= end - 1e-6]
    assert not nxt or end <= nxt[0] + 1e-6


def test_length_presets():
    assert set(LENGTHS) == {"auto", "short", "medium", "long"}
    assert length_rule("nonsense") == LENGTHS["auto"]
    assert overlap((0, 10), (5, 15)) == pytest.approx(0.5)


# ---------------------------------------------------------------- topics
def test_normalize_topics_is_contiguous_and_covers_everything():
    raw = [
        _TopicOut(title="B", first_sentence=12, last_sentence=20, summary=""),
        _TopicOut(title="A", first_sentence=2, last_sentence=9, summary=""),
        _TopicOut(title="bad", first_sentence=30, last_sentence=25, summary=""),
    ]
    out = normalize_topics(raw, 0, 25)
    assert [t[2].title for t in out] == ["A", "B"]
    assert out[0][0] == 0 and out[-1][1] == 25
    for (a, b, _), (c, d, _) in zip(out, out[1:]):
        assert c == b + 1


def test_normalize_topics_empty_gives_whole_video():
    out = normalize_topics([], 0, 10)
    assert out[0][0] == 0 and out[0][1] == 10


def test_rules_split_finds_the_subject_change():
    a = ["Trump said the economy is great.", "Trump promised prices would drop.", "The president keeps saying it."] * 6
    b = ["Rockstar showed the GTA trailer.", "Vice City in GTA looks huge.", "Rockstar fans want the price."] * 6
    tr = make_transcript(a + b)
    topics = analyze.rules_topics(tr, block_seconds=12)
    assert len(topics) >= 2
    boundary = tr.sentences[len(a)].start
    assert any(abs(t.start - boundary) < 12 for t in topics[1:])


# ---------------------------------------------------------------- captions
def test_sanitize_plan_resolves_conflicts_and_limits():
    item = _CapClipOut(
        clip_id=0,
        keywords=[_KwOut(word=1, color="green"), _KwOut(word=3, color="purple"), _KwOut(word=99, color="red")],
        chips=[_ChipOut(start_word=1, end_word=2, color="red"), _ChipOut(start_word=5, end_word=12, color="blue")],
        shock_words=[3, 4, 6],
        punchline_word=4,
        emojis=[_EmojiOut(word=0, emoji="🤡"), _EmojiOut(word=1, emoji="🔥"), _EmojiOut(word=8, emoji="no")],
    )
    words = [f"w{i}" for i in range(20)]
    plan = sanitize_plan(item, len(words), words)
    assert plan.punchline == 4
    assert 4 not in plan.shock and len(plan.shock) <= 2
    used = [plan.punchline, *plan.shock, *[k.word for k in plan.keywords]]
    for c in plan.chips:
        used += list(range(c.start_word, c.end_word + 1))
        assert c.end_word - c.start_word < 4
    assert len(used) == len(set(used)), "a word got two treatments"
    assert all(0 <= k.word < 20 for k in plan.keywords)
    assert all(k.color in ("yellow", "green", "red", "orange") for k in plan.keywords)
    es = [e.word for e in plan.emojis]
    assert all(b - a >= 4 for a, b in zip(es, es[1:]))
    assert all(e.emoji != "no" for e in plan.emojis)


def test_rules_caption_plan_marks_names_and_numbers():
    words = "So Trump said GTA 6 will cost $70 which is insane".split()
    plan = analyze.rules_caption_plan(words)
    marked = {k.word for k in plan.keywords} | set(plan.shock) | {plan.punchline}
    for c in plan.chips:
        marked |= set(range(c.start_word, c.end_word + 1))
    assert 1 in marked  # Trump
    assert 7 in marked  # $70


def test_plan_absolute_round_trip_survives_nudges():
    from arxclips.models import CaptionPlan, ChipMark, EmojiMark, KeywordMark

    plan = CaptionPlan(keywords=[KeywordMark(word=2, color="green")], chips=[ChipMark(start_word=0, end_word=1, color="red")],
                       shock=[5], punchline=7, emojis=[EmojiMark(word=3, emoji="💸")])
    raw = json.dumps(plan_to_absolute(plan, 100))
    same = plan_from_absolute(raw, 100, 10)
    assert same.punchline == 7 and same.shock == [5] and same.keywords[0].word == 2
    # The clip now starts two words earlier: indexes shift, nothing is lost.
    earlier = plan_from_absolute(raw, 98, 12)
    assert earlier.punchline == 9 and earlier.chips[0].start_word == 2
    # The clip now starts after the chip: the chip is dropped, the rest stays.
    later = plan_from_absolute(raw, 102, 8)
    assert not later.chips and later.punchline == 5


def test_sticker_layout_groups_and_timing():
    from arxclips.captions import CaptionStyle, StickerRenderer, build_tokens
    from arxclips.models import CaptionPlan

    text = "Every single week there's a new promise and every single week it just disappears. Wild."
    ws, t = [], 0.0
    for w in text.split():
        ws.append((w, t, t + 0.25))
        t += 0.3
    r = StickerRenderer(CaptionStyle())
    groups = r.layout(build_tokens(ws, CaptionPlan(punchline=len(ws) - 1)))
    assert groups[-1].punch and [p.token.text for p in groups[-1].tokens] == ["WILD"]
    for g, nxt in zip(groups, groups[1:]):
        assert g.end <= nxt.start + 1e-6
        assert g.width <= CaptionStyle().max_width + 200
    frame = np.zeros((1920, 1080, 3), np.uint8)
    r.draw(frame, ws[3][1] + 0.2)
    assert frame.any(), "caption drew nothing"
    blank = np.zeros_like(frame)
    r.draw(blank, t + 5)
    assert not blank.any(), "caption still on screen long after the last word"


# ---------------------------------------------------------------- framing
def test_crop_x_interpolates_and_clamps():
    plan = FramingPlan(layout="face", src_w=1920, src_h=1080, fps=30, crop_w=608, keys=[[0, 100], [2, 300], [4, 5000]])
    assert crop_x_at(plan, -1) == 100
    assert crop_x_at(plan, 1) == pytest.approx(200)
    assert crop_x_at(plan, 10) == 1920 - 608


def _scan_with_still(img, scale=1.0):
    return ClipScan(src_w=int(img.shape[1] * scale), src_h=int(img.shape[0] * scale), fps=30, still=img, proc_scale=scale)


def test_detects_bordered_facecam():
    rng = np.random.default_rng(0)
    img = (rng.random((270, 480)) * 60 + 60).astype(np.uint8)  # busy game
    img[:, 300:304] = 230  # a long road edge that must not be taken for the cam
    img[20:120, 20:150] = 140  # webcam picture
    img[16:20, 16:154] = 255
    img[120:124, 16:154] = 255
    img[16:124, 16:20] = 255
    img[16:124, 150:154] = 255
    face = (65.0, 40.0, 40.0, 48.0)
    win = detect_cam_window(_scan_with_still(img), face)
    assert win is not None
    x, y, w, h = win
    assert 18 <= x <= 26 and 18 <= y <= 26
    assert 140 <= x + w <= 152 and 112 <= y + h <= 122


def test_detects_corner_facecam_without_border():
    img = np.full((270, 480), 90, np.uint8)
    img[::7, :] = 40  # stripes in the game
    img[0:110, 0:150] = 170  # cam flush in the top-left corner
    face = (50.0, 25.0, 40.0, 48.0)
    win = detect_cam_window(_scan_with_still(img), face)
    assert win is not None
    x, y, w, h = win
    assert x == 0 and y == 0 and 140 <= w <= 150 and 100 <= h <= 110


def test_no_cam_rectangle_in_plain_footage():
    img = np.full((270, 480), 100, np.uint8)
    assert detect_cam_window(_scan_with_still(img), (200.0, 100.0, 40.0, 48.0)) is None


def test_cam_crop_keeps_panel_aspect_and_stays_inside_window():
    scan = ClipScan(src_w=1920, src_h=1080, fps=30)
    fs = FaceStats(ratio=1, height_frac=0.1, cx=0.1, cy=0.1, std_x=0, std_y=0, box=(100, 80, 110, 130))
    window = (40.0, 30.0, 300.0, 300.0)
    top_h = split_top_height(window)
    assert top_h == 1080  # square cam gets a square panel
    x, y, w, h = cam_box_for(fs, scan, window, top_h)
    assert abs(w / h - 1080 / top_h) < 0.02
    assert x >= 40 and y >= 30 and x + w <= 341 and y + h <= 331
    assert split_top_height((0, 0, 1600, 900)) == 608


# ---------------------------------------------------------------- audio
def test_loudness_peaks_find_bursts_not_file_edges():
    rate = 16000
    rng = np.random.default_rng(1)
    a = (rng.normal(0, 0.02, rate * 60)).astype(np.float32)
    for at in (15, 42):
        a[at * rate : (at + 1) * rate] *= 15
    peaks = loudness_peaks(a, rate, min_gap=10)
    times = sorted(round(p[0]) for p in peaks)
    assert len(times) == 2 and abs(times[0] - 15) <= 1 and abs(times[1] - 42) <= 1


# ---------------------------------------------------------------- storage
def test_database_jobs_and_clips(tmp_path):
    db = Database(tmp_path / "t.db")
    job = db.create_job("file", "/x.mp4", {"max_clips": 3})
    assert db.get_job(job)["options"]["max_clips"] == 3
    ids = db.replace_clips(job, [
        {"start": 1, "end": 20, "orig_start": 1, "orig_end": 20, "score": 80, "virality": {"hook": 20}},
        {"start": 30, "end": 50, "orig_start": 30, "orig_end": 50, "score": 60},
    ])
    assert ids == [f"{job}-c01", f"{job}-c02"]
    db.update_clip(ids[0], selected=True, status="ready")
    c = db.get_clip(ids[0])
    assert c["selected"] is True and c["virality"]["hook"] == 20
    assert [x["id"] for x in db.clips_with_status("pending")] == [ids[1]]
    db.delete_job(job)
    assert db.get_job(job) is None and db.get_clip(ids[0]) is None


def test_cli_help_renders():
    from arxclips.cli import main

    for args in (["--help"], ["run", "--help"], ["selftest", "--help"], ["serve", "--help"]):
        with pytest.raises(SystemExit) as e:
            main(args)
        assert e.value.code == 0
