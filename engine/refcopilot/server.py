"""Local HTTP API used by the RefCoPilot plugin. Binds to 127.0.0.1 only."""
from __future__ import annotations

import json
import logging
import os
import re
import time
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

from . import __version__
from .ableton.client import LiveClient, LiveNotConnected, apply_to_live
from .analysis import stems as stems_mod
from .analysis.pipeline import analyse
from .audio_io import SourceError, load_source
from .config import data_dir, export_dir
from .export.midi import build_midi, safe_filename
from .export.report import render
from .library.index import SampleLibrary

log = logging.getLogger("refcopilot")
app = FastAPI(title="RefCoPilot engine", version=__version__)
_pool = ThreadPoolExecutor(max_workers=1)  # one heavy job at a time
_jobs: dict[str, dict] = {}
_lock = threading.Lock()
library = SampleLibrary()




def _new_job(kind: str) -> dict:
    job = {"id": uuid.uuid4().hex[:12], "kind": kind, "status": "queued", "progress": 0.0, "message": "Queued"}
    with _lock:
        _jobs[job["id"]] = job
    return job


JOB_ID = re.compile(r"^[0-9a-f]{12}$")
JOB_RETENTION_DAYS = 60


def _jobs_dir() -> str:
    d = os.path.join(data_dir(), "jobs")
    os.makedirs(d, exist_ok=True)
    return d


def _save(job: dict) -> None:
    """Finished analyses are kept on disk so a restarted engine (new Live session) still
    knows them: the plugin restores its last report and can apply it to Live."""
    path = os.path.join(_jobs_dir(), f"{job['id']}.json")
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(job, fh)
    os.replace(tmp, path)


def _load(job_id: str) -> dict | None:
    if not JOB_ID.match(job_id):
        return None
    path = os.path.join(_jobs_dir(), f"{job_id}.json")
    try:
        with open(path, encoding="utf-8") as fh:
            job = json.load(fh)
    except (OSError, ValueError):
        return None
    with _lock:
        _jobs[job_id] = job
    return job


def _prune_old_jobs() -> None:
    cutoff = time.time() - JOB_RETENTION_DAYS * 86400
    for name in os.listdir(_jobs_dir()):
        path = os.path.join(_jobs_dir(), name)
        try:
            if os.path.getmtime(path) < cutoff:
                os.remove(path)
        except OSError:
            pass


def _get(job_id: str) -> dict:
    job = _jobs.get(job_id) or _load(job_id)
    if not job:
        raise HTTPException(404, "Unknown job")
    return job


def _public(job: dict) -> dict:
    out = {k: v for k, v in job.items() if not k.startswith("_")}
    if "result" in out:
        out["result"] = {k: v for k, v in out["result"].items() if not k.startswith("_")}
    return out


class AnalyzeRequest(BaseModel):
    source: str               # local path or direct http(s) audio URL
    use_stems: bool = True
    bpm: float | None = None  # optional override if the tempo guess is half/double


class ApplyRequest(BaseModel):
    tempo: bool = True
    locators: bool = True
    guide_clips: bool = False


class IndexRequest(BaseModel):
    folders: list[str]


@app.get("/health")
def health():
    live = None
    try:
        live = LiveClient(timeout=0.5).ping()
    except Exception:
        pass
    return {"ok": True, "version": __version__, "stems_available": stems_mod.demucs_available(),
            "library": library.stats(), "live": live}


@app.post("/analyze")
def start_analysis(req: AnalyzeRequest):
    job = _new_job("analysis")

    def run():
        cleanup = None
        try:
            job.update(status="running", message="Loading audio…")
            # Downloading counts for the first 15% of the progress bar, analysis for the rest.
            audio, cleanup = load_source(req.source, lambda p, m: job.update(progress=round(0.15 * p, 2), message=m))
            result = analyse(audio, lambda p, m: job.update(progress=round(0.15 + 0.85 * p, 2), message=m),
                             use_stems=req.use_stems, bpm_hint=req.bpm)
            _attach_samples(result)
            job["result"] = result
            job["report"] = render(result)
            job.update(status="done", progress=1.0, message="Done")
            try:
                _save(job)
            except OSError:
                log.warning("couldn't save job %s", job["id"], exc_info=True)
        except SourceError as exc:
            job.update(status="error", error=str(exc), message=str(exc))
        except Exception as exc:
            log.exception("analysis failed")
            job.update(status="error", error=f"Analysis failed: {exc}", message="Analysis failed")
        finally:
            if cleanup:
                cleanup()

    _pool.submit(run)
    return {"job_id": job["id"]}


def _attach_samples(result: dict) -> None:
    hits = result.get("_drum_hits") or {}
    if hits and library.stats()["total"]:
        result["samples"] = library.match(hits)


@app.get("/jobs/{job_id}")
def job_status(job_id: str):
    return _public(_get(job_id))


@app.post("/jobs/{job_id}/rematch")
def rematch(job_id: str):
    job = _get(job_id)
    if "result" not in job:
        raise HTTPException(409, "Analysis not finished")
    _attach_samples(job["result"])
    job["report"] = render(job["result"])
    _save(job)
    return _public(job)


@app.post("/jobs/{job_id}/midi")
def export_midi(job_id: str):
    job = _get(job_id)
    if "result" not in job:
        raise HTTPException(409, "Analysis not finished")
    path = os.path.join(export_dir(), f"RefCoPilot - {safe_filename(job['result']['name'])}.mid")
    build_midi(job["result"], path)
    return {"path": path}


@app.get("/jobs/{job_id}/midi")
def download_midi(job_id: str):
    path = export_midi(job_id)["path"]
    return FileResponse(path, media_type="audio/midi", filename=os.path.basename(path))


@app.post("/jobs/{job_id}/apply")
def apply(job_id: str, req: ApplyRequest):
    job = _get(job_id)
    if "result" not in job:
        raise HTTPException(409, "Analysis not finished")
    try:
        return apply_to_live(job["result"], tempo=req.tempo, locators=req.locators, guide_clips=req.guide_clips)
    except LiveNotConnected as exc:
        raise HTTPException(503, str(exc))
    except RuntimeError as exc:
        raise HTTPException(502, f"Live refused: {exc}")


@app.get("/library")
def library_stats():
    return library.stats()


@app.post("/library/index")
def index_library(req: IndexRequest):
    job = _new_job("library")

    def run():
        try:
            job.update(status="running")
            stats = library.index(req.folders, lambda p, m: job.update(progress=round(p, 2), message=m))
            job.update(status="done", progress=1.0, message="Library indexed", result=stats)
        except Exception as exc:
            log.exception("indexing failed")
            job.update(status="error", error=str(exc), message=str(exc))

    _pool.submit(run)
    return {"job_id": job["id"]}


try:
    _prune_old_jobs()
except OSError:
    pass
