"""Local web app: http://localhost:8765 (bound to this computer only)."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
import os
import re
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import Body, FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import __version__
from .config import FONTS_DIR, WEB_DIR, get_settings, secret
from .db import Database
from .overlays import job_overlay_options
from .ingest import is_url, parse_time
from .pipeline import delete_job_files, job_dir
from .worker import Worker

log = logging.getLogger("arxclips.server")

FRAMINGS = {"auto", "face", "action", "split", "fit"}
LENGTHS = {"auto", "short", "medium", "long"}


def create_app(data_dir: Optional[Path] = None, start_worker: bool = True) -> FastAPI:
    settings = get_settings()
    if data_dir is not None:
        from .config import reset_settings

        settings = reset_settings(Path(data_dir))
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    db = Database(settings.data_dir / "arxclips.db")
    worker = Worker(db)
    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if start_worker:
            worker.start()
        try:
            yield
        finally:
            worker.stop()

    app = FastAPI(title="Arx Clips Local", version=__version__, lifespan=lifespan)
    app.state.db = db
    app.state.worker = worker

    # ----- pages ------------------------------------------------------------
    @app.get("/", response_class=HTMLResponse)
    def index() -> HTMLResponse:
        return HTMLResponse((WEB_DIR / "index.html").read_text(encoding="utf-8"))

    app.mount("/web", StaticFiles(directory=str(WEB_DIR)), name="web")
    app.mount("/fonts", StaticFiles(directory=str(FONTS_DIR)), name="fonts")

    # ----- health -----------------------------------------------------------
    @app.get("/api/health")
    def health() -> Dict[str, Any]:
        from . import gpu

        s = get_settings()
        provider = s["llm_provider"]
        if provider == "auto":
            provider = "anthropic" if secret("ANTHROPIC_API_KEY") else "openai" if secret("OPENAI_API_KEY") else "ollama or rules"
        return {
            "ok": True,
            "version": __version__,
            "provider": provider,
            "anthropic_model": s["anthropic_model"],
            "whisper_model": s["whisper_model"],
            "data_dir": str(s.data_dir),
            "export_dir": str(s.export_dir),
            "queue": worker.pending(),
            "busy": worker.current,
            **gpu.summary(),
        }

    # ----- jobs -------------------------------------------------------------
    def _job_options(payload: Dict[str, Any]) -> Dict[str, Any]:
        opts: Dict[str, Any] = {}
        for key in ("start", "end"):
            val = (payload.get(key) or "").strip() if isinstance(payload.get(key), str) else payload.get(key)
            if val not in (None, ""):
                try:
                    parse_time(str(val))
                except ValueError as exc:
                    raise HTTPException(400, str(exc))
                opts[key] = str(val)
        length = (payload.get("clip_length") or "auto").lower()
        opts["clip_length"] = length if length in LENGTHS else "auto"
        framing = (payload.get("framing") or "auto").lower()
        opts["framing"] = framing if framing in FRAMINGS else "auto"
        try:
            opts["max_clips"] = max(1, min(30, int(payload.get("max_clips") or get_settings()["max_clips"])))
        except (TypeError, ValueError):
            opts["max_clips"] = get_settings()["max_clips"]
        for key in ("captions", "emojis"):
            if key in payload:
                opts[key] = _truthy(payload[key])
        job_overlay_options(payload, opts)
        lang = (payload.get("language") or "").strip()
        if lang:
            opts["language"] = lang[:8]
        return opts

    @app.post("/api/jobs")
    def create_job(payload: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
        source = (payload.get("url") or payload.get("path") or "").strip().strip('"')
        if not source:
            raise HTTPException(400, "Paste a link or a file path.")
        if is_url(source):
            kind = "url"
        else:
            p = Path(source).expanduser()
            if not p.is_file():
                raise HTTPException(400, f"File not found: {source}")
            kind, source = "file", str(p.resolve())
        job_id = db.create_job(kind, source, _job_options(payload))
        worker.submit_job(job_id)
        return {"id": job_id}

    @app.post("/api/jobs/upload")
    async def upload_job(
        file: UploadFile = File(...),
        start: str = Form(""), end: str = Form(""), clip_length: str = Form("auto"),
        framing: str = Form("auto"), max_clips: str = Form(""), captions: str = Form("true"),
        emojis: str = Form("true"), credit: str = Form("auto"), creator: str = Form(""),
        brand: str = Form("auto"), brand_text: str = Form(""),
    ) -> Dict[str, Any]:
        uploads = get_settings().data_dir / "uploads"
        uploads.mkdir(parents=True, exist_ok=True)
        name = _safe_name(file.filename or "upload.mp4")
        dst = uploads / f"{time.strftime('%Y%m%d-%H%M%S')}-{name}"
        with dst.open("wb") as fh:
            while True:
                chunk = await file.read(8 * 1024 * 1024)
                if not chunk:
                    break
                fh.write(chunk)
        opts = _job_options({
            "start": start, "end": end, "clip_length": clip_length, "framing": framing,
            "max_clips": max_clips, "captions": captions, "emojis": emojis, "credit": credit, "creator": creator,
            "brand": brand, "brand_text": brand_text,
        })
        job_id = db.create_job("file", str(dst), opts)
        worker.submit_job(job_id)
        return {"id": job_id}

    @app.get("/api/jobs")
    def list_jobs() -> List[Dict[str, Any]]:
        out = []
        for job in db.list_jobs():
            clips = db.clips_for_job(job["id"])
            job["clip_count"] = len(clips)
            job["ready_count"] = sum(1 for c in clips if c["status"] == "ready")
            job["best_score"] = max((c["score"] for c in clips), default=0)
            first_ready = next((c for c in clips if c["status"] == "ready"), None)
            job["thumb_clip"] = first_ready["id"] if first_ready else None
            out.append(job)
        return out

    @app.get("/api/jobs/{job_id}")
    def get_job(job_id: str) -> Dict[str, Any]:
        job = db.get_job(job_id)
        if job is None:
            raise HTTPException(404, "No such job")
        job["clips"] = [_clip_public(c) for c in db.clips_for_job(job_id)]
        return job

    @app.delete("/api/jobs/{job_id}")
    def delete_job(job_id: str) -> Dict[str, Any]:
        if db.get_job(job_id) is None:
            raise HTTPException(404, "No such job")
        db.delete_job(job_id)
        delete_job_files(job_id)
        return {"ok": True}

    @app.post("/api/jobs/{job_id}/retry")
    def retry_job(job_id: str) -> Dict[str, Any]:
        job = db.get_job(job_id)
        if job is None:
            raise HTTPException(404, "No such job")
        db.update_job(job_id, status="queued", error="", progress=0, stage="Waiting")
        worker.submit_job(job_id)
        return {"ok": True}

    # ----- clips ------------------------------------------------------------
    def _clip_public(c: Dict[str, Any]) -> Dict[str, Any]:
        c = dict(c)
        c.pop("caption_plan", None)
        c["has_file"] = bool(c.get("file")) and Path(c["file"]).exists()
        c["duration"] = round(c["end"] - c["start"], 2)
        c["version"] = int(c.get("updated") or 0)
        return c

    @app.patch("/api/clips/{clip_id}")
    def update_clip(clip_id: str, payload: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
        clip = db.get_clip(clip_id)
        if clip is None:
            raise HTTPException(404, "No such clip")
        changes: Dict[str, Any] = {}
        needs_render = False
        job = db.get_job(clip["job_id"]) or {}
        if "start" in payload or "end" in payload:
            start = float(payload.get("start", clip["start"]))
            end = float(payload.get("end", clip["end"]))
            start = max(0.0, start)
            if job.get("duration"):
                end = min(float(job["duration"]), end)
            if end - start < 3:
                raise HTTPException(400, "A clip needs at least 3 seconds.")
            changes.update(start=round(start, 3), end=round(end, 3))
            needs_render = True
        if "framing" in payload:
            f = str(payload["framing"]).lower()
            if f not in FRAMINGS:
                raise HTTPException(400, "Unknown framing")
            changes["framing"] = f
            needs_render = True
        for key in ("captions", "emojis", "credit", "brand"):
            if key in payload:
                changes[key] = _truthy(payload[key])
                needs_render = True
        if "selected" in payload:
            changes["selected"] = _truthy(payload["selected"])
        if "title" in payload:
            changes["title"] = str(payload["title"])[:120]
        if changes:
            db.update_clip(clip_id, **changes)
        if needs_render and _truthy(payload.get("render", True)):
            worker.submit_render(clip_id)
        return _clip_public(db.get_clip(clip_id))

    @app.post("/api/clips/{clip_id}/render")
    def rerender(clip_id: str) -> Dict[str, Any]:
        if db.get_clip(clip_id) is None:
            raise HTTPException(404, "No such clip")
        worker.submit_render(clip_id)
        return {"ok": True}

    @app.get("/api/clips/{clip_id}/video")
    def clip_video(clip_id: str):
        clip = db.get_clip(clip_id)
        if clip is None or not clip.get("file") or not Path(clip["file"]).exists():
            raise HTTPException(404, "Not rendered yet")
        return FileResponse(clip["file"], media_type="video/mp4", headers={"Cache-Control": "no-store"})

    @app.get("/api/clips/{clip_id}/thumb")
    def clip_thumb(clip_id: str):
        clip = db.get_clip(clip_id)
        if clip is None or not clip.get("thumb") or not Path(clip["thumb"]).exists():
            raise HTTPException(404, "No thumbnail")
        return FileResponse(clip["thumb"], media_type="image/jpeg", headers={"Cache-Control": "no-store"})

    # ----- export -----------------------------------------------------------
    @app.post("/api/jobs/{job_id}/export")
    def export(job_id: str, payload: Dict[str, Any] = Body(default={})) -> Dict[str, Any]:
        job = db.get_job(job_id)
        if job is None:
            raise HTTPException(404, "No such job")
        clips = _pick_clips(job_id, payload.get("clip_ids"))
        if not clips:
            raise HTTPException(400, "Pick at least one rendered clip.")
        dest = get_settings().export_dir / _safe_name(f"{time.strftime('%Y-%m-%d')} {job['title'] or job_id}")[:120]
        dest.mkdir(parents=True, exist_ok=True)
        files = []
        for c in clips:
            name = _safe_name(f"{c['rank'] + 1:02d} - {c['title'] or 'clip'} [{c['score']}].mp4")
            target = dest / name
            shutil.copy2(c["file"], target)
            db.update_clip(c["id"], exported=str(target))
            files.append(str(target))
        return {"folder": str(dest), "files": files}

    @app.get("/api/jobs/{job_id}/export.zip")
    def export_zip(job_id: str, ids: str = ""):
        job = db.get_job(job_id)
        if job is None:
            raise HTTPException(404, "No such job")
        clips = _pick_clips(job_id, [i for i in ids.split(",") if i] or None)
        if not clips:
            raise HTTPException(400, "Pick at least one rendered clip.")
        zpath = job_dir(job_id) / "export.zip"
        with zipfile.ZipFile(zpath, "w", compression=zipfile.ZIP_STORED) as zf:
            for c in clips:
                zf.write(c["file"], _safe_name(f"{c['rank'] + 1:02d} - {c['title'] or 'clip'} [{c['score']}].mp4"))
        return FileResponse(str(zpath), media_type="application/zip", filename=_safe_name(f"{job['title'] or job_id} clips.zip"))

    def _pick_clips(job_id: str, ids: Optional[List[str]]) -> List[Dict[str, Any]]:
        clips = [c for c in db.clips_for_job(job_id) if c["status"] == "ready" and c.get("file") and Path(c["file"]).exists()]
        if ids:
            wanted = set(ids)
            clips = [c for c in clips if c["id"] in wanted]
        else:
            clips = [c for c in clips if c["selected"]]
        return clips

    @app.post("/api/open-folder")
    def open_folder(payload: Dict[str, Any] = Body(default={})) -> Dict[str, Any]:
        base = get_settings().export_dir.resolve()
        target = Path(payload.get("path") or base).resolve()
        # Only folders inside the export folder can be opened.
        if base != target and base not in target.parents:
            raise HTTPException(400, "Only the export folder can be opened.")
        target.mkdir(parents=True, exist_ok=True)
        if sys.platform == "win32":
            os.startfile(str(target))  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(target)])
        else:
            subprocess.Popen(["xdg-open", str(target)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return {"ok": True, "folder": str(target)}

    # ----- settings ---------------------------------------------------------
    @app.get("/api/settings")
    def get_settings_api() -> Dict[str, Any]:
        s = get_settings()
        return {
            **s.as_dict(),
            "keys": {
                "anthropic": bool(secret("ANTHROPIC_API_KEY")),
                "openai": bool(secret("OPENAI_API_KEY")),
            },
        }

    @app.put("/api/settings")
    def put_settings(payload: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
        payload.pop("keys", None)
        return get_settings().update(payload)

    @app.post("/api/settings/logo")
    async def upload_logo(file: UploadFile = File(...)) -> Dict[str, Any]:
        folder = get_settings().data_dir / "brand"
        folder.mkdir(parents=True, exist_ok=True)
        suffix = Path(file.filename or "logo.png").suffix.lower()
        if suffix not in (".png", ".webp", ".jpg", ".jpeg"):
            raise HTTPException(400, "Use a PNG (transparent works best), WEBP or JPG.")
        dst = folder / f"logo{suffix}"
        dst.write_bytes(await file.read())
        get_settings().update({"brand_logo_path": str(dst)})
        return {"path": str(dst)}

    @app.delete("/api/settings/logo")
    def remove_logo() -> Dict[str, Any]:
        get_settings().update({"brand_logo_path": ""})
        return {"ok": True}

    @app.exception_handler(Exception)
    async def _unhandled(request, exc):  # pragma: no cover
        log.exception("Unhandled error")
        return JSONResponse({"detail": f"{type(exc).__name__}: {exc}"}, status_code=500)

    return app


def _truthy(v: Any) -> bool:
    if isinstance(v, bool):
        return v
    return str(v).strip().lower() in ("1", "true", "yes", "on")


def _safe_name(name: str) -> str:
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", name).strip().rstrip(".")
    return re.sub(r"\s+", " ", name) or "clip"
