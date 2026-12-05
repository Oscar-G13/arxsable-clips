"""One background thread that runs jobs and re-renders, one at a time (the GPU is shared)."""

from __future__ import annotations

import logging
import queue
import threading
from typing import Optional, Tuple

from .db import Database
from .pipeline import JobCancelled, Pipeline

log = logging.getLogger("arxclips.worker")


class Worker:
    def __init__(self, db: Database):
        self.db = db
        self.pipeline = Pipeline(db)
        self.q: "queue.Queue[Tuple[str, str]]" = queue.Queue()
        self.current: Optional[Tuple[str, str]] = None
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()

    def start(self) -> None:
        self.recover()
        self._thread = threading.Thread(target=self._run, name="arxclips-worker", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self.q.put(("stop", ""))

    def recover(self) -> None:
        """Requeue work that was interrupted by a restart."""
        for job in self.db.jobs_with_status("queued", "running"):
            self.db.update_job(job["id"], status="queued", message="Waiting")
            self.q.put(("job", job["id"]))
        for clip in self.db.clips_with_status("rendering", "queued"):
            job = self.db.get_job(clip["job_id"])
            if job and job["status"] == "done":
                self.db.update_clip(clip["id"], status="queued")
                self.q.put(("clip", clip["id"]))

    def submit_job(self, job_id: str) -> None:
        self.q.put(("job", job_id))

    def submit_render(self, clip_id: str) -> None:
        self.db.update_clip(clip_id, status="queued", error="")
        self.q.put(("clip", clip_id))

    def pending(self) -> int:
        return self.q.qsize()

    def _run(self) -> None:
        while not self._stop.is_set():
            kind, ident = self.q.get()
            if kind == "stop":
                break
            self.current = (kind, ident)
            try:
                if kind == "job":
                    job = self.db.get_job(ident)
                    if job and job["status"] in ("queued", "running"):
                        self.pipeline.process_job(ident)
                elif kind == "clip":
                    clip = self.db.get_clip(ident)
                    if clip and clip["status"] in ("queued", "pending", "failed", "ready"):
                        self.pipeline.render_clip_row(ident)
            except JobCancelled:
                pass
            except Exception:
                log.exception("Worker task %s %s failed", kind, ident)
            finally:
                self.current = None
