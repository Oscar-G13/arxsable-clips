"""ffmpeg/ffprobe helpers: probing, audio extraction, frame reading."""

from __future__ import annotations

import json
import logging
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator, List, Optional, Tuple

import numpy as np

from .gpu import _creationflags, cuda_hwaccel_available, ffmpeg_bin, ffprobe_bin

log = logging.getLogger("arxclips.media")


class MediaError(RuntimeError):
    pass


@dataclass
class VideoInfo:
    width: int
    height: int
    fps: float
    duration: float
    has_audio: bool
    rotation: int = 0
    codec: str = ""

    @property
    def display_size(self) -> Tuple[int, int]:
        """Width/height after applying the rotation tag (phone footage)."""
        if self.rotation in (90, 270, -90, -270):
            return self.height, self.width
        return self.width, self.height


def probe(path: Path) -> VideoInfo:
    cmd = [
        ffprobe_bin(), "-v", "error", "-print_format", "json",
        "-show_streams", "-show_format", str(path),
    ]
    proc = subprocess.run(cmd, capture_output=True, creationflags=_creationflags())
    if proc.returncode != 0:
        raise MediaError(f"Could not read video: {proc.stderr.decode('utf-8', 'replace')[-400:]}")
    data = json.loads(proc.stdout.decode("utf-8", "replace") or "{}")
    streams = data.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video" and not s.get("disposition", {}).get("attached_pic")), None)
    if video is None:
        raise MediaError("No video stream in this file.")
    has_audio = any(s.get("codec_type") == "audio" for s in streams)
    fps = _parse_rate(video.get("avg_frame_rate")) or _parse_rate(video.get("r_frame_rate")) or 30.0
    if fps > 240 or fps < 1:
        fps = 30.0
    duration = 0.0
    for candidate in (video.get("duration"), data.get("format", {}).get("duration")):
        try:
            duration = float(candidate)
            if duration > 0:
                break
        except (TypeError, ValueError):
            continue
    rotation = 0
    tags = video.get("tags") or {}
    if "rotate" in tags:
        try:
            rotation = int(tags["rotate"])
        except ValueError:
            rotation = 0
    for side in video.get("side_data_list", []) or []:
        if "rotation" in side:
            try:
                rotation = int(side["rotation"])
            except (TypeError, ValueError):
                pass
    return VideoInfo(
        width=int(video.get("width") or 0),
        height=int(video.get("height") or 0),
        fps=float(fps),
        duration=duration,
        has_audio=has_audio,
        rotation=rotation,
        codec=str(video.get("codec_name") or ""),
    )


def _parse_rate(value: Optional[str]) -> float:
    if not value or value in ("0/0", "0"):
        return 0.0
    try:
        if "/" in value:
            num, den = value.split("/", 1)
            return float(num) / float(den) if float(den) else 0.0
        return float(value)
    except (ValueError, ZeroDivisionError):
        return 0.0


def extract_audio(src: Path, dst_wav: Path, sample_rate: int = 16000) -> Path:
    """Mono 16 kHz WAV for Whisper and loudness analysis."""
    dst_wav.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        ffmpeg_bin(), "-hide_banner", "-loglevel", "error", "-y", "-i", str(src),
        "-vn", "-ac", "1", "-ar", str(sample_rate), "-c:a", "pcm_s16le", str(dst_wav),
    ]
    proc = subprocess.run(cmd, capture_output=True, creationflags=_creationflags())
    if proc.returncode != 0:
        raise MediaError(f"Audio extraction failed: {proc.stderr.decode('utf-8', 'replace')[-400:]}")
    return dst_wav


def load_wav(path: Path) -> Tuple[np.ndarray, int]:
    import wave

    with wave.open(str(path), "rb") as w:
        rate = w.getframerate()
        frames = w.readframes(w.getnframes())
        channels = w.getnchannels()
    audio = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
    if channels > 1:
        audio = audio.reshape(-1, channels).mean(axis=1)
    return audio, rate


_HWACCEL_BROKEN = False


