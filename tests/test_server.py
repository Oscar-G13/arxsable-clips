"""End-to-end API test: job from a file, review edits, re-render, export, zip, settings.

Uses the bundled sample, its word-timing fixture and the language-model fixture,
so it needs ffmpeg but no GPU, network or API key.
"""
from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from arxclips import llm
from arxclips.media import probe
from arxclips.server import create_app

ROOT = Path(__file__).resolve().parents[1]
SAMPLES = ROOT / "samples"


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    data = tmp_path_factory.mktemp("data")
    llm.use_fixture(SAMPLES / "selftest_llm.json")
    app = create_app(data_dir=data, start_worker=False)
    with TestClient(app) as client:
        yield client, app, data
    llm.use_fixture(None)


def run_job(client, app, payload):
    r = client.post("/api/jobs", json=payload)
    assert r.status_code == 200, r.text
    job_id = r.json()["id"]
    db = app.state.db
    opts = db.get_job(job_id)["options"]
    opts["transcript_fixture"] = str(SAMPLES / "selftest_words.json")
    db.update_job(job_id, options=opts)
    app.state.worker.pipeline.process_job(job_id)
    return job_id


def test_health_and_index(env):
    client, _, _ = env
    h = client.get("/api/health").json()
    assert "ffmpeg" in h and "provider" in h
    page = client.get("/")
    assert page.status_code == 200 and "app.js" in page.text
    assert client.get("/web/app.js").status_code == 200


def test_bad_inputs(env):
    client, _, _ = env
    assert client.post("/api/jobs", json={}).status_code == 400
    assert client.post("/api/jobs", json={"path": "C:/nope/missing.mp4"}).status_code == 400
    assert client.post("/api/jobs", json={"path": str(SAMPLES / "selftest.mp4"), "start": "abc"}).status_code == 400
    assert client.get("/api/jobs/doesnotexist").status_code == 404


def test_full_review_flow(env):
    client, app, data = env
    job_id = run_job(client, app, {
        "path": str(SAMPLES / "selftest.mp4"), "max_clips": 3, "credit": "custom", "creator": "@tester",
        "brand": "on", "clip_length": "auto",
    })
    job = client.get(f"/api/jobs/{job_id}").json()
    assert job["status"] == "done", job.get("error")
    assert job["credit"] == "clip: @tester"
    assert all(c["brand"] and c["credit"] for c in job["clips"])
    assert len(job["topics"]) == 3
    clips = sorted(job["clips"], key=lambda c: -c["score"])
    assert len(clips) == 3 and all(c["has_file"] for c in clips)
    assert [c["score"] for c in clips] == sorted([c["score"] for c in clips], reverse=True)

    listed = client.get("/api/jobs").json()
    assert any(j["id"] == job_id and j["ready_count"] == 3 for j in listed)

    v = client.get(f"/api/clips/{clips[0]['id']}/video")
    assert v.status_code == 200 and v.headers["content-type"] == "video/mp4"
    assert client.get(f"/api/clips/{clips[0]['id']}/thumb").status_code == 200

    # Nudge the end of the best clip, drop captions, then re-render it.
    c = clips[0]
    too_short = client.patch(f"/api/clips/{c['id']}", json={"start": c["start"], "end": c["start"] + 1})
    assert too_short.status_code == 400
    r = client.patch(f"/api/clips/{c['id']}", json={"end": c["end"] - 1.0, "captions": False, "render": False})
    assert r.status_code == 200
    edited = r.json()
    assert edited["end"] == pytest.approx(c["end"] - 1.0, abs=1e-3) and edited["captions"] is False
    app.state.worker.pipeline.render_clip_row(c["id"])
    after = client.get(f"/api/jobs/{job_id}").json()
    redone = next(x for x in after["clips"] if x["id"] == c["id"])
    assert redone["status"] == "ready"
    info = probe(Path(app.state.db.get_clip(c["id"])["file"]))
    assert abs(info.duration - (redone["end"] - redone["start"])) < 0.25
    assert (info.width, info.height) == (1080, 1920)

    # Unknown framing is refused.
    assert client.patch(f"/api/clips/{c['id']}", json={"framing": "sideways"}).status_code == 400

    # Pick two clips and export them.
    for x in clips[:2]:
        assert client.patch(f"/api/clips/{x['id']}", json={"selected": True}).status_code == 200
    client.patch(f"/api/clips/{clips[2]['id']}", json={"selected": False})
    ex = client.post(f"/api/jobs/{job_id}/export", json={})
    assert ex.status_code == 200, ex.text
    files = ex.json()["files"]
    assert len(files) == 2 and all(Path(f).exists() for f in files)
    assert all(Path(f).name.endswith("].mp4") for f in files)

    ids = ",".join(x["id"] for x in clips)
    z = client.get(f"/api/jobs/{job_id}/export.zip", params={"ids": ids})
    assert z.status_code == 200
    names = zipfile.ZipFile(io.BytesIO(z.content)).namelist()
    assert len(names) == 3

    # Open-folder refuses paths outside the export folder.
    assert client.post("/api/open-folder", json={"path": str(data.parent)}).status_code == 400

    # Delete removes the job and its files.
    assert client.delete(f"/api/jobs/{job_id}").status_code == 200
    assert client.get(f"/api/jobs/{job_id}").status_code == 404


