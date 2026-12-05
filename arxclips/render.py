"""Render one 1080x1920 clip: crop/layout, Comic Sticker captions, credit, brand, audio."""

from __future__ import annotations

import logging
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, List, Optional, Tuple

import cv2
import numpy as np

from .captions import CaptionStyle, StickerRenderer, brand_overlay, build_tokens, credit_overlay, paste_overlay
from .framing import TOP_PANEL, crop_x_at
from .gpu import _creationflags, encoder_name, ffmpeg_bin, video_encoder_args
from .media import FrameReader, probe
from .models import CaptionPlan, FramingPlan

log = logging.getLogger("arxclips.render")

OUT_W, OUT_H = 1080, 1920
ProgressFn = Callable[[float, str], None]


@dataclass
class RenderJob:
    src: Path
    start: float
    end: float
    plan: FramingPlan
    out: Path
    words: List[Tuple[str, float, float]]  # clip-local times
    caption_plan: Optional[CaptionPlan] = None
    captions: bool = True
    emojis: bool = True
    credit_text: str = ""
    brand_text: str = ""
    brand_logo: str = ""
    brand_position: str = "top-right"
    style: Optional[CaptionStyle] = None
    fps_cap: float = 60.0
    bitrate: str = "14M"
    loudness: float = -14.0
    thumb: Optional[Path] = None