class FrameReader:
    """Stream BGR frames of [start, start+duration) at a fixed fps from ffmpeg."""

    def __init__(
        self,
        src: Path,
        start: float,
        duration: float,
        fps: float,
        width: Optional[int] = None,
        height: Optional[int] = None,
        max_height: Optional[int] = None,
        use_hwaccel: bool = True,
    ):
        info = probe(src)
        disp_w, disp_h = info.display_size
        if width and height:
            out_w, out_h = int(width), int(height)
        elif max_height and disp_h > max_height:
            out_h = int(max_height)
            out_w = int(round(disp_w * out_h / disp_h / 2.0)) * 2
        else:
            out_w, out_h = disp_w, disp_h
        self.width, self.height = out_w, out_h
        self.fps = fps
        self.count = max(1, int(round(duration * fps)))
        vf = f"fps={fps:.6f},scale={out_w}:{out_h}:flags=bicubic,format=bgr24"
        tail = [
            "-ss", f"{max(0.0, start):.3f}", "-i", str(src), "-t", f"{duration:.3f}",
            "-an", "-sn", "-vf", vf, "-f", "rawvideo", "-pix_fmt", "bgr24", "-",
        ]
        base = [ffmpeg_bin(), "-hide_banner", "-loglevel", "error", "-nostdin"]
        self._cmd_sw = base + tail
        self._cmd = base + ["-hwaccel", "cuda"] + tail if (use_hwaccel and cuda_hwaccel_available() and not _HWACCEL_BROKEN) else self._cmd_sw
        self._proc: Optional[subprocess.Popen] = None
        self.stderr_tail = ""

    def _start(self, cmd: List[str]) -> None:
        frame_bytes = self.width * self.height * 3
        self._errfile = tempfile.TemporaryFile()
        self._proc = subprocess.Popen(
            cmd, stdout=subprocess.PIPE, stderr=self._errfile,
            bufsize=frame_bytes * 2, creationflags=_creationflags(),
        )

    def __iter__(self) -> Iterator[np.ndarray]:
        global _HWACCEL_BROKEN
        frame_bytes = self.width * self.height * 3
        self._start(self._cmd)
        assert self._proc is not None and self._proc.stdout is not None
        last: Optional[np.ndarray] = None
        produced = 0
        try:
            while produced < self.count:
                buf = _read_exact(self._proc.stdout, frame_bytes)
                if buf is None and produced == 0 and self._cmd is not self._cmd_sw:
                    # GPU decode failed to start (driver, codec or format): decode on the CPU.
                    self.close()
                    _HWACCEL_BROKEN = True
                    self._cmd = self._cmd_sw
                    self._start(self._cmd)
                    buf = _read_exact(self._proc.stdout, frame_bytes)
                if buf is None:
                    break
                last = np.frombuffer(buf, dtype=np.uint8).reshape(self.height, self.width, 3)
                produced += 1
                yield last
            # Pad a short tail (rounding at the very end of a file) with the last frame.
            while last is not None and produced < self.count:
                produced += 1
                yield last
        finally:
            self.close()
        if produced == 0:
            raise MediaError("No frames could be decoded from the source. " + self.stderr_tail)

    def close(self) -> None:
        if self._proc is not None:
            try:
                if self._proc.stdout:
                    self._proc.stdout.close()
                self._proc.kill()
                self._proc.wait(timeout=5)
            except Exception:
                pass
            self._proc = None
        err = getattr(self, "_errfile", None)
        if err is not None:
            try:
                err.seek(0)
                self.stderr_tail = err.read()[-600:].decode("utf-8", "replace").strip()
                err.close()
            except Exception:
                pass
            self._errfile = None


def _read_exact(stream, size: int) -> Optional[bytes]:
    chunks: List[bytes] = []
    remaining = size
    while remaining > 0:
        chunk = stream.read(remaining)
        if not chunk:
            return None
        chunks.append(chunk)
        remaining -= len(chunk)
    return b"".join(chunks)


def grab_frame(src: Path, t: float, dst: Path, width: int = 360) -> Optional[Path]:
    cmd = [
        ffmpeg_bin(), "-hide_banner", "-loglevel", "error", "-y", "-ss", f"{max(0.0, t):.3f}",
        "-i", str(src), "-frames:v", "1", "-vf", f"scale={width}:-2", "-q:v", "4", str(dst),
    ]
    proc = subprocess.run(cmd, capture_output=True, creationflags=_creationflags())
    return dst if proc.returncode == 0 and dst.exists() else None


def is_windows() -> bool:
    return sys.platform == "win32"
