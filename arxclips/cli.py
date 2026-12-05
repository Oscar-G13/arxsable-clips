"""Command line: serve | run | selftest | doctor."""

from __future__ import annotations

import argparse
import json
import logging
import os
import shutil
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import __version__
from .config import REPO_ROOT, get_settings, reset_settings, secret

SAMPLES = REPO_ROOT / "samples"


def _setup_logging(verbose: bool) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("faster_whisper").setLevel(logging.WARNING)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="arxclips", description="Arx Clips Local")
    parser.add_argument("--data", help="data folder (default %%USERPROFILE%%\\ArxClips)")
    parser.add_argument("-v", "--verbose", action="store_true")
    sub = parser.add_subparsers(dest="cmd")

    p_serve = sub.add_parser("serve", help="start the web app")
    p_serve.add_argument("--host", default="127.0.0.1")
    p_serve.add_argument("--port", type=int, default=int(os.environ.get("ARXCLIPS_PORT", "8765")))

    p_run = sub.add_parser("run", help="make clips from a link or file without the web app")
    p_run.add_argument("source")
    p_run.add_argument("--start")
    p_run.add_argument("--end")
    p_run.add_argument("--max-clips", type=int)
    p_run.add_argument("--length", default="auto", choices=["auto", "short", "medium", "long"])
    p_run.add_argument("--framing", default="auto", choices=["auto", "face", "action", "split", "fit"])
    p_run.add_argument("--creator", help="credit handle or text, e.g. @someone")
    p_run.add_argument("--credit", default="auto", help="auto (links only), on, off, or your own text")
    p_run.add_argument("--brand", default="auto", help="auto (links only), on (Settings brand), off, or your own text")
    p_run.add_argument("--no-captions", action="store_true")
    p_run.add_argument("--no-emojis", action="store_true")
    p_run.add_argument("--no-render", action="store_true")
    p_run.add_argument("--transcript-fixture", help=argparse.SUPPRESS)
    p_run.add_argument("--llm-fixture", help=argparse.SUPPRESS)

    p_self = sub.add_parser("selftest", help="check the whole pipeline on the bundled sample")
    p_self.add_argument("--quick", action="store_true", help="skip Whisper and the language model (fixtures)")
    p_self.add_argument("--url", help="also download the first 40 s of this link")
    p_self.add_argument("--report", help="write the JSON report here")
    p_self.add_argument("--keep", action="store_true", help="keep the selftest data folder")

    sub.add_parser("doctor", help="print what the app can see on this machine")
    sub.add_parser("prefetch", help="download the Whisper model now so the first job starts fast")

    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # titles with emoji on a Windows console or log file
        except (AttributeError, ValueError):
            pass
    args = parser.parse_args(argv)
    _setup_logging(args.verbose)
    if args.data:
        reset_settings(Path(args.data))

    if args.cmd == "serve":
        return cmd_serve(args)
    if args.cmd == "run":
        return cmd_run(args)
    if args.cmd == "selftest":
        return cmd_selftest(args)
    if args.cmd == "doctor":
        return cmd_doctor()
    if args.cmd == "prefetch":
        return cmd_prefetch()
    parser.print_help()
    return 0


def cmd_serve(args) -> int:
    import uvicorn

    from .server import create_app

    app = create_app()
    print(f"Arx Clips Local {__version__} on http://localhost:{args.port}  (data: {get_settings().data_dir})")
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")
    return 0


