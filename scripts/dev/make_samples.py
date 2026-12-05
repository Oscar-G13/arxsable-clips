"""Build the bundled self-test samples (developer tool, Linux, needs espeak-ng and ffmpeg).

Makes, in samples/:
  selftest.mp4            2.5 min talking video: a face that moves around, three subjects
  selftest_words.json     word timings for it (so the quick self test can skip Whisper)
  selftest_gameplay.mp4   30 s top-down driving footage with a facecam in the corner
  selftest_expected.json  what the self test checks for

The LLM fixture (selftest_llm.json) is written by make_llm_fixture.py from these.
The face is NASA's public-domain astronaut portrait (scikit-image sample data).

Run:  uv run python scripts/dev/make_samples.py /path/to/astronaut.png
"""

from __future__ import annotations

import json
import math
import re
import subprocess
import sys
import tempfile
import wave
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
SAMPLES = ROOT / "samples"
VOICE = ["espeak-ng", "-v", "en-us+m3", "-s", "158", "-p", "42", "-a", "170"]
SR_OUT = 48000

SCRIPT = [
    # Subject 1: Trump
    [
        "Alright, let's talk about Trump for a second.",
        "Every single week there's a new promise, and every single week it just disappears.",
        "He said prices would drop on day one.",
        "Day one came and went, and groceries still cost more than they did last year.",
        "That's not a plan, that's a slogan.",
        "And the wild part is his supporters keep defending it like the receipts don't exist.",
        "If a president promises something on camera, we should be allowed to check it.",
        "You can't run a country on vibes and a hat.",
    ],
    # Subject 2: news media
    [
        "Now here's the part that really gets me.",
        "The news networks.",
        "CNN runs one headline, Fox runs the exact opposite headline, about the same five second clip.",
        "Neither of them shows you the full video.",
        "They cut it right before the context, and then the anchors act shocked when nobody trusts them.",
        "These networks are not selling information.",
        "They are selling outrage, because outrage gets clicks, and clicks pay the bills.",
        "If you only watch one channel, you are only getting half the story.",
    ],
    # Subject 3: GTA 6
    [
        "Okay, switching gears, because I know why most of you are here.",
        "GTA six.",
        "Rockstar has not said a price yet, but the rumors say seventy dollars for the base game.",
        "Honestly, seventy is fair for a game that took over ten years to make.",
        "What is not fair is locking half the map behind online microtransactions.",
        "The trailer broke every record on YouTube in one day.",
        "Vice City looks unbelievable.",
        "But if Rockstar gets greedy, this community will let them know.",
    ],
]

EXPECTED = {
    "min_words": 200,
    "must_hear": ["trump", "cnn", "rockstar", "vice city"],
    "subjects": {
        "trump": ["trump", "president", "slogan", "groceries"],
        "media": ["cnn", "fox", "networks", "anchors", "headline"],
        "gta": ["rockstar", "gta", "vice city", "microtransactions", "trailer"],
    },
}


# ---------------------------------------------------------------------------
# Voice and word timings
# ---------------------------------------------------------------------------
def synth(text: str, tmp: Path) -> tuple[np.ndarray, int]:
    out = tmp / "s.wav"
    subprocess.run([*VOICE, "-w", str(out), text], check=True, capture_output=True)
    with wave.open(str(out)) as w:
        sr = w.getframerate()
        data = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0
    return data, sr


def speech_bounds(x: np.ndarray, sr: int) -> tuple[int, int]:
    hop = int(sr * 0.005)
    env = np.array([np.abs(x[i : i + hop]).max() if len(x[i : i + hop]) else 0 for i in range(0, len(x), hop)])
    on = np.nonzero(env > 0.02)[0]
    if not len(on):
        return 0, len(x)
    return on[0] * hop, min(len(x), (on[-1] + 1) * hop)


