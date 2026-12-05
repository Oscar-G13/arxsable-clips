"""GPU and ffmpeg capability checks.

On Windows the CUDA math libraries come from the nvidia-cublas-cu12 and
nvidia-cudnn-cu12 pip wheels. CTranslate2 (faster-whisper's engine) loads them
by name, so their bin folders have to be on the DLL search path before the
first model load.
"""

from __future__ import annotations

import functools
import logging
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Dict, List, Optional

log = logging.getLogger("arxclips.gpu")

_dll_dirs_added: List[str] = []


def add_cuda_dll_dirs() -> List[str]:
    """Put the pip-installed CUDA libraries on the Windows DLL search path."""
    if sys.platform != "win32" or _dll_dirs_added:
        return list(_dll_dirs_added)
    try:
        import nvidia  # type: ignore  # namespace package from the nvidia-* wheels
    except ImportError:
        return []
    roots = [Path(p) for p in getattr(nvidia, "__path__", [])]
    for root in roots:
        for sub in ("cublas", "cudnn", "cuda_nvrtc", "cuda_runtime"):
            bin_dir = root / sub / "bin"
            if bin_dir.is_dir():
                try:
                    os.add_dll_directory(str(bin_dir))  # type: ignore[attr-defined]
                except (OSError, AttributeError):
                    pass
                os.environ["PATH"] = str(bin_dir) + os.pathsep + os.environ.get("PATH", "")
                _dll_dirs_added.append(str(bin_dir))
    return list(_dll_dirs_added)


@functools.lru_cache(maxsize=1)
def cuda_device_count() -> int:
    add_cuda_dll_dirs()
    try:
        import ctranslate2

        return int(ctranslate2.get_cuda_device_count())
    except Exception as exc:  # pragma: no cover - depends on machine
        log.info("CUDA not available to CTranslate2: %s", exc)
        return 0


def ffmpeg_bin() -> str:
    return os.environ.get("ARXCLIPS_FFMPEG") or shutil.which("ffmpeg") or "ffmpeg"


def ffprobe_bin() -> str:
    explicit = os.environ.get("ARXCLIPS_FFPROBE")
    if explicit:
        return explicit
    found = shutil.which("ffprobe")
    if found:
        return found
    ff = Path(ffmpeg_bin())
    sibling = ff.with_name("ffprobe" + ff.suffix)
    return str(sibling) if sibling.exists() else "ffprobe"


def _creationflags() -> int:
    return getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0


def run_quiet(cmd: List[str], timeout: float = 60) -> subprocess.CompletedProcess:
    return subprocess.run(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=timeout,
        creationflags=_creationflags(),
    )


@functools.lru_cache(maxsize=1)
def nvenc_available() -> bool:
    """True only if ffmpeg can actually open an NVENC session (not just lists it)."""
    if os.environ.get("ARXCLIPS_DISABLE_NVENC") == "1":
        return False
    try:
        proc = run_quiet(
            [
                ffmpeg_bin(), "-hide_banner", "-loglevel", "error",
                "-f", "lavfi", "-i", "color=c=black:s=256x256:r=30:d=0.2",
                "-c:v", "h264_nvenc", "-f", "null", "-",
            ],
            timeout=30,
        )
        return proc.returncode == 0
    except Exception:
        return False


@functools.lru_cache(maxsize=1)
def cuda_hwaccel_available() -> bool:
    if os.environ.get("ARXCLIPS_DISABLE_HWACCEL") == "1":
        return False
    try:
        listed = run_quiet([ffmpeg_bin(), "-hide_banner", "-hwaccels"], timeout=15)
        if b"cuda" not in listed.stdout:
            return False
        # Listing it is not enough: the driver has to open a CUDA device.
        proc = run_quiet(
            [
                ffmpeg_bin(), "-hide_banner", "-loglevel", "error", "-init_hw_device", "cuda=gpu",
                "-f", "lavfi", "-i", "nullsrc=s=64x64:d=0.1", "-f", "null", "-",
            ],
            timeout=30,
        )
        return proc.returncode == 0
    except Exception:
        return False


def video_encoder_args(bitrate: str = "14M") -> List[str]:
    """Encoder flags: NVENC when the GPU can do it, x264 otherwise."""
    if nvenc_available():
        maxrate = bitrate
        try:
            maxrate = f"{int(float(bitrate.rstrip('Mm')) * 1.5)}M"
        except ValueError:
            pass
        return [
            "-c:v", "h264_nvenc", "-preset", "p5", "-tune", "hq",
            "-rc", "vbr", "-cq", "19", "-b:v", bitrate, "-maxrate", maxrate,
            "-bufsize", maxrate, "-profile:v", "high", "-pix_fmt", "yuv420p",
        ]
    return ["-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p", "-profile:v", "high"]


def encoder_name() -> str:
    return "h264_nvenc" if nvenc_available() else "libx264"


def ffmpeg_version() -> str:
    try:
        proc = run_quiet([ffmpeg_bin(), "-hide_banner", "-version"], timeout=15)
        return proc.stdout.decode("utf-8", "replace").splitlines()[0]
    except Exception as exc:
        return f"unavailable ({exc})"


def gpu_name() -> Optional[str]:
    smi = shutil.which("nvidia-smi")
    if not smi:
        return None
    try:
        proc = run_quiet([smi, "--query-gpu=name,memory.total", "--format=csv,noheader"], timeout=15)
        line = proc.stdout.decode("utf-8", "replace").strip().splitlines()
        return line[0] if line else None
    except Exception:
        return None


def summary() -> Dict[str, object]:
    return {
        "ffmpeg": ffmpeg_version(),
        "gpu": gpu_name(),
        "cuda_devices": cuda_device_count(),
        "nvenc": nvenc_available(),
        "cuda_decode": cuda_hwaccel_available(),
        "encoder": encoder_name(),
        "dll_dirs": add_cuda_dll_dirs(),
    }
