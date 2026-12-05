"""Comic Sticker captions.

Every word pops on as it is spoken: heavy condensed uppercase, white fill,
thick black outline and a hard black drop shadow. The word being spoken is
yellow (#FFE14A) and settles to white (or to its keyword colour). Names and
topic words sit on solid colour chips with black text. Shock words are bigger,
red with a white outline, and shake. The punchline word fills the width on its
own. Emojis pop in on cue, at most one per beat. Groups of one or two lines
alternate a slight tilt and sit in the lower third.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .config import FONTS_DIR
from .models import CaptionPlan

YELLOW = (0xFF, 0xE1, 0x4A)
GREEN = (0x3D, 0xF5, 0x8A)
RED = (0xFF, 0x2E, 0x3A)
ORANGE = (0xFF, 0x8A, 0x1F)
WHITE = (0xFF, 0xFF, 0xFF)
BLACK = (0, 0, 0)
BLUE = (0x4A, 0xB8, 0xFF)
PURPLE = (0xB9, 0x7C, 0xFF)

COLORS = {"yellow": YELLOW, "green": GREEN, "red": RED, "orange": ORANGE, "white": WHITE, "blue": BLUE, "purple": PURPLE}

FONT_FILES = {"Anton": "Anton-Regular.ttf", "Archivo Black": "ArchivoBlack-Regular.ttf"}
EMOJI_FONT = FONTS_DIR / "NotoColorEmoji.ttf"
EMOJI_STRIKE = 109  # the only size the CBDT emoji font renders at

POP_TIME = 0.15
FADE_TIME = 0.05
HOLD_AFTER = 0.7  # how long a finished group stays if nothing follows
GROUP_GAP_BREAK = 0.45
GROUP_MAX_TIME = 2.8


@dataclass
class CaptionStyle:
    font: str = "Anton"
    size: int = 104
    y_center: float = 0.70  # share of canvas height
    max_width: int = 880
    tilt_deg: float = 3.0
    max_lines: int = 2
    canvas: Tuple[int, int] = (1080, 1920)
    emojis: bool = True

    @property
    def font_path(self) -> Path:
        return FONTS_DIR / FONT_FILES.get(self.font, FONT_FILES["Anton"])


@dataclass
class Token:
    text: str
    start: float
    end: float
    kind: str = "word"  # word | keyword | chip | shock | punch
    color: Tuple[int, int, int] = WHITE
    words: Tuple[int, ...] = ()
    emoji: Optional[str] = None
    ends_sentence: bool = False


@dataclass
class Placed:
    token: Token
    x: float  # centre x inside the group box
    y: float  # centre y inside the group box


@dataclass
class Group:
    tokens: List[Placed]
    start: float
    end: float
    width: int
    height: int
    tilt: float
    punch: bool = False
    emoji: Optional[Tuple[str, float, float, float]] = None  # (emoji, start, x, y)


_CLEAN_RE = re.compile(r"[^\w'’$%&+#@?!\-\.]", re.UNICODE)


def display_text(word: str) -> str:
    t = _CLEAN_RE.sub("", word.strip())
    t = t.replace("’", "'")
    # Keep decimal points inside numbers ("2.5"), drop sentence punctuation.
    t = re.sub(r"(?<!\d)\.|\.(?!\d)", "", t)
    t = t.strip("-")
    return t.upper()


def build_tokens(words: List[Tuple[str, float, float]], plan: Optional[CaptionPlan]) -> List[Token]:
    plan = plan or CaptionPlan()
    kw = {k.word: k.color for k in plan.keywords}
    shock = set(plan.shock)
    chip_at: Dict[int, Tuple[int, str]] = {c.start_word: (c.end_word, c.color) for c in plan.chips}
    emoji_at = {e.word: e.emoji for e in plan.emojis}
    tokens: List[Token] = []
    i = 0
    n = len(words)
    while i < n:
        text, start, end = words[i]
        ends_sentence = bool(re.search(r"[.!?]$", text.strip()))
        if i in chip_at:
            j, color = chip_at[i]
            j = min(j, n - 1)
            joined = " ".join(display_text(w[0]) for w in words[i : j + 1]).strip()
            if joined:
                tokens.append(
                    Token(
                        text=joined, start=start, end=words[j][2], kind="chip",
                        color=COLORS.get(color, YELLOW), words=tuple(range(i, j + 1)),
                        emoji=next((emoji_at[k] for k in range(i, j + 1) if k in emoji_at), None),
                        ends_sentence=bool(re.search(r"[.!?]$", words[j][0].strip())),
                    )
                )
            i = j + 1
            continue
        shown = display_text(text)
        if not shown:
            i += 1
            continue
        kind, color = "word", WHITE
        if plan.punchline == i:
            kind, color = "punch", COLORS.get(kw.get(i, "yellow"), YELLOW)
        elif i in shock:
            kind, color = "shock", RED
        elif i in kw:
            kind, color = "keyword", COLORS.get(kw[i], YELLOW)
        tokens.append(Token(text=shown, start=start, end=end, kind=kind, color=color, words=(i,),
                            emoji=emoji_at.get(i), ends_sentence=ends_sentence))
        i += 1
    return tokens


class StickerRenderer:
    """Pre-renders word sprites and composites caption frames."""

    def __init__(self, style: CaptionStyle):
        self.style = style
        self._font_cache: Dict[int, ImageFont.FreeTypeFont] = {}
        self._sprite_cache: Dict[tuple, Tuple[np.ndarray, np.ndarray]] = {}
        self._emoji_font: Optional[ImageFont.FreeTypeFont] = None
        self.groups: List[Group] = []

    # ----- fonts and sprites -----------------------------------------------
    def font(self, size: int) -> ImageFont.FreeTypeFont:
        size = int(size)
        if size not in self._font_cache:
            self._font_cache[size] = ImageFont.truetype(str(self.style.font_path), size)
        return self._font_cache[size]

    def size_for(self, token: Token) -> int:
        base = self.style.size
        if token.kind == "shock":
            return int(base * 1.32)
        if token.kind == "chip":
            return int(base * 0.86)
        if token.kind == "punch":
            return self.punch_size(token.text)
        return base

    def punch_size(self, text: str) -> int:
        target = self.style.canvas[0] - 120
        lo, hi = int(self.style.size * 1.4), int(self.style.size * 4.2)
        best = lo
        while lo <= hi:
            mid = (lo + hi) // 2
            w = self._text_width(text, mid, stroke=max(4, int(mid * 0.09)))
            if w <= target:
                best = mid
                lo = mid + 1
            else:
                hi = mid - 1
        return best

    def _text_width(self, text: str, size: int, stroke: int) -> int:
        box = self.font(size).getbbox(text, stroke_width=stroke)
        return box[2] - box[0]

    def sprite(self, token: Token, active: bool) -> Tuple[np.ndarray, np.ndarray]:
        """(premultiplied BGR float32, alpha float32) at scale 1."""
        key = (token.text, token.kind, token.color, active)
        if key in self._sprite_cache:
            return self._sprite_cache[key]
        size = self.size_for(token)
        if token.kind == "chip":
            img = self._render_chip(token.text, size, token.color)
        else:
            if token.kind == "shock":
                fill, stroke_col = RED, WHITE
            elif token.kind == "punch":
                fill, stroke_col = token.color, BLACK
            elif active:
                fill, stroke_col = YELLOW, BLACK
            else:
                fill, stroke_col = token.color, BLACK
            img = self._render_text(token.text, size, fill, stroke_col, outer_black=token.kind == "shock")
        result = _to_premult(img)
        self._sprite_cache[key] = result
        return result

    def _render_text(self, text: str, size: int, fill, stroke_col, outer_black: bool = False) -> Image.Image:
        font = self.font(size)
        sw = max(3, int(round(size * 0.095)))
        outer = max(2, int(round(size * 0.05))) if outer_black else 0
        total_stroke = sw + outer
        sx, sy = max(3, int(size * 0.055)), max(4, int(size * 0.075))
        box = font.getbbox(text, stroke_width=total_stroke)
        w = box[2] - box[0] + sx + 4
        h = box[3] - box[1] + sy + 4
        img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        ox, oy = -box[0] + 2, -box[1] + 2
        # Hard drop shadow.
        draw.text((ox + sx, oy + sy), text, font=font, fill=BLACK + (255,), stroke_width=total_stroke, stroke_fill=BLACK + (255,))
        if outer:
            draw.text((ox, oy), text, font=font, fill=BLACK + (255,), stroke_width=total_stroke, stroke_fill=BLACK + (255,))
        draw.text((ox, oy), text, font=font, fill=fill + (255,), stroke_width=sw, stroke_fill=stroke_col + (255,))
        return img

    def _render_chip(self, text: str, size: int, color) -> Image.Image:
        font = self.font(size)
        box = font.getbbox(text)
        tw, th = box[2] - box[0], box[3] - box[1]
        pad_x, pad_y = int(size * 0.26), int(size * 0.16)
        border = max(4, int(size * 0.06))
        sx, sy = max(4, int(size * 0.065)), max(5, int(size * 0.085))
        cw, ch = tw + pad_x * 2 + border * 2, th + pad_y * 2 + border * 2
        img = Image.new("RGBA", (cw + sx + 2, ch + sy + 2), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        radius = int(size * 0.2)
        draw.rounded_rectangle((sx, sy, sx + cw - 1, sy + ch - 1), radius=radius, fill=BLACK + (255,))
        draw.rounded_rectangle((0, 0, cw - 1, ch - 1), radius=radius, fill=BLACK + (255,))
        draw.rounded_rectangle((border, border, cw - 1 - border, ch - 1 - border), radius=max(2, radius - border), fill=color + (255,))
        draw.text((border + pad_x - box[0], border + pad_y - box[1]), text, font=font, fill=BLACK + (255,))
        return img

    def emoji_sprite(self, emoji: str, height: int = 150) -> Optional[Tuple[np.ndarray, np.ndarray]]:
        key = ("emoji", emoji, height)
        if key in self._sprite_cache:
            return self._sprite_cache[key]
        img = render_emoji(emoji, height)
        if img is None:
            return None
        result = _to_premult(img)
        self._sprite_cache[key] = result
        return result

    # ----- layout ------------------------------------------------------------
    def layout(self, tokens: List[Token]) -> List[Group]:
        groups: List[Group] = []
        gap = int(self.style.size * 0.20)
        line_h = int(self.style.size * 1.18)
        max_w = self.style.max_width
        current: List[List[Tuple[Token, int, int]]] = [[]]  # lines of (token, w, h)
        group_start: Optional[float] = None
        prev: Optional[Token] = None

        def width_of(line):
            return sum(w for _, w, _ in line) + gap * max(0, len(line) - 1)

        def flush():
            nonlocal current, group_start
            lines = [ln for ln in current if ln]
            if lines:
                groups.append(self._place(lines, gap, line_h))
            current = [[]]
            group_start = None

        for tok in tokens:
            if tok.kind == "punch":
                flush()
                w, h = self._measure(tok)
                groups.append(self._place([[(tok, w, h)]], gap, line_h, punch=True))
                prev = tok
                continue
            w, h = self._measure(tok)
            if prev is not None and current[0]:
                long_gap = tok.start - prev.end >= GROUP_GAP_BREAK
                too_long = group_start is not None and tok.end - group_start > GROUP_MAX_TIME
                if prev.ends_sentence or long_gap or too_long:
                    flush()
            line = current[-1]
            if line and width_of(line) + gap + w > max_w:
                if len(current) < self.style.max_lines:
                    current.append([])
                else:
                    flush()
            current[-1].append((tok, w, h))
            if group_start is None:
                group_start = tok.start
            prev = tok
        flush()
        # Timing: a group shows from its first word until the next group starts.
        for i, g in enumerate(groups):
            last_end = max(p.token.end for p in g.tokens)
            next_start = groups[i + 1].start if i + 1 < len(groups) else math.inf
            hold = 0.55 if g.punch else HOLD_AFTER
            g.end = min(next_start, last_end + hold)
            g.tilt = (self.style.tilt_deg if i % 2 == 0 else -self.style.tilt_deg) * (0.5 if g.punch else 1.0)
        self.groups = groups
        return groups

    def _measure(self, tok: Token) -> Tuple[int, int]:
        prem, alpha = self.sprite(tok, active=False)
        return alpha.shape[1], alpha.shape[0]

    def _place(self, lines, gap: int, line_h: int, punch: bool = False) -> Group:
        widths = [sum(w for _, w, _ in ln) + gap * (len(ln) - 1) for ln in lines]
        heights = [max(max(h for _, _, h in ln), line_h if not punch else 0) for ln in lines]
        box_w = max(widths)
        box_h = sum(heights)
        placed: List[Placed] = []
        y = 0.0
        for ln, lw, lh in zip(lines, widths, heights):
            x = (box_w - lw) / 2.0
            for tok, w, h in ln:
                placed.append(Placed(token=tok, x=x + w / 2.0, y=y + lh / 2.0))
                x += w + gap
            y += lh
        start = min(p.token.start for p in placed)
        g = Group(tokens=placed, start=start, end=start, width=int(box_w), height=int(box_h), tilt=0.0, punch=punch)
        if self.style.emojis:
            for p in placed:
                if p.token.emoji:
                    g.emoji = (p.token.emoji, p.token.start, p.x, p.y)
                    break
        return g

    # ----- per-frame drawing -------------------------------------------------
    def group_at(self, t: float) -> Optional[Group]:
        for g in self.groups:
            if g.start <= t < g.end:
                return g
        return None

    def draw(self, frame: np.ndarray, t: float, y_center: Optional[float] = None) -> np.ndarray:
        """Composite the caption for time t onto a BGR frame (in place)."""
        g = self.group_at(t)
        if g is None:
            return frame
        emoji_h = int(self.style.size * 1.45)
        pad = int(self.style.size * 0.6)
        overshoot = 0.0
        if g.emoji:
            text_top = min(p.y - self.sprite(p.token, active=False)[1].shape[0] / 2.0 for p in g.tokens)
            overshoot = max(0.0, -text_top)
        top_room = int(emoji_h + pad + overshoot) if g.emoji else pad
        cw = g.width + pad * 2
        ch = g.height + top_room + pad

        # Work out what each element looks like at time t; reuse the last
        # composite when nothing changed (most frames between word pops).
        ops = []
        for idx, p in enumerate(g.tokens):
            tok = p.token
            if t < tok.start:
                continue
            age = t - tok.start
            active = tok.start <= t < tok.end + 0.04 and tok.kind in ("word", "keyword")
            scale = round(pop_scale(age, big=tok.kind in ("punch", "shock")) * 50) / 50.0
            fade = round(min(1.0, age / FADE_TIME), 2)
            dx = dy = 0.0
            if tok.kind == "shock" and age < (tok.end - tok.start) + 0.45:
                dx = round(7.0 * math.sin(age * 71.0))
                dy = round(5.0 * math.sin(age * 89.0 + 1.3))
            ops.append((idx, active, scale, fade, dx, dy))
        emoji_op = None
        if g.emoji and t >= g.emoji[1]:
            age = t - g.emoji[1]
            emoji_op = (round(pop_scale(age, big=True) * 50) / 50.0, round(min(1.0, age / FADE_TIME), 2))
        signature = (id(g), tuple(ops), emoji_op)
        if signature == getattr(self, "_last_sig", None):
            canvas_c, canvas_a = self._last_canvas
        else:
            canvas_c = np.zeros((ch, cw, 3), np.float32)
            canvas_a = np.zeros((ch, cw), np.float32)
            for idx, active, scale, fade, dx, dy in ops:
                p = g.tokens[idx]
                prem, alpha = self.sprite(p.token, active=active)
                _blit(canvas_c, canvas_a, prem, alpha, pad + p.x + dx, top_room + p.y + dy, scale, fade)
            if emoji_op is not None:
                sprite = self.emoji_sprite(g.emoji[0], emoji_h)
                if sprite is not None:
                    ex = pad + min(max(g.emoji[2], emoji_h * 0.4), g.width - emoji_h * 0.4)
                    # Sit just above the tallest sprite on the first line (punch words are
                    # much taller than the line box), never on top of the text.
                    ey = top_room - overshoot - emoji_h * 0.5 + int(self.style.size * 0.12)
                    if g.punch:
                        ey -= int(self.style.size * 0.12)
                    _blit(canvas_c, canvas_a, sprite[0], sprite[1], ex, ey, emoji_op[0], emoji_op[1])
            if abs(g.tilt) > 0.01:
                canvas_c, canvas_a = _rotate(canvas_c, canvas_a, g.tilt)
            self._last_sig = signature
            self._last_canvas = (canvas_c, canvas_a)
        H, W = frame.shape[:2]
        yc = (y_center if y_center is not None else self.style.y_center) * H
        # Anchor the text block (not the emoji room) on the caption line.
        text_center_in_canvas = top_room + g.height / 2.0 + (canvas_a.shape[0] - ch) / 2.0
        x0 = int(round(W / 2.0 - canvas_a.shape[1] / 2.0))
        y0 = int(round(yc - text_center_in_canvas))
        _over_frame(frame, canvas_c, canvas_a, x0, y0)
        return frame


def pop_scale(age: float, big: bool = False) -> float:
    """0.6 -> 1.12 -> 1.0 over POP_TIME (a little more bounce for big words)."""
    if age >= POP_TIME:
        return 1.0
    peak = 1.18 if big else 1.12
    t1 = POP_TIME * 0.6
    if age < t1:
        u = age / t1
        u = 1 - (1 - u) ** 2  # ease out
        return 0.6 + (peak - 0.6) * u
    u = (age - t1) / (POP_TIME - t1)
    return peak + (1.0 - peak) * u


def _to_premult(img: Image.Image) -> Tuple[np.ndarray, np.ndarray]:
    arr = np.asarray(img.convert("RGBA"), dtype=np.float32) / 255.0
    alpha = arr[..., 3].copy()
    bgr = arr[..., [2, 1, 0]] * alpha[..., None]
    return np.ascontiguousarray(bgr), np.ascontiguousarray(alpha)


def _blit(dst_c, dst_a, src_c, src_a, cx, cy, scale, opacity) -> None:
    if scale != 1.0:
        q = round(scale * 50) / 50.0
        h, w = src_a.shape
        nw, nh = max(1, int(round(w * q))), max(1, int(round(h * q)))
        interp = cv2.INTER_AREA if q < 1 else cv2.INTER_LINEAR
        src_c = cv2.resize(src_c, (nw, nh), interpolation=interp)
        src_a = cv2.resize(src_a, (nw, nh), interpolation=interp)
    if opacity < 1.0:
        src_c = src_c * opacity
        src_a = src_a * opacity
    h, w = src_a.shape
    x0 = int(round(cx - w / 2.0))
    y0 = int(round(cy - h / 2.0))
    H, W = dst_a.shape
    sx0, sy0 = max(0, -x0), max(0, -y0)
    dx0, dy0 = max(0, x0), max(0, y0)
    dx1, dy1 = min(W, x0 + w), min(H, y0 + h)
    if dx1 <= dx0 or dy1 <= dy0:
        return
    sc = src_c[sy0 : sy0 + (dy1 - dy0), sx0 : sx0 + (dx1 - dx0)]
    sa = src_a[sy0 : sy0 + (dy1 - dy0), sx0 : sx0 + (dx1 - dx0)]
    region_c = dst_c[dy0:dy1, dx0:dx1]
    region_a = dst_a[dy0:dy1, dx0:dx1]
    inv = 1.0 - sa
    region_c *= inv[..., None]
    region_c += sc
    region_a *= inv
    region_a += sa


def _rotate(c: np.ndarray, a: np.ndarray, deg: float) -> Tuple[np.ndarray, np.ndarray]:
    h, w = a.shape
    rad = math.radians(abs(deg))
    nw = int(math.ceil(w * math.cos(rad) + h * math.sin(rad)))
    nh = int(math.ceil(h * math.cos(rad) + w * math.sin(rad)))
    m = cv2.getRotationMatrix2D((w / 2.0, h / 2.0), deg, 1.0)
    m[0, 2] += (nw - w) / 2.0
    m[1, 2] += (nh - h) / 2.0
    rc = cv2.warpAffine(c, m, (nw, nh), flags=cv2.INTER_LINEAR, borderValue=(0, 0, 0))
    ra = cv2.warpAffine(a, m, (nw, nh), flags=cv2.INTER_LINEAR, borderValue=0)
    return rc, ra


def _over_frame(frame: np.ndarray, c: np.ndarray, a: np.ndarray, x0: int, y0: int) -> None:
    H, W = frame.shape[:2]
    h, w = a.shape
    sx0, sy0 = max(0, -x0), max(0, -y0)
    dx0, dy0 = max(0, x0), max(0, y0)
    dx1, dy1 = min(W, x0 + w), min(H, y0 + h)
    if dx1 <= dx0 or dy1 <= dy0:
        return
    sc = c[sy0 : sy0 + (dy1 - dy0), sx0 : sx0 + (dx1 - dx0)]
    sa = a[sy0 : sy0 + (dy1 - dy0), sx0 : sx0 + (dx1 - dx0)]
    rows = np.where(sa.max(axis=1) > 0.002)[0]
    if rows.size == 0:
        return
    r0, r1 = rows[0], rows[-1] + 1
    region = frame[dy0 + r0 : dy0 + r1, dx0:dx1].astype(np.float32)
    out = sc[r0:r1] * 255.0 + region * (1.0 - sa[r0:r1, :, None])
    frame[dy0 + r0 : dy0 + r1, dx0:dx1] = np.clip(out, 0, 255).astype(np.uint8)


@lru_cache(maxsize=256)
def _emoji_base(emoji: str) -> Optional[Image.Image]:
    try:
        font = ImageFont.truetype(str(EMOJI_FONT), EMOJI_STRIKE)
    except OSError:
        return None
    probe = Image.new("RGBA", (EMOJI_STRIKE * 3, EMOJI_STRIKE * 2), (0, 0, 0, 0))
    draw = ImageDraw.Draw(probe)
    try:
        draw.text((EMOJI_STRIKE // 2, EMOJI_STRIKE // 4), emoji, font=font, embedded_color=True)
    except Exception:
        return None
    box = probe.getbbox()
    if not box:
        return None
    img = probe.crop(box)
    # A missing glyph renders as an empty box with no colour; skip those.
    arr = np.asarray(img)
    if arr.shape[2] == 4:
        rgb = arr[..., :3][arr[..., 3] > 0]
        if rgb.size == 0 or float(np.std(rgb)) < 8:
            return None
    return img


def render_emoji(emoji: str, height: int) -> Optional[Image.Image]:
    """Emoji with a white sticker outline and a hard shadow."""
    base = _emoji_base(emoji)
    if base is None:
        return None
    scale = height / base.height
    em = base.resize((max(1, int(base.width * scale)), height), Image.LANCZOS)
    outline = max(5, int(height * 0.06))
    sx, sy = max(4, int(height * 0.05)), max(5, int(height * 0.07))
    pad = outline + 2
    W, H = em.width + pad * 2 + sx, em.height + pad * 2 + sy
    alpha = np.zeros((H, W), np.uint8)
    alpha[pad : pad + em.height, pad : pad + em.width] = np.asarray(em)[..., 3]
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (outline * 2 + 1, outline * 2 + 1))
    sticker = cv2.dilate((alpha > 40).astype(np.uint8) * 255, kernel)
    sticker = cv2.GaussianBlur(sticker, (3, 3), 0)
    out = np.zeros((H, W, 4), np.uint8)
    shadow = np.zeros_like(sticker)
    shadow[sy:, sx:] = sticker[: H - sy, : W - sx]
    out[..., 3] = shadow
    img = Image.fromarray(out, "RGBA")
    white = np.zeros((H, W, 4), np.uint8)
    white[..., :3] = 255
    white[..., 3] = sticker
    img = Image.alpha_composite(img, Image.fromarray(white, "RGBA"))
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    layer.paste(em, (pad, pad), em)
    return Image.alpha_composite(img, layer)


# ---------------------------------------------------------------------------
# Static overlays: credit chip and brand
# ---------------------------------------------------------------------------
def credit_overlay(text: str, canvas_w: int = 1080) -> Optional[Tuple[np.ndarray, np.ndarray, int, int]]:
    if not text:
        return None
    font = ImageFont.truetype(str(FONTS_DIR / FONT_FILES["Archivo Black"]), 34)
    box = font.getbbox(text)
    tw, th = box[2] - box[0], box[3] - box[1]
    pad_x, pad_y = 22, 14
    w, h = tw + pad_x * 2, th + pad_y * 2
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((0, 0, w - 1, h - 1), radius=h // 2, fill=(0, 0, 0, 165))
    d.text((pad_x - box[0], pad_y - box[1]), text, font=font, fill=(255, 255, 255, 255))
    c, a = _to_premult(img)
    return c, a, 48, 168


def brand_overlay(text: str, logo_path: str, position: str, canvas_w: int = 1080) -> Optional[Tuple[np.ndarray, np.ndarray, int, int]]:
    if position == "off":
        return None
    img: Optional[Image.Image] = None
    if logo_path and Path(logo_path).is_file():
        try:
            logo = Image.open(logo_path).convert("RGBA")
            scale = 118 / logo.height
            img = logo.resize((max(1, int(logo.width * scale)), 118), Image.LANCZOS)
        except OSError:
            img = None
    if img is None and text:
        font = ImageFont.truetype(str(FONTS_DIR / FONT_FILES["Anton"]), 54)
        sw = 5
        box = font.getbbox(text, stroke_width=sw)
        w, h = box[2] - box[0] + 10, box[3] - box[1] + 10
        img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.text((-box[0] + 6, -box[1] + 7), text, font=font, fill=(0, 0, 0, 255), stroke_width=sw, stroke_fill=(0, 0, 0, 255))
        d.text((-box[0] + 2, -box[1] + 2), text, font=font, fill=(255, 255, 255, 255), stroke_width=sw, stroke_fill=(0, 0, 0, 255))
    if img is None:
        return None
    c, a = _to_premult(img)
    w = a.shape[1]
    margin = 48
    y = 160
    if position == "top-left":
        x = margin
    elif position == "bottom-left":
        x, y = margin, 1920 - 420 - a.shape[0]
    else:
        x = canvas_w - margin - w
    return c, a, x, y


def paste_overlay(frame: np.ndarray, overlay) -> None:
    if overlay is None:
        return
    c, a, x, y = overlay
    _over_frame(frame, c, a, x, y)