def sentence_audio(sentence: str, tmp: Path):
    """Audio for one sentence plus each word's end time inside it."""
    full, sr = synth(sentence, tmp)
    a, b = speech_bounds(full, sr)
    audio = full[a:b]
    words = sentence.split()
    ends = []
    for k in range(1, len(words) + 1):
        if k == len(words):
            ends.append(len(audio) / sr)
            break
        prefix = re.sub(r"[,.!?;:]+$", "", " ".join(words[:k]))
        part, _ = synth(prefix, tmp)
        pa, pb = speech_bounds(part, sr)
        ends.append(min(len(audio) / sr, (pb - pa) / sr))
    # Keep the timings monotonic.
    for i in range(1, len(ends)):
        ends[i] = max(ends[i], ends[i - 1] + 0.06)
    ends[-1] = max(ends[-1], len(audio) / sr)
    return audio, sr, words, ends


def build_voice(tmp: Path):
    pieces, words_out = [], []
    sr = None
    t = 0.6
    topic_bounds = []
    for ti, topic in enumerate(SCRIPT):
        topic_start = t
        for si, sentence in enumerate(topic):
            audio, sr, words, ends = sentence_audio(sentence, tmp)
            start = t
            prev = 0.0
            for w, e in zip(words, ends):
                words_out.append({"text": w, "start": round(start + prev + (0.02 if prev else 0.0), 3), "end": round(start + e, 3), "prob": 0.99})
                prev = e
            pieces.append((start, audio))
            t = start + len(audio) / sr
            t += 0.34 if si < len(topic) - 1 else 0.0
        topic_bounds.append((topic_start, t))
        t += 1.25
    total = t + 0.4
    track = np.zeros(int(total * sr), dtype=np.float32)
    for start, audio in pieces:
        i = int(start * sr)
        track[i : i + len(audio)] += audio
    rng = np.random.default_rng(7)
    track += rng.normal(0, 0.0015, len(track)).astype(np.float32)  # room tone
    return track, sr, words_out, topic_bounds, total


def write_wav(path: Path, x: np.ndarray, sr: int) -> None:
    x = np.clip(x, -1, 1)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes((x * 32767).astype(np.int16).tobytes())


# ---------------------------------------------------------------------------
# Video
# ---------------------------------------------------------------------------
def encoder(path: Path, w: int, h: int, fps: int, wav: Path) -> subprocess.Popen:
    return subprocess.Popen(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{w}x{h}", "-r", str(fps),
         "-i", "-", "-i", str(wav), "-map", "0:v", "-map", "1:a", "-c:v", "libx264", "-preset", "slow", "-crf", "30",
         "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "64k", "-ar", str(SR_OUT), "-shortest", "-movflags", "+faststart", str(path)],
        stdin=subprocess.PIPE,
    )


def studio_background(w: int, h: int, hue: int, t: float, rng_seed: int) -> np.ndarray:
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    g = (0.35 + 0.65 * (1 - yy / h))[..., None]
    base = np.array(cv2.cvtColor(np.uint8([[[hue, 120, 90]]]), cv2.COLOR_HSV2BGR)[0, 0], dtype=np.float32)
    img = g * base[None, None, :]
    rng = np.random.default_rng(rng_seed)
    for _ in range(9):  # soft bokeh lights drifting slowly
        cx = (rng.uniform(0, w) + t * rng.uniform(-6, 6)) % w
        cy = rng.uniform(0, h * 0.7)
        r = rng.uniform(30, 90)
        d = np.sqrt((xx - cx) ** 2 + (yy - cy) ** 2)
        img += (np.clip(1 - d / r, 0, 1) ** 2)[..., None] * rng.uniform(25, 60)
    return np.clip(img, 0, 255).astype(np.uint8)