def _run_job(source: str, options: Dict[str, Any], data_dir: Optional[Path] = None) -> Dict[str, Any]:
    from .db import Database
    from .ingest import is_url
    from .pipeline import Pipeline

    s = get_settings()
    db = Database(s.data_dir / "arxclips.db")
    kind = "url" if is_url(source) else "file"
    if kind == "file":
        source = str(Path(source).expanduser().resolve())
    job_id = db.create_job(kind, source, options)
    pipe = Pipeline(db)

    import threading

    done = threading.Event()

    def watch() -> None:
        last = ""
        while not done.is_set():
            job = db.get_job(job_id)
            if job:
                line = f"  {job['progress'] * 100:5.1f}%  {job['stage']}  {job['message'] if job['message'] != job['stage'] else ''}"
                if line != last:
                    print(line, flush=True)
                    last = line
            time.sleep(1.0)

    t = threading.Thread(target=watch, daemon=True)
    t.start()
    t0 = time.time()
    pipe.process_job(job_id)
    done.set()
    t.join(timeout=2)
    job = db.get_job(job_id) or {}
    job["clips"] = db.clips_for_job(job_id)
    job["elapsed"] = round(time.time() - t0, 1)
    return job


def cmd_run(args) -> int:
    from . import llm

    if args.llm_fixture:
        llm.use_fixture(Path(args.llm_fixture))
    options: Dict[str, Any] = {
        "clip_length": args.length, "framing": args.framing,
        "captions": not args.no_captions, "emojis": not args.no_emojis, "render": not args.no_render,
    }
    for key in ("start", "end"):
        if getattr(args, key):
            options[key] = getattr(args, key)
    from .overlays import job_overlay_options

    job_overlay_options({"brand": args.brand, "credit": args.credit, "creator": args.creator or ""}, options)
    if args.max_clips:
        options["max_clips"] = args.max_clips
    if args.transcript_fixture:
        options["transcript_fixture"] = str(Path(args.transcript_fixture).resolve())
    job = _run_job(args.source, options)
    if job.get("status") != "done":
        print(f"FAILED: {job.get('error')}")
        return 1
    print(f"\n{len(job['clips'])} clips in {job['elapsed']}s  ({job.get('title')})")
    for c in job["clips"]:
        print(f"  [{c['score']:3d}] {c['start']:7.1f}-{c['end']:7.1f}  {c['layout_used'] or '-':6s} {c['topic_title'][:24]:24s} {c['title']}")
        if c.get("file"):
            print(f"        {c['file']}")
    return 0


# ---------------------------------------------------------------------------
# Self test
# ---------------------------------------------------------------------------
class Report:
    def __init__(self) -> None:
        self.checks: List[Dict[str, Any]] = []

    def add(self, name: str, ok: Optional[bool], detail: str = "", hard: bool = True) -> None:
        status = "PASS" if ok else ("WARN" if (ok is None or not hard) else "FAIL")
        self.checks.append({"check": name, "status": status, "detail": detail})
        print(f"[{status}] {name}: {detail}", flush=True)

    @property
    def failed(self) -> bool:
        return any(c["status"] == "FAIL" for c in self.checks)