def test_settings_roundtrip_and_logo(env):
    client, _, _ = env
    s = client.get("/api/settings").json()
    assert "keys" in s and set(s["keys"]) == {"anthropic", "openai"}
    r = client.put("/api/settings", json={"brand_text": "GTA 6 AUTOPSY", "keys": {"anthropic": True}})
    assert r.status_code == 200
    assert client.get("/api/settings").json()["brand_text"] == "GTA 6 AUTOPSY"
    bad = client.post("/api/settings/logo", files={"file": ("x.gif", b"GIF89a", "image/gif")})
    assert bad.status_code == 400
    png = io.BytesIO()
    from PIL import Image

    Image.new("RGBA", (64, 64), (255, 0, 0, 128)).save(png, "PNG")
    ok = client.post("/api/settings/logo", files={"file": ("logo.png", png.getvalue(), "image/png")})
    assert ok.status_code == 200 and Path(ok.json()["path"]).exists()
    assert client.delete("/api/settings/logo").status_code == 200
    assert client.get("/api/settings").json()["brand_logo_path"] == ""


def test_upload_creates_job(env):
    client, app, _ = env
    data = (SAMPLES / "selftest_gameplay.mp4").read_bytes()
    r = client.post("/api/jobs/upload", files={"file": ("my clip?.mp4", data, "video/mp4")},
                    data={"clip_length": "short", "framing": "action", "creator": "@someone"})
    assert r.status_code == 200
    job = app.state.db.get_job(r.json()["id"])
    assert Path(job["source"]).exists() and "?" not in Path(job["source"]).name
    assert job["options"]["clip_length"] == "short" and job["options"]["framing"] == "action"
    client.delete(f"/api/jobs/{job['id']}")


def capture_renders(monkeypatch):
    from arxclips import pipeline

    seen = []

    def fake_render(job, progress=None):
        seen.append({"brand": job.brand_text, "logo": job.brand_logo, "credit": job.credit_text, "captions": job.captions})
        job.out.parent.mkdir(parents=True, exist_ok=True)
        job.out.write_bytes(b"")
        return {}

    monkeypatch.setattr(pipeline, "render_clip", fake_render)
    return seen


def test_monologue_defaults_have_no_brand_or_credit(env, monkeypatch):
    client, app, _ = env
    seen = capture_renders(monkeypatch)
    job_id = run_job(client, app, {"path": str(SAMPLES / "selftest.mp4"), "max_clips": 2})
    job = client.get(f"/api/jobs/{job_id}").json()
    assert job["status"] == "done", job.get("error")
    assert job["credit"] == ""
    assert job["options"]["brand_mode"] == "auto" and job["options"]["credit_mode"] == "auto"
    assert all(not c["brand"] and not c["credit"] and c["captions"] for c in job["clips"])
    assert seen and all(r["brand"] == "" and r["credit"] == "" and r["captions"] for r in seen)

    # Turning the brand tag on for one clip afterwards uses the Settings brand.
    c = job["clips"][0]
    seen.clear()
    client.patch(f"/api/clips/{c['id']}", json={"brand": True, "render": False})
    app.state.worker.pipeline.render_clip_row(c["id"])
    assert seen[-1]["brand"] == client.get("/api/settings").json()["brand_text"]
    client.delete(f"/api/jobs/{job_id}")


def test_monologue_with_own_tag_and_credit(env, monkeypatch):
    client, app, _ = env
    seen = capture_renders(monkeypatch)
    job_id = run_job(client, app, {"path": str(SAMPLES / "selftest.mp4"), "max_clips": 1,
                                   "brand": "custom", "brand_text": "OSCAR UNFILTERED",
                                   "credit": "custom", "creator": "Filmed by Oscar"})
    job = client.get(f"/api/jobs/{job_id}").json()
    assert job["credit"] == "Filmed by Oscar"
    assert seen[0]["brand"] == "OSCAR UNFILTERED" and seen[0]["logo"] == "" and seen[0]["credit"] == "Filmed by Oscar"
    client.delete(f"/api/jobs/{job_id}")