class Composer:
    """Builds each output frame for a layout."""

    def __init__(self, plan: FramingPlan, dec_w: int, dec_h: int):
        self.plan = plan
        self.dec_w, self.dec_h = dec_w, dec_h
        self.k = dec_h / float(plan.src_h)
        self.crop_w = int(round(plan.crop_w * self.k)) if plan.crop_w else 0
        if plan.layout in ("face", "action") and self.crop_w <= 0:
            self.crop_w = min(dec_w, int(round(dec_h * 9 / 16)))
        self.caption_y: Optional[float] = None
        if plan.layout == "split":
            self.top_h = int(plan.top_h or TOP_PANEL[1])
            self.caption_y = self.top_h / float(OUT_H)
            if plan.cam_box:
                x, y, w, h = plan.cam_box
                self.cam = (int(x * self.k), int(y * self.k), max(2, int(w * self.k)), max(2, int(h * self.k)))
            else:
                self.cam = (0, 0, dec_w // 3, dec_h // 3)
            if self.crop_w <= 0:
                self.crop_w = min(dec_w, int(round(dec_h * OUT_W / float(OUT_H - self.top_h))))

    def compose(self, frame: np.ndarray, t: float) -> np.ndarray:
        layout = self.plan.layout
        if layout in ("face", "action"):
            x = int(round(crop_x_at(self.plan, t) * self.k))
            x = min(max(0, x), self.dec_w - self.crop_w)
            region = frame[:, x : x + self.crop_w]
            return _resize(region, OUT_W, OUT_H)
        if layout == "split":
            cx, cy, cw, ch = self.cam
            top = _cover(frame[cy : cy + ch, cx : cx + cw], OUT_W, self.top_h)
            x = int(round(crop_x_at(self.plan, t) * self.k))
            x = min(max(0, x), self.dec_w - self.crop_w)
            bottom = _cover(frame[:, x : x + self.crop_w], OUT_W, OUT_H - self.top_h)
            out = np.vstack([top, bottom])
            out[self.top_h - 3 : self.top_h + 3] = 0
            return out
        if layout == "fill":
            return _cover(frame, OUT_W, OUT_H)
        # fit: whole frame over a blurred, darkened fill.
        small = _cover(frame, 108, 192)
        bg = cv2.GaussianBlur(small, (0, 0), 6)
        bg = cv2.resize(bg, (OUT_W, OUT_H), interpolation=cv2.INTER_LINEAR)
        bg = (bg.astype(np.float32) * 0.55).astype(np.uint8)
        fh = int(round(self.dec_h * OUT_W / self.dec_w))
        fh = min(fh, OUT_H)
        fg = _resize(frame, OUT_W, fh)
        y0 = (OUT_H - fh) // 2
        bg[y0 : y0 + fh] = fg
        return bg


def _resize(img: np.ndarray, w: int, h: int) -> np.ndarray:
    ih, iw = img.shape[:2]
    interp = cv2.INTER_AREA if iw > w else cv2.INTER_CUBIC
    return cv2.resize(img, (w, h), interpolation=interp)


def _cover(img: np.ndarray, w: int, h: int) -> np.ndarray:
    ih, iw = img.shape[:2]
    scale = max(w / iw, h / ih)
    nw, nh = int(round(iw * scale)), int(round(ih * scale))
    r = _resize(img, nw, nh)
    x0, y0 = (nw - w) // 2, (nh - h) // 2
    return r[y0 : y0 + h, x0 : x0 + w]


def decode_size(plan: FramingPlan) -> Tuple[int, int]:
    """Decode no larger than the layout can use (saves time on 4K sources)."""
    sw, sh = plan.src_w, plan.src_h
    if plan.layout in ("face", "action", "split"):
        target_h = min(sh, 1920)
    elif plan.layout == "fill":
        target_h = min(sh, max(OUT_H, int(round(OUT_W * sh / sw))))
    else:  # fit
        target_h = min(sh, int(round(OUT_W * sh / sw)) if sw > 0 else sh)
        target_h = max(target_h, 2)
    target_h = max(2, int(target_h) // 2 * 2)
    target_w = max(2, int(round(sw * target_h / sh / 2.0)) * 2)
    return target_w, target_h


def render_clip(job: RenderJob, progress: Optional[ProgressFn] = None) -> dict:
    t_begin = time.time()
    info = probe(job.src)
    duration = max(1.0, job.end - job.start)
    fps = min(info.fps, job.fps_cap) if info.fps > 0 else 30.0
    if fps > 59 and fps < 61:
        fps = 60.0
    dec_w, dec_h = decode_size(job.plan)
    reader = FrameReader(job.src, job.start, duration, fps, width=dec_w, height=dec_h)
    composer = Composer(job.plan, dec_w, dec_h)

    captions: Optional[StickerRenderer] = None
    if job.captions and job.words:
        style = job.style or CaptionStyle()
        style.emojis = job.emojis
        captions = StickerRenderer(style)
        captions.layout(build_tokens(job.words, job.caption_plan))
    credit = credit_overlay(job.credit_text) if job.credit_text else None
    brand = brand_overlay(job.brand_text, job.brand_logo, job.brand_position)
    if credit is not None and brand is not None and job.brand_position == "top-left":
        c, a, x, y = credit
        credit = (c, a, x, brand[3] + brand[1].shape[0] + 16)

    job.out.parent.mkdir(parents=True, exist_ok=True)
    tmp_out = job.out.with_suffix(".part.mp4")
    log_file = tempfile.NamedTemporaryFile(prefix="arxclips-ffmpeg-", suffix=".log", delete=False)
    log_path = Path(log_file.name)
    cmd = [
        ffmpeg_bin(), "-hide_banner", "-loglevel", "error", "-y",
        "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{OUT_W}x{OUT_H}", "-r", f"{fps:.6f}", "-i", "-",
    ]
    if info.has_audio:
        cmd += ["-ss", f"{job.start:.3f}", "-t", f"{duration:.3f}", "-i", str(job.src)]
        cmd += ["-map", "0:v:0", "-map", "1:a:0"]
        cmd += [
            "-af", f"loudnorm=I={job.loudness:.1f}:TP=-1.5:LRA=11,aresample=48000",
            "-c:a", "aac", "-b:a", "192k", "-ac", "2",
        ]
    else:
        cmd += ["-map", "0:v:0"]
    cmd += video_encoder_args(job.bitrate)
    cmd += ["-r", f"{fps:.6f}", "-movflags", "+faststart", "-t", f"{duration:.3f}", str(tmp_out)]

    enc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=log_file, creationflags=_creationflags())
    thumb_frame = None
    thumb_at = int(reader.count * 0.35)
    written = 0
    try:
        for i, frame in enumerate(reader):
            t = i / fps
            out = composer.compose(frame, t)
            if not out.flags.writeable:
                out = out.copy()
            if captions is not None:
                captions.draw(out, t, composer.caption_y)
            paste_overlay(out, credit)
            paste_overlay(out, brand)
            if i == thumb_at:
                thumb_frame = out.copy()
            assert enc.stdin is not None
            enc.stdin.write(np.ascontiguousarray(out).tobytes())
            written += 1
            if progress and i % 15 == 0:
                progress(min(0.99, i / reader.count), "Rendering")
    except BrokenPipeError:
        pass
    finally:
        try:
            if enc.stdin:
                enc.stdin.close()
        except Exception:
            pass
        code = enc.wait()
        log_file.close()
    err = log_path.read_text(encoding="utf-8", errors="replace")[-1500:] if log_path.exists() else ""
    try:
        log_path.unlink()
    except OSError:
        pass
    if code != 0 or not tmp_out.exists():
        raise RuntimeError(f"Encoder failed ({encoder_name()}): {err.strip() or 'no output'}")
    tmp_out.replace(job.out)
    if job.thumb is not None and thumb_frame is not None:
        job.thumb.parent.mkdir(parents=True, exist_ok=True)
        cv2.imwrite(str(job.thumb), cv2.resize(thumb_frame, (360, 640), interpolation=cv2.INTER_AREA), [cv2.IMWRITE_JPEG_QUALITY, 85])
    return {
        "frames": written,
        "fps": fps,
        "seconds": round(time.time() - t_begin, 2),
        "encoder": encoder_name(),
        "layout": job.plan.layout,
    }