def talking_video(face: np.ndarray, wav: Path, duration: float, topic_bounds, out: Path) -> None:
    W, H, FPS = 1280, 720, 30
    size = 600
    person = cv2.resize(face, (size, size), interpolation=cv2.INTER_AREA)
    # Soft oval mask so it reads as a person in front of a backdrop, not a pasted square.
    mask = np.zeros((size, size), np.float32)
    cv2.ellipse(mask, (size // 2, int(size * 0.62)), (int(size * 0.47), int(size * 0.62)), 0, 0, 360, 1.0, -1)
    mask = cv2.GaussianBlur(mask, (0, 0), 18)[..., None]
    hues = [110, 165, 15]
    backgrounds = {}
    enc = encoder(out, W, H, FPS, wav)
    n = int(duration * FPS)
    for f in range(n):
        t = f / FPS
        topic = next((i for i, (a, b) in enumerate(topic_bounds) if t < b + 0.6), len(topic_bounds) - 1)
        key = (topic, int(t * 2))  # background refresh twice a second is enough
        if key not in backgrounds:
            backgrounds.clear()
            backgrounds[key] = studio_background(W, H, hues[topic], t, 100 + topic)
        frame = backgrounds[key].copy()
        cx = W / 2 + 270 * math.sin(2 * math.pi * t / 19.0 + topic * 1.3)
        cy = H - size / 2 + 40 + 10 * math.sin(2 * math.pi * t / 3.1)
        scale = 1.0 + 0.04 * math.sin(2 * math.pi * t / 7.0)
        s = int(size * scale)
        p = cv2.resize(person, (s, s))
        m = cv2.resize(mask, (s, s))[..., None]
        x0, y0 = int(cx - s / 2), int(cy - s / 2)
        xa, ya = max(0, x0), max(0, y0)
        xb, yb = min(W, x0 + s), min(H, y0 + s)
        if xb > xa and yb > ya:
            roi = frame[ya:yb, xa:xb].astype(np.float32)
            pp = p[ya - y0 : yb - y0, xa - x0 : xb - x0].astype(np.float32)
            mm = m[ya - y0 : yb - y0, xa - x0 : xb - x0]
            frame[ya:yb, xa:xb] = (roi * (1 - mm) + pp * mm).astype(np.uint8)
        enc.stdin.write(frame.tobytes())
    enc.stdin.close()
    if enc.wait() != 0:
        raise SystemExit("ffmpeg failed on the talking sample")


def gameplay_audio(duration: float, sr: int) -> np.ndarray:
    rng = np.random.default_rng(3)
    n = int(duration * sr)
    brown = np.cumsum(rng.normal(0, 1, n)).astype(np.float32)
    brown -= np.convolve(brown, np.ones(2048) / 2048, mode="same")
    brown /= np.abs(brown).max() + 1e-6
    t = np.arange(n) / sr
    engine = 0.06 * brown + 0.03 * np.sin(2 * np.pi * (70 + 8 * np.sin(2 * np.pi * t / 4)) * t)
    for at in (9.0, 21.5):  # two crashes, well above the engine bed
        i = int(at * sr)
        k = int(1.6 * sr)
        burst = rng.normal(0, 1, k).astype(np.float32) * np.exp(-np.arange(k) / (0.35 * sr))
        engine[i : i + k] += 0.75 * burst[: max(0, min(k, n - i))]
    return engine.astype(np.float32)


def gameplay_video(face: np.ndarray, wav: Path, duration: float, out: Path) -> None:
    W, H, FPS = 1280, 720, 30
    # Facecam: tight crop on the face, small and fixed in the top-left corner.
    fx, fy, fw, fh = 178, 63, 90, 113
    cxf, cyf = fx + fw / 2, fy + fh / 2
    half = 98
    cam = face[int(cyf - half) : int(cyf + half), int(cxf - half) : int(cxf + half)]
    cam = cv2.resize(cam, (186, 186), interpolation=cv2.INTER_AREA)
    rng = np.random.default_rng(11)
    cars = [{"lane": int(rng.integers(0, 4)), "y": float(rng.uniform(-H, H)), "v": float(rng.uniform(120, 420)),
             "c": tuple(int(c) for c in rng.integers(40, 255, 3))} for _ in range(9)]
    enc = encoder(out, W, H, FPS, wav)
    road_l, road_r = 360, 920
    lane_w = (road_r - road_l) / 4
    for f in range(int(duration * FPS)):
        t = f / FPS
        shake = int(6 * math.sin(t * 23)) if (8.9 < t < 10.4 or 21.4 < t < 22.9) else 0
        frame = np.zeros((H, W, 3), np.uint8)
        frame[:] = (40, 120, 50)
        # grass texture rows scrolling (global vertical motion)
        off = int(t * 520) % 40
        for y in range(-40 + off, H, 40):
            frame[max(0, y) : max(0, y + 6), :] = (36, 108, 46)
        frame[:, road_l:road_r] = (70, 70, 74)
        for k in range(1, 4):
            x = int(road_l + k * lane_w)
            for y in range(-80 + int(t * 520) % 80, H, 80):
                cv2.rectangle(frame, (x - 4, y), (x + 4, y + 40), (230, 230, 230), -1)
        for car in cars:
            car["y"] += (520 - car["v"]) / FPS
            if car["y"] > H + 120:
                car["y"] = -150
                car["lane"] = int(rng.integers(0, 4))
            x = int(road_l + (car["lane"] + 0.5) * lane_w)
            cv2.rectangle(frame, (x - 34, int(car["y"])), (x + 34, int(car["y"]) + 110), car["c"], -1)
        px = int((road_l + road_r) / 2 + 170 * math.sin(2 * math.pi * t / 5.0))
        cv2.rectangle(frame, (px - 36, 520), (px + 36, 640), (40, 40, 230), -1)
        cv2.rectangle(frame, (px - 28, 545), (px + 28, 580), (30, 30, 30), -1)
        if shake:
            frame = np.roll(frame, shake, axis=1)
        # facecam with a border, never moves
        x0, y0 = 22, 22
        cv2.rectangle(frame, (x0 - 4, y0 - 4), (x0 + 186 + 4, y0 + 186 + 4), (255, 255, 255), -1)
        frame[y0 : y0 + 186, x0 : x0 + 186] = cam
        # HUD
        cv2.putText(frame, f"{int(88 + 30 * math.sin(t)):3d} MPH", (W - 250, H - 40), cv2.FONT_HERSHEY_DUPLEX, 1.2, (255, 255, 255), 2)
        enc.stdin.write(frame.tobytes())
    enc.stdin.close()
    if enc.wait() != 0:
        raise SystemExit("ffmpeg failed on the gameplay sample")


def main() -> None:
    face_path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("/root/work/dl/img/astronaut.png")
    face = cv2.imread(str(face_path))
    if face is None:
        raise SystemExit(f"Can't read {face_path}")
    SAMPLES.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        track, sr, words, bounds, total = build_voice(tmp)
        wav = tmp / "voice.wav"
        write_wav(wav, track, sr)
        print(f"voice: {total:.1f}s, {len(words)} words, topics at {[(round(a,1), round(b,1)) for a, b in bounds]}")
        (SAMPLES / "selftest_words.json").write_text(json.dumps({"language": "en", "words": words}, indent=0), encoding="utf-8")
        talking_video(face, wav, total, bounds, SAMPLES / "selftest.mp4")

        gp_dur = 30.0
        gwav = tmp / "game.wav"
        write_wav(gwav, gameplay_audio(gp_dur, 44100), 44100)
        gameplay_video(face, gwav, gp_dur, SAMPLES / "selftest_gameplay.mp4")
    (SAMPLES / "selftest_expected.json").write_text(json.dumps(EXPECTED, indent=2), encoding="utf-8")
    for p in sorted(SAMPLES.iterdir()):
        print(f"{p.name:28s} {p.stat().st_size / 1e6:6.2f} MB")


if __name__ == "__main__":
    main()
