"""Pick the 9:16 layout for a clip and plan the crop motion.

Layouts:
  face    crop follows the speaker's face (talking videos, podcasts)
  split   streamer facecam on top, gameplay below (a small fixed face in a corner)
  action  crop follows on-screen motion (gameplay with one point of interest)
  fit     whole frame over a blurred copy of itself (wide gameplay, trailers)
  fill    source is already vertical

The crop path uses SupoClip's critically damped spring with a deadzone
(build_crop_trajectory, AGPL-3.0, via Arx Clips), run per scene so a hard cut
jumps instead of panning across it.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Tuple

import cv2
import numpy as np

os.environ.setdefault("OPENCV_LOG_LEVEL", "ERROR")

from .face_detection import open_haar_cascade, open_yunet_detector
from .media import FrameReader, probe
from .models import FramingPlan

log = logging.getLogger("arxclips.framing")

SAMPLE_FPS = 4.0
PROC_W = 480
MOTION_W = 160

TOP_PANEL = (1080, 768)  # split layout facecam panel
BOTTOM_PANEL = (1080, 1152)  # split layout gameplay panel


@dataclass
class Sample:
    t: float
    faces: List[Tuple[float, float, float, float, float]]  # source px
    diff: float
    motion: Optional[np.ndarray] = None  # (mh, MOTION_W) float32


@dataclass
class ClipScan:
    src_w: int
    src_h: int
    fps: float
    samples: List[Sample] = field(default_factory=list)
    cuts: List[float] = field(default_factory=list)
    still: Optional[np.ndarray] = None  # median grey frame at PROC_W (static overlays stand out)
    proc_scale: float = 1.0  # source px per PROC px


def scan_clip(src: Path, start: float, duration: float) -> ClipScan:
    info = probe(src)
    src_w, src_h = info.display_size
    proc_h = int(round(src_h * PROC_W / src_w / 2.0)) * 2
    reader = FrameReader(src, start, duration, SAMPLE_FPS, width=PROC_W, height=proc_h, use_hwaccel=False)
    yunet = open_yunet_detector()
    haar = None if yunet else open_haar_cascade()
    scale = src_w / float(PROC_W)
    mh = int(round(MOTION_W * proc_h / PROC_W))
    scan = ClipScan(src_w=src_w, src_h=src_h, fps=info.fps, proc_scale=scale)
    stills: List[np.ndarray] = []
    prev_gray = None
    prev_small = None
    for i, frame in enumerate(reader):
        t = i / SAMPLE_FPS
        if yunet is not None:
            raw = yunet.detect(frame)
        else:
            gray_full = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            raw = [(float(x), float(y), float(w), float(h), 0.8) for (x, y, w, h) in haar.detectMultiScale(gray_full, 1.1, 5, minSize=(24, 24))]
        faces = [(x * scale, y * scale, w * scale, h * scale, s) for (x, y, w, h, s) in raw if s >= 0.6]
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        small = cv2.resize(gray, (MOTION_W, mh), interpolation=cv2.INTER_AREA).astype(np.float32)
        diff = float(np.mean(cv2.absdiff(gray, prev_gray))) if prev_gray is not None else 0.0
        motion = None
        if prev_small is not None:
            # Remove camera pans: align the previous frame by the global shift first.
            try:
                (dx, dy), _ = cv2.phaseCorrelate(prev_small, small)
            except cv2.error:
                dx, dy = 0.0, 0.0
            m = np.float32([[1, 0, dx], [0, 1, dy]])
            aligned = cv2.warpAffine(prev_small, m, (MOTION_W, mh), borderMode=cv2.BORDER_REPLICATE)
            motion = cv2.GaussianBlur(cv2.absdiff(small, aligned), (5, 5), 0)
            motion[motion < 6] = 0
        scan.samples.append(Sample(t=t, faces=faces, diff=diff, motion=motion))
        if i % 2 == 0 and len(stills) < 40:
            stills.append(gray)
        prev_gray = gray
        prev_small = small
    scan.cuts = scene_cuts([(s.t, s.diff) for s in scan.samples])
    if stills:
        scan.still = np.median(np.stack(stills), axis=0).astype(np.uint8)
    return scan


def scene_cuts(diffs: List[Tuple[float, float]]) -> List[float]:
    """Scene-cut times from frame-difference spikes (SupoClip's rule)."""
    if len(diffs) < 3:
        return []
    vals = [d for _, d in diffs]
    mean = sum(vals) / len(vals)
    std = (sum((v - mean) ** 2 for v in vals) / len(vals)) ** 0.5
    threshold = max(14.0, mean + 3.5 * std)
    cuts: List[float] = []
    for i, (t, d) in enumerate(diffs):
        if d <= threshold:
            continue
        if (i == 0 or d >= diffs[i - 1][1]) and (i == len(diffs) - 1 or d >= diffs[i + 1][1]):
            cuts.append(t)
    return cuts


# ---------------------------------------------------------------------------
# Layout decision
# ---------------------------------------------------------------------------
@dataclass
class FaceStats:
    ratio: float  # share of samples with a face
    height_frac: float  # median main-face height / frame height
    cx: float  # median centre x (0-1)
    cy: float
    std_x: float
    std_y: float
    box: Tuple[float, float, float, float]  # median main face box, px


def face_stats(scan: ClipScan) -> Optional[FaceStats]:
    mains = []
    for s in scan.samples:
        if s.faces:
            mains.append(max(s.faces, key=lambda f: f[2] * f[3]))
    if not scan.samples or not mains:
        return None
    arr = np.array([m[:4] for m in mains], dtype=np.float64)
    cx = (arr[:, 0] + arr[:, 2] / 2) / scan.src_w
    cy = (arr[:, 1] + arr[:, 3] / 2) / scan.src_h
    return FaceStats(
        ratio=len(mains) / len(scan.samples),
        height_frac=float(np.median(arr[:, 3])) / scan.src_h,
        cx=float(np.median(cx)),
        cy=float(np.median(cy)),
        std_x=float(np.std(cx)),
        std_y=float(np.std(cy)),
        box=tuple(float(v) for v in np.median(arr, axis=0)),
    )


def is_facecam(fs: FaceStats) -> bool:
    in_corner_x = fs.cx < 0.34 or fs.cx > 0.66
    in_corner_y = fs.cy < 0.42 or fs.cy > 0.58
    return fs.height_frac < 0.17 and in_corner_x and in_corner_y and fs.std_x < 0.03 and fs.std_y < 0.03


def motion_profile(scan: ClipScan, mask_box: Optional[Tuple[float, float, float, float]] = None) -> List[Optional[np.ndarray]]:
    """Per-sample column energy (length MOTION_W), optionally ignoring a box."""
    out: List[Optional[np.ndarray]] = []
    for s in scan.samples:
        if s.motion is None:
            out.append(None)
            continue
        m = s.motion
        if mask_box is not None:
            m = m.copy()
            sx = MOTION_W / scan.src_w
            x, y, w, h = mask_box
            m[int(y * sx) : int((y + h) * sx) + 1, int(x * sx) : int((x + w) * sx) + 1] = 0
        out.append(m.sum(axis=0))
    return out


def motion_concentration(profiles: List[Optional[np.ndarray]], window_frac: float) -> Tuple[float, float]:
    """(share of motion inside the best fixed window, mean motion energy)."""
    valid = [p for p in profiles if p is not None]
    if not valid:
        return 0.0, 0.0
    total = np.sum(valid, axis=0)
    energy = float(total.sum()) / len(valid)
    if total.sum() <= 0:
        return 0.0, 0.0
    win = max(1, int(round(window_frac * MOTION_W)))
    csum = np.concatenate([[0.0], np.cumsum(total)])
    best = max(csum[i + win] - csum[i] for i in range(0, MOTION_W - win + 1))
    return float(best / total.sum()), energy


def choose_layout(scan: ClipScan, requested: str = "auto") -> Tuple[str, str, Optional[FaceStats]]:
    """(layout, reason, face stats)."""
    vertical = scan.src_h >= scan.src_w * 1.2
    fs = face_stats(scan)
    if requested in ("face", "action", "split", "fit"):
        if requested == "split" and (fs is None):
            return "action", "Split asked for, but no facecam was found, so the crop follows the action.", fs
        return requested, "Chosen in the review screen.", fs
    if vertical:
        return "fill", "The source is already vertical.", fs
    if fs and fs.ratio >= 0.4:
        if is_facecam(fs):
            return "split", "Small fixed face in a corner looks like a facecam: facecam on top, gameplay below.", fs
        if fs.height_frac >= 0.09:
            return "face", "A face is on screen most of the clip, so the crop follows it.", fs
    crop_frac = (scan.src_h * 9 / 16) / scan.src_w
    share, energy = motion_concentration(motion_profile(scan), crop_frac)
    if energy > 50 and share >= 0.55:
        return "action", f"Most movement ({share:.0%}) stays in one area, so the crop follows it.", fs
    return "fit", "Action is spread across the frame, so the whole shot is kept over a blurred fill.", fs


# ---------------------------------------------------------------------------
# Trajectories
# ---------------------------------------------------------------------------
def _median_filter(values: List[float], window: int = 3) -> List[float]:
    if window <= 1 or len(values) < window:
        return list(values)
    half = window // 2
    out: List[float] = []
    for i in range(len(values)):
        seg = sorted(values[max(0, i - half) : min(len(values), i + half + 1)])
        out.append(seg[len(seg) // 2])
    return out


def _smooth(values: List[float], window: int = 5) -> List[float]:
    if window <= 1 or len(values) < 3:
        return list(values)
    half = window // 2
    out = []
    for i in range(len(values)):
        seg = values[max(0, i - half) : min(len(values), i + half + 1)]
        out.append(sum(seg) / len(seg))
    return out


def build_crop_trajectory(
    track: List[Tuple[float, Optional[float]]],
    width: int,
    crop_w: int,
    *,
    deadzone_frac: float = 0.05,
    smooth_time: float = 0.9,
    max_pan_speed_frac: float = 0.4,
) -> List[Tuple[float, float]]:
    """SupoClip's SmoothDamp crop path: [(t, crop_left_x)] or [] if too sparse."""
    if not track:
        return []
    max_x = max(0, width - crop_w)
    if max_x <= 0:
        return [(track[0][0], 0.0)]
    centers: List[Optional[float]] = [c for _, c in track]
    times = [t for t, _ in track]
    detected = sum(1 for c in centers if c is not None)
    if detected < max(2, len(centers) // 5):
        return []
    last: Optional[float] = None
    for i in range(len(centers)):
        if centers[i] is None:
            centers[i] = last
        else:
            last = centers[i]
    last = None
    for i in range(len(centers) - 1, -1, -1):
        if centers[i] is None:
            centers[i] = last
        else:
            last = centers[i]
    desired = [min(max(float(c) - crop_w / 2.0, 0.0), float(max_x)) for c in centers]  # type: ignore[arg-type]
    desired = _median_filter(desired, 3)
    deadzone = max(2.0, crop_w * deadzone_frac)
    max_speed = max(1.0, width * max_pan_speed_frac)
    smooth_time = max(0.05, smooth_time)
    omega = 2.0 / smooth_time
    targets: List[float] = []
    anchor = desired[0]
    for d in desired:
        if d - anchor > deadzone:
            anchor = d - deadzone
        elif anchor - d > deadzone:
            anchor = d + deadzone
        targets.append(anchor)
    eased: List[float] = []
    cur = float(targets[0])
    vel = 0.0
    for i, tgt in enumerate(targets):
        dt = (times[i] - times[i - 1]) if i > 0 else 0.0
        if dt <= 0:
            eased.append(cur)
            continue
        x = omega * dt
        exp_factor = 1.0 / (1.0 + x + 0.48 * x * x + 0.235 * x * x * x)
        change = cur - tgt
        max_change = max_speed * smooth_time
        change = max(-max_change, min(change, max_change))
        adj_target = cur - change
        temp = (vel + omega * change) * dt
        vel = (vel - omega * temp) * exp_factor
        out = adj_target + (change + temp) * exp_factor
        if (tgt - cur > 0) == (out > tgt):
            out = tgt
            vel = (out - tgt) / dt
        cur = min(max(out, 0.0), float(max_x))
        eased.append(cur)
    eased = _smooth(eased, 5)
    return [(times[i], round(eased[i], 2)) for i in range(len(eased))]


def _segments(times: List[float], cuts: List[float]) -> List[Tuple[int, int]]:
    """Index ranges [a, b) between scene cuts."""
    bounds = [0]
    for c in cuts:
        idx = next((i for i, t in enumerate(times) if t >= c), None)
        if idx is not None and idx - bounds[-1] >= 1:
            bounds.append(idx)
    bounds.append(len(times))
    return [(bounds[i], bounds[i + 1]) for i in range(len(bounds) - 1) if bounds[i + 1] > bounds[i]]


def face_track(scan: ClipScan) -> List[Tuple[float, Optional[float]]]:
    """Face centre x per sample, sticking with the same person between samples."""
    track: List[Tuple[float, Optional[float]]] = []
    prev: Optional[float] = None
    for s in scan.samples:
        if not s.faces:
            track.append((s.t, None))
            continue
        if prev is None:
            f = max(s.faces, key=lambda f: f[2] * f[3])
        else:
            # Prefer the face near the last one unless another is much bigger.
            def cost(f):
                cx = f[0] + f[2] / 2
                return abs(cx - prev) / scan.src_w - 0.5 * (f[2] * f[3]) / (scan.src_w * scan.src_h) * 10

            f = min(s.faces, key=cost)
        cx = f[0] + f[2] / 2
        prev = cx
        track.append((s.t, cx))
    return track


def action_track(scan: ClipScan, crop_w_src: int, mask_box=None) -> List[Tuple[float, Optional[float]]]:
    profiles = motion_profile(scan, mask_box)
    win = max(1, int(round(crop_w_src / scan.src_w * MOTION_W)))
    xs = np.arange(MOTION_W)
    prior = 1.0 - 0.35 * np.abs((xs + 0.5) / MOTION_W - 0.5) * 2
    track: List[Tuple[float, Optional[float]]] = []
    for s, p in zip(scan.samples, profiles):
        if p is None or p.sum() < 30:
            track.append((s.t, None))
            continue
        weighted = np.convolve(p, np.ones(win), mode="same") * prior
        cx_small = float(np.argmax(weighted)) + 0.5
        track.append((s.t, cx_small / MOTION_W * scan.src_w))
    return track


def plan_trajectory(scan: ClipScan, track, crop_w: int, smooth_time: float, deadzone: float) -> List[List[float]]:
    times = [t for t, _ in track]
    keys: List[List[float]] = []
    center = (scan.src_w - crop_w) / 2.0
    last_x = center
    for a, b in _segments(times, scan.cuts):
        seg = [(t - 0.0, c) for t, c in track[a:b]]
        path = build_crop_trajectory(seg, scan.src_w, crop_w, smooth_time=smooth_time, deadzone_frac=deadzone)
        if not path:
            # No signal in this scene: hold where we were (or centre after a cut).
            x = last_x if a == 0 else center
            path = [(times[a], x), (times[b - 1], x)]
        if keys:
            # Hard cut: hold the old position until the cut, then jump.
            keys.append([max(keys[-1][0], path[0][0] - 1e-3), keys[-1][1]])
        for t, x in path:
            keys.append([round(t, 3), round(float(x), 1)])
        last_x = path[-1][1]
    # Drop keyframes that do not move (keeps the JSON small).
    pruned: List[List[float]] = []
    for k in keys:
        if len(pruned) >= 2 and abs(pruned[-1][1] - k[1]) < 0.5 and abs(pruned[-2][1] - k[1]) < 0.5:
            pruned[-1] = k
        else:
            pruned.append(k)
    return pruned


def _edge_continuity(edges: np.ndarray, axis: int, lo: int, hi: int, band: Tuple[int, int]) -> List[Tuple[int, float]]:
    """For each column (axis=1) or row (axis=0) in [lo, hi): share of the band that is a strong edge."""
    out = []
    b0, b1 = band
    if b1 - b0 < 6:
        return out
    n = edges.shape[1] if axis == 1 else edges.shape[0]
    for i in range(max(0, lo), min(n, hi)):
        if axis == 1:
            seg = edges[b0:b1, max(0, i - 1) : i + 2].max(axis=1)
        else:
            seg = edges[max(0, i - 1) : i + 2, b0:b1].max(axis=0)
        out.append((i, float(np.mean(seg))))
    return out


def detect_cam_window(scan: ClipScan, face_box: Tuple[float, float, float, float]) -> Optional[Tuple[float, float, float, float]]:
    """Find the webcam overlay's rectangle around a facecam face (source px).

    Streamer facecams sit on top of the game as a fixed rectangle, so in the
    median frame their four sides are long straight edges that meet at the
    corners. Candidate lines are collected on each side of the face, then the
    rectangle whose four sides are most continuous end to end wins. Lines in
    the webcam picture (hair, shoulders) or in the game (road edges) rarely
    form a closed rectangle around the face. A side on the frame edge counts.
    Returns None when no rectangle is convincing.
    """
    if scan.still is None:
        return None
    k = scan.proc_scale
    img = scan.still
    H, W = img.shape
    fx, fy, fw, fh = (v / k for v in face_box)
    gx = np.abs(cv2.Sobel(img, cv2.CV_32F, 1, 0, ksize=3))
    gy = np.abs(cv2.Sobel(img, cv2.CV_32F, 0, 1, ksize=3))
    ex = (gx > 60).astype(np.float32)
    ey = (gy > 60).astype(np.float32)
    row_band = (int(max(0, fy - 0.1 * fh)), int(min(H, fy + 1.1 * fh)))
    col_band = (int(max(0, fx - 0.1 * fw)), int(min(W, fx + 1.1 * fw)))

    def cands(edges, axis, lo, hi, band, border: Optional[int]) -> List[int]:
        scored = [(i, c) for i, c in _edge_continuity(edges, axis, int(lo), int(hi), band) if c >= 0.6]
        # Keep local maxima only, best 6.
        keep = []
        for i, c in sorted(scored, key=lambda x: -x[1]):
            if all(abs(i - j) > 2 for j in keep):
                keep.append(i)
            if len(keep) >= 6:
                break
        if border is not None:
            keep.append(border)
        return keep

    lefts = cands(ex, 1, fx - 2.8 * fw, fx - 0.12 * fw, row_band, 0 if fx - 2.8 * fw <= 2 else None)
    rights = cands(ex, 1, fx + 1.12 * fw, fx + 3.8 * fw, row_band, W - 1 if fx + 3.8 * fw >= W - 3 else None)
    tops = cands(ey, 0, fy - 2.2 * fh, fy - 0.08 * fh, col_band, 0 if fy - 2.2 * fh <= 2 else None)
    bottoms = cands(ey, 0, fy + 1.1 * fh, fy + 3.4 * fh, col_band, H - 1 if fy + 3.4 * fh >= H - 3 else None)
    if not (lefts and rights and tops and bottoms):
        return None

    def side(edges, axis, pos, a, b, limit) -> float:
        if pos <= 0 or pos >= limit - 1:
            return 1.0  # frame edge
        a, b = int(a) + 2, int(b) - 1
        if b - a < 4:
            return 0.0
        if axis == 1:
            seg = edges[a:b, max(0, pos - 1) : pos + 2].max(axis=1)
        else:
            seg = edges[max(0, pos - 1) : pos + 2, a:b].max(axis=0)
        return float(np.mean(seg))

    best, best_score = None, 0.0
    for l in lefts:
        for r in rights:
            for t in tops:
                for b in bottoms:
                    real = sum(1 for v, lim in ((l, W), (r, W), (t, H), (b, H)) if 0 < v < lim - 1)
                    if real < 2:
                        continue  # the whole frame is not a webcam
                    sc = (side(ex, 1, l, t, b, W) + side(ex, 1, r, t, b, W)
                          + side(ey, 0, t, l, r, H) + side(ey, 0, b, l, r, H)) / 4.0
                    # Prefer the tighter rectangle when two score the same (inner edge of a border).
                    sc -= 0.0005 * ((r - l) + (b - t)) / max(1.0, fw)
                    if sc > best_score:
                        best, best_score = (l, r, t, b), sc
    if best is None or best_score < 0.8:
        return None
    left, right, top, bottom = best
    inset = 2  # step inside the border line itself
    x0, x1 = left + (inset if left > 0 else 0), right - (inset if right < W - 1 else 0)
    y0, y1 = top + (inset if top > 0 else 0), bottom - (inset if bottom < H - 1 else 0)
    if x1 - x0 < fw * 1.1 or y1 - y0 < fh * 1.1:
        return None
    return (x0 * k, y0 * k, (x1 - x0) * k, (y1 - y0) * k)


def cam_window_for(fs: FaceStats, scan: ClipScan) -> Tuple[Tuple[float, float, float, float], bool]:
    """(webcam rectangle in source px, whether it was detected rather than guessed)."""
    found = detect_cam_window(scan, fs.box)
    if found is not None:
        return found, True
    x, y, w, h = fs.box
    bw, bh = w * 2.6, h * 2.3
    cx, cy = x + w / 2, y + h / 2 + h * 0.2
    x0 = min(max(0.0, cx - bw / 2), scan.src_w - bw)
    y0 = min(max(0.0, cy - bh / 2), scan.src_h - bh)
    return (x0, y0, min(bw, scan.src_w), min(bh, scan.src_h)), False


def split_top_height(window: Tuple[float, float, float, float]) -> int:
    """Facecam panel height: follow the webcam's own shape (square cams get a taller
    panel so heads aren't cut), between 16:9 and 1:1 of the 1080 width."""
    _, _, ww, wh = window
    aspect = min(16 / 9, max(1.0, ww / max(1.0, wh)))
    return int(round(1080 / aspect / 2.0)) * 2


def cam_box_for(fs: FaceStats, scan: ClipScan, window: Optional[Tuple[float, float, float, float]] = None, top_h: int = TOP_PANEL[1]) -> List[int]:
    """The part of the webcam shown in the top panel: the panel's aspect, inside the
    webcam window, framed on the face (face in the upper middle)."""
    if window is None:
        window, _ = cam_window_for(fs, scan)
    wx, wy, ww, wh = window
    fx, fy, fw, fh = fs.box
    aspect = TOP_PANEL[0] / float(top_h)
    if ww / wh > aspect:
        bh, bw = wh, wh * aspect
    else:
        bw, bh = ww, ww / aspect
    cx = fx + fw / 2
    cy = fy + fh * 0.4  # face boxes stop at the forehead; leave room for hair
    x0 = min(max(wx, cx - bw / 2), wx + ww - bw)
    y0 = min(max(wy, cy - bh * 0.42), wy + wh - bh)
    return [int(round(x0)), int(round(y0)), max(2, int(round(bw))), max(2, int(round(bh)))]


def plan_framing(src: Path, start: float, duration: float, requested: str = "auto", scan: Optional[ClipScan] = None) -> FramingPlan:
    scan = scan or scan_clip(src, start, duration)
    layout, reason, fs = choose_layout(scan, requested)
    plan = FramingPlan(layout=layout, src_w=scan.src_w, src_h=scan.src_h, fps=scan.fps, reason=reason)
    if layout == "face":
        crop_w = int(round(scan.src_h * 9 / 16 / 2.0)) * 2
        crop_w = min(crop_w, scan.src_w)
        plan.crop_w = crop_w
        plan.keys = plan_trajectory(scan, face_track(scan), crop_w, smooth_time=0.9, deadzone=0.05)
    elif layout == "action":
        crop_w = min(scan.src_w, int(round(scan.src_h * 9 / 16 / 2.0)) * 2)
        plan.crop_w = crop_w
        plan.keys = plan_trajectory(scan, action_track(scan, crop_w), crop_w, smooth_time=1.3, deadzone=0.08)
    elif layout == "split":
        if fs is None:
            plan.layout = "action"
            return plan_framing(src, start, duration, "action", scan)
        window, detected = cam_window_for(fs, scan)
        plan.top_h = split_top_height(window)
        plan.cam_box = cam_box_for(fs, scan, window, plan.top_h)
        plan.reason += " Webcam edges found." if detected else " Webcam edges not found; framed around the face."
        aspect = BOTTOM_PANEL[0] / float(1920 - plan.top_h)
        crop_w = min(scan.src_w, int(round(scan.src_h * aspect / 2.0)) * 2)
        plan.crop_w = crop_w
        track = action_track(scan, crop_w, mask_box=window)
        plan.keys = plan_trajectory(scan, track, crop_w, smooth_time=1.4, deadzone=0.08)
        # Keep the webcam out of the gameplay panel when the frame is wide enough.
        wx, _, ww, _ = window
        lo, hi = 0.0, float(scan.src_w - crop_w)
        margin = 0.025 * scan.src_w  # the webcam's frame or border sits just outside its picture
        if wx + ww / 2 < scan.src_w / 2 and scan.src_w - (wx + ww) >= crop_w:
            lo = min(wx + ww + margin, hi)
        elif wx + ww / 2 >= scan.src_w / 2 and wx >= crop_w:
            hi = max(wx - margin - crop_w, lo)
        if lo > 0 or hi < scan.src_w - crop_w:
            plan.keys = [[k[0], min(max(k[1], lo), hi)] for k in plan.keys] or [[0.0, (lo + hi) / 2]]
    return plan


def crop_x_at(plan: FramingPlan, t: float) -> float:
    keys = plan.keys
    max_x = max(0, plan.src_w - plan.crop_w)
    if not keys:
        return max_x / 2.0
    if t <= keys[0][0]:
        x = keys[0][1]
    elif t >= keys[-1][0]:
        x = keys[-1][1]
    else:
        lo, hi = 0, len(keys) - 1
        while hi - lo > 1:
            mid = (lo + hi) // 2
            if keys[mid][0] <= t:
                lo = mid
            else:
                hi = mid
        t0, x0 = keys[lo]
        t1, x1 = keys[hi]
        x = x0 + (x1 - x0) * ((t - t0) / (t1 - t0) if t1 > t0 else 0.0)
    return float(min(max(x, 0.0), max_x))
