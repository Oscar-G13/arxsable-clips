"""Get the source video into the job folder: a local file or a link (yt-dlp)."""

from __future__ import annotations

import logging
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, Optional

from .gpu import ffmpeg_bin

log = logging.getLogger("arxclips.ingest")

ProgressFn = Callable[[float, str], None]


@dataclass
class Source:
    path: Path
    title: str = ""
    creator: str = ""  # display name
    handle: str = ""  # @handle or login used in the credit tag
    platform: str = ""  # youtube | twitch | kick | file | ...
    url: str = ""
    offset: float = 0.0  # where the downloaded section starts in the original
    meta: Dict[str, object] = field(default_factory=dict)

    @property
    def credit(self) -> str:
        who = self.handle or self.creator
        if not who:
            return ""
        if not who.startswith("@"):
            who = "@" + re.sub(r"\s+", "", who)
        return f"clip: {who}"


URL_RE = re.compile(r"^https?://", re.I)


def is_url(value: str) -> bool:
    return bool(URL_RE.match(value.strip()))


def parse_time(value: Optional[str]) -> Optional[float]:
    """'1:02:03', '62:03', '3723', '' -> seconds or None."""
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    parts = text.split(":")
    try:
        total = 0.0
        for part in parts:
            total = total * 60 + float(part)
        return total
    except ValueError:
        raise ValueError(f"Bad time '{value}'. Use h:mm:ss, mm:ss or seconds.")


def from_file(src: Path, job_dir: Path) -> Source:
    src = Path(src).expanduser()
    if not src.is_file():
        raise FileNotFoundError(f"File not found: {src}")
    job_dir.mkdir(parents=True, exist_ok=True)
    dst = job_dir / ("source" + (src.suffix.lower() or ".mp4"))
    if dst.resolve() != src.resolve():
        try:
            # A hard link is instant and costs no space on the same drive.
            if dst.exists():
                dst.unlink()
            dst.hardlink_to(src)
        except (OSError, AttributeError, NotImplementedError):
            shutil.copy2(src, dst)
    return Source(path=dst, title=src.stem, platform="file")


def handle_from_info(info: Dict[str, object]) -> str:
    extractor = str(info.get("extractor_key") or info.get("extractor") or "").lower()
    uploader_id = str(info.get("uploader_id") or "")
    channel = str(info.get("channel") or info.get("uploader") or "")
    if "youtube" in extractor:
        if uploader_id.startswith("@"):
            return uploader_id
        url = str(info.get("uploader_url") or info.get("channel_url") or "")
        m = re.search(r"/(@[\w.\-]+)", url)
        if m:
            return m.group(1)
        return channel
    if "twitch" in extractor or "kick" in extractor:
        return uploader_id or channel
    return uploader_id or channel


def from_url(
    url: str,
    job_dir: Path,
    start: Optional[float] = None,
    end: Optional[float] = None,
    progress: Optional[ProgressFn] = None,
    max_height: int = 1080,
) -> Source:
    import yt_dlp  # imported lazily: slow to import

    job_dir.mkdir(parents=True, exist_ok=True)

    def hook(d: Dict[str, object]) -> None:
        if progress is None:
            return
        if d.get("status") == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            done = d.get("downloaded_bytes") or 0
            frac = float(done) / float(total) if total else 0.0
            progress(min(0.99, frac), "Downloading")
        elif d.get("status") == "finished":
            progress(1.0, "Downloaded")

    opts: Dict[str, object] = {
        "outtmpl": str(job_dir / "source.%(ext)s"),
        "format": (
            f"bv*[height<={max_height}][vcodec^=avc1]+ba[ext=m4a]/"
            f"bv*[height<={max_height}]+ba/b[height<={max_height}]/bv*+ba/b"
        ),
        "merge_output_format": "mp4",
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "progress_hooks": [hook],
        "ffmpeg_location": ffmpeg_bin() if Path(ffmpeg_bin()).exists() else None,
        "retries": 5,
        "fragment_retries": 10,
        "concurrent_fragment_downloads": 4,
        "windowsfilenames": True,
    }
    if start is not None or end is not None:
        from yt_dlp.utils import download_range_func

        opts["download_ranges"] = download_range_func(None, [(start or 0.0, end if end is not None else float("inf"))])
        opts["force_keyframes_at_cuts"] = True
    opts = {k: v for k, v in opts.items() if v is not None}

    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=True)
        if info is None:
            raise RuntimeError("The link returned nothing to download.")
        if info.get("_type") == "playlist" and info.get("entries"):
            info = next(e for e in info["entries"] if e)
        path = None
        for req in info.get("requested_downloads") or []:
            fp = req.get("filepath")
            if fp and Path(fp).exists():
                path = Path(fp)
        if path is None:
            candidates = sorted(job_dir.glob("source.*"), key=lambda p: p.stat().st_size, reverse=True)
            candidates = [p for p in candidates if p.suffix.lower() in (".mp4", ".mkv", ".webm", ".mov")]
            if not candidates:
                raise RuntimeError("Download finished but no video file was found.")
            path = candidates[0]

    extractor = str(info.get("extractor_key") or info.get("extractor") or "").lower()
    platform = "youtube" if "youtube" in extractor else extractor
    return Source(
        path=path,
        title=str(info.get("title") or ""),
        creator=str(info.get("channel") or info.get("uploader") or ""),
        handle=handle_from_info(info),
        platform=platform,
        url=str(info.get("webpage_url") or url),
        offset=float(start or 0.0),
        meta={
            k: info.get(k)
            for k in ("id", "title", "channel", "uploader", "uploader_id", "uploader_url", "channel_url", "duration", "extractor_key", "webpage_url")
        },
    )


def trim_local(src: Source, start: Optional[float], end: Optional[float], job_dir: Path) -> Source:
    """Cut a time range out of a local file so long recordings stay quick."""
    if start is None and end is None:
        return src
    import subprocess

    from .gpu import _creationflags

    dst = job_dir / "source_range.mp4"
    cmd = [ffmpeg_bin(), "-hide_banner", "-loglevel", "error", "-y"]
    if start:
        cmd += ["-ss", f"{start:.3f}"]
    cmd += ["-i", str(src.path)]
    if end is not None:
        cmd += ["-t", f"{max(1.0, end - (start or 0.0)):.3f}"]
    cmd += ["-map", "0:v:0", "-map", "0:a?", "-c", "copy", "-avoid_negative_ts", "make_zero", str(dst)]
    proc = subprocess.run(cmd, capture_output=True, creationflags=_creationflags())
    if proc.returncode != 0:
        # Stream copy can fail on odd containers; re-encode as a fallback.
        cmd = [ffmpeg_bin(), "-hide_banner", "-loglevel", "error", "-y"]
        if start:
            cmd += ["-ss", f"{start:.3f}"]
        cmd += ["-i", str(src.path)]
        if end is not None:
            cmd += ["-t", f"{max(1.0, end - (start or 0.0)):.3f}"]
        cmd += ["-c:v", "libx264", "-crf", "16", "-preset", "veryfast", "-c:a", "aac", "-b:a", "192k", str(dst)]
        proc = subprocess.run(cmd, capture_output=True, creationflags=_creationflags())
        if proc.returncode != 0:
            raise RuntimeError(proc.stderr.decode("utf-8", "replace")[-400:])
    src.path = dst
    src.offset = float(start or 0.0)
    return src