def cmd_selftest(args) -> int:
    from . import gpu, llm
    from .media import probe

    report = Report()
    sample = SAMPLES / "selftest.mp4"
    words_fixture = SAMPLES / "selftest_words.json"
    llm_fixture = SAMPLES / "selftest_llm.json"
    expected = json.loads((SAMPLES / "selftest_expected.json").read_text(encoding="utf-8"))

    work = Path(get_settings().data_dir) / "selftest"
    if work.exists():
        shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True, exist_ok=True)
    # Run against a throwaway data folder so the real library stays clean,
    # but keep the user's settings (brand, caption size, model choice).
    real = get_settings()
    s = reset_settings(work)
    s.update({k: v for k, v in real.as_dict().items() if k != "export_dir"})

    # 1. Tools ------------------------------------------------------------------
    summary = gpu.summary()
    report.add("ffmpeg", "unavailable" not in str(summary["ffmpeg"]), str(summary["ffmpeg"]))
    has_nvidia = bool(summary["gpu"])
    report.add("GPU visible", has_nvidia or None, str(summary["gpu"] or "no NVIDIA GPU found"), hard=False)
    if has_nvidia:
        report.add("CUDA for Whisper", summary["cuda_devices"] > 0, f"{summary['cuda_devices']} device(s); dll dirs: {len(summary['dll_dirs'])}")
        report.add("NVENC encoder", bool(summary["nvenc"]), f"encoder: {summary['encoder']}")
    else:
        report.add("Encoder", True, f"{summary['encoder']} (CPU)")
    try:
        import yt_dlp

        report.add("yt-dlp", True, yt_dlp.version.__version__)
    except Exception as exc:
        report.add("yt-dlp", False, str(exc))

    # 2. Language model -----------------------------------------------------------
    provider_name = "fixture"
    if args.quick:
        llm.use_fixture(llm_fixture)
    else:
        prov = llm.get_provider()
        provider_name = prov.name if prov else "rules"
        if prov is None:
            report.add("Language model", None, "no API key or Ollama found; rules will pick clips", hard=False)
        else:
            try:
                from pydantic import BaseModel

                class Ping(BaseModel):
                    ok: bool

                schema = {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"], "additionalProperties": False}
                t0 = time.time()
                r = llm.call_structured(prov, "Reply with JSON.", "Return {\"ok\": true}.", Ping, schema, "ping")
                report.add("Language model", r.ok, f"{prov.name} {prov.model} answered in {time.time() - t0:.1f}s")
            except Exception as exc:
                report.add("Language model", False, f"{prov.name} {prov.model}: {type(exc).__name__}: {str(exc)[:300]}")

    # 3. Full pipeline on the sample ------------------------------------------------
    options: Dict[str, Any] = {"clip_length": "auto", "max_clips": 4, "credit_mode": "custom", "creator": "@selftest", "brand_mode": "on"}
    if args.quick:
        options["transcript_fixture"] = str(words_fixture)
    t0 = time.time()
    job = _run_job(str(sample), options)
    report.add("Pipeline finished", job.get("status") == "done", job.get("error") or f"{job.get('elapsed')}s")
    if job.get("status") != "done":
        return _finish(report, args, work)

    folder = work / "jobs" / job["id"]
    transcript = json.loads((folder / "transcript.json").read_text(encoding="utf-8"))
    text = " ".join(w["text"] for w in transcript["words"]).lower()
    n_words = len(transcript["words"])
    report.add(
        "Transcript",
        n_words >= expected["min_words"] and all(k in text for k in expected["must_hear"]),
        f"{n_words} words via {transcript['source']}; heard: " + ", ".join(k for k in expected["must_hear"] if k in text),
    )
    topics = job.get("topics") or []
    report.add("Topic split", len(topics) >= 2, " | ".join(f"{t['title']} {t['start']:.0f}-{t['end']:.0f}s" for t in topics))
    clips = job["clips"]
    report.add("Clips found", len(clips) >= 2, f"{len(clips)} clips, scored by {provider_name}")

    # Each subject in the sample has a marker word; no clip may carry two subjects.
    marker_hits = []
    for c in clips:
        body = (c["text"] or "").lower()
        hits = [name for name, words in expected["subjects"].items() if any(w in body for w in words)]
        marker_hits.append(hits)
    mixed = [i + 1 for i, h in enumerate(marker_hits) if len(h) > 1]
    covered = sorted({h for hits in marker_hits for h in hits})
    report.add("Clips stay on one topic", not mixed, f"subjects covered: {', '.join(covered) or 'none'}" + (f"; mixed clips: {mixed}" if mixed else ""))
    report.add("Separate clips per subject", len(covered) >= 2, f"{len(covered)} subjects have their own clip")

    for c in clips:
        name = f"Clip {c['rank'] + 1} render"
        if c["status"] != "ready" or not c.get("file"):
            report.add(name, False, c.get("error") or c["status"])
            continue
        info = probe(Path(c["file"]))
        dur_ok = abs(info.duration - (c["end"] - c["start"])) < 1.0
        ok = info.width == 1080 and info.height == 1920 and info.has_audio and dur_ok
        report.add(name, ok, f"{info.width}x{info.height} {info.duration:.1f}s audio={info.has_audio} layout={c['layout_used']} score={c['score']}")
    face_clips = [c for c in clips if c["layout_used"] == "face"]
    report.add("Face tracking", bool(face_clips), f"{len(face_clips)} of {len(clips)} clips framed on the face")

    # Your own files (monologues) get no brand tag or credit unless asked for.
    from .overlays import job_overlay_options, resolve_brand, resolve_credit

    own = job_overlay_options({})
    own_brand = resolve_brand(own, "file", s)
    own_credit = resolve_credit(own, "file", "", s)
    report.add(
        "Own files: no tag or credit by default",
        not any(own_brand.values()) and not own_credit,
        f"brand={own_brand['text'] or 'none'} credit={own_credit or 'none'} (links: brand={resolve_brand(own, 'url', s)['text'] or 'none'})",
    )

    # 4. Split layout on the gameplay sample ------------------------------------------
    gp = SAMPLES / "selftest_gameplay.mp4"
    if gp.exists():
        from .framing import plan_framing

        info = probe(gp)
        plan = plan_framing(gp, 0.0, min(12.0, info.duration), "auto")
        report.add("Facecam split layout", plan.layout == "split", f"picked {plan.layout}: {plan.reason}")

    # 5. Link download -------------------------------------------------------------------
    if args.url:
        from .ingest import from_url

        try:
            t0 = time.time()
            src = from_url(args.url, work / "url-test", 0.0, 40.0)
            info = probe(src.path)
            report.add("Link download", info.duration > 5, f"{info.width}x{info.height} {info.duration:.0f}s from {src.platform}, credit '{src.credit}' in {time.time() - t0:.0f}s")
        except Exception as exc:
            report.add("Link download", False, f"{type(exc).__name__}: {str(exc)[:400]}")

    return _finish(report, args, work, job)


def _finish(report: Report, args, work: Path, job: Optional[Dict[str, Any]] = None) -> int:
    out = {
        "version": __version__,
        "when": time.strftime("%Y-%m-%d %H:%M:%S"),
        "result": "FAIL" if report.failed else "PASS",
        "checks": report.checks,
        "clips": [
            {k: c.get(k) for k in ("rank", "start", "end", "score", "title", "topic_title", "layout_used", "file", "status")}
            for c in (job or {}).get("clips", [])
        ],
    }
    path = Path(args.report) if args.report else work / "selftest-report.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(f"\nSELFTEST {out['result']}  (report: {path})")
    return 1 if report.failed else 0


def cmd_prefetch() -> int:
    from faster_whisper.utils import download_model

    name = get_settings()["whisper_model"]
    print(f"Downloading Whisper {name} ...", flush=True)
    path = download_model(name)
    print(f"Whisper {name} ready at {path}")
    return 0


def cmd_doctor() -> int:
    from . import gpu

    s = get_settings()
    info = {
        "version": __version__,
        "python": sys.version.split()[0],
        "data_dir": str(s.data_dir),
        "export_dir": str(s.export_dir),
        "anthropic_key": bool(secret("ANTHROPIC_API_KEY")),
        "openai_key": bool(secret("OPENAI_API_KEY")),
        "llm_provider": s["llm_provider"],
        "anthropic_model": s["anthropic_model"],
        "whisper_model": s["whisper_model"],
        "deno": shutil.which("deno"),
        "ffmpeg_path": shutil.which(gpu.ffmpeg_bin()) or gpu.ffmpeg_bin(),
        **gpu.summary(),
    }
    try:
        import yt_dlp

        info["yt_dlp"] = yt_dlp.version.__version__
    except Exception as exc:
        info["yt_dlp"] = f"missing ({exc})"
    print(json.dumps(info, indent=2, default=str))
    return 0
