from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock
from uuid import uuid4

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

from backend.agents.pipeline import run_pipeline
from backend.agents.requirement_guard import (
    MAX_LENGTH,
    MIN_LENGTH,
    RULES,
    TEMPLATE,
    check_requirement,
)


# --------------------------------------------------
# CONFIGURATION
# --------------------------------------------------

PROJECT_ROOT = Path(__file__).resolve().parents[1]
OUTPUT_ROOT = PROJECT_ROOT / "generated_projects"

OUTPUT_ROOT.mkdir(parents=True, exist_ok=True)

STAGE_PROGRESS = {
    "queued": 0,
    "planning": 10,
    "architecting": 20,
    "building": 40,
    "reviewing": 70,
    "testing": 85,
    "packaging": 95,
    "completed": 100,
    "failed": 100,
}

app = FastAPI(
    title="HANDOFF",
    description="Software project workspace API",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ],
    allow_credentials=True,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)

executor = ThreadPoolExecutor(
    max_workers=1,
    thread_name_prefix="handoff-worker",
)

jobs = {}
jobs_lock = Lock()


# --------------------------------------------------
# REQUEST MODEL
# --------------------------------------------------

class ProjectRequest(BaseModel):
    requirement: str = Field(
        min_length=1,
        max_length=20000,
    )


# --------------------------------------------------
# JOB MANAGEMENT
# --------------------------------------------------

def append_log(job_id: str, stage: str, message: str):
    with jobs_lock:
        job = jobs.get(job_id)

        if job is None:
            return

        job["stage"] = stage
        job["progress"] = STAGE_PROGRESS.get(
            stage,
            job["progress"],
        )

        job["logs"].append({
            "stage": stage,
            "message": message,
            "time": datetime.now(timezone.utc).isoformat(),
        })

        job["logs"] = job["logs"][-200:]


def execute_job(job_id: str, requirement: str):
    with jobs_lock:
        jobs[job_id]["status"] = "running"
        jobs[job_id]["started_at"] = (
            datetime.now(timezone.utc).isoformat()
        )

    try:
        result = run_pipeline(
            requirement=requirement,
            output_root=str(OUTPUT_ROOT),
            max_repair_rounds=2,
            progress_callback=lambda stage, message: append_log(
                job_id, stage, message
            ),
        )

        delivered = result.get("status") == "DELIVERED"

        with jobs_lock:
            job = jobs[job_id]

            job["status"] = (
                "completed" if delivered else "failed"
            )
            job["stage"] = (
                "completed" if delivered else "failed"
            )
            job["progress"] = (
                100 if delivered else job["progress"]
            )
            job["result"] = result
            job["project_path"] = result.get("project_path")
            job["archive_path"] = result.get("archive_path")
            job["finished_at"] = (
                datetime.now(timezone.utc).isoformat()
            )

            job["logs"].append({
                "stage": job["stage"],
                "message": (
                    "Project delivered successfully."
                    if delivered
                    else result.get("error", result["status"])
                ),
                "time": datetime.now(timezone.utc).isoformat(),
            })

    except Exception as exc:
        with jobs_lock:
            job = jobs[job_id]
            job["status"] = "failed"
            job["stage"] = "failed"
            job["finished_at"] = (
                datetime.now(timezone.utc).isoformat()
            )
            job["result"] = {"error": str(exc)}

            job["logs"].append({
                "stage": "failed",
                "message": str(exc),
                "time": datetime.now(timezone.utc).isoformat(),
            })


# --------------------------------------------------
# HEALTH
# --------------------------------------------------

@app.get("/api/health")
def health():
    return {
        "status": "online",
        "service": "HANDOFF",
    }


# --------------------------------------------------
# REQUIREMENT CHECK AND TEMPLATE
# --------------------------------------------------

class RequirementCheckRequest(BaseModel):
    requirement: str = Field(default="", max_length=50000)


@app.get("/api/requirements/template")
def requirement_template():
    return {
        "template": TEMPLATE,
        "rules": RULES,
        "min_length": MIN_LENGTH,
        "max_length": MAX_LENGTH,
    }


@app.post("/api/requirements/check")
def requirement_check(request: RequirementCheckRequest):
    return check_requirement(request.requirement)


# --------------------------------------------------
# CREATE PROJECT
# --------------------------------------------------

@app.post("/api/projects", status_code=202)
def create_project(request: ProjectRequest):
    check = check_requirement(request.requirement)

    if check["verdict"] == "rejected":
        return JSONResponse(
            status_code=422,
            content={
                "detail": " ".join(check["problems"]),
                "problems": check["problems"],
                "template": TEMPLATE,
            },
        )

    with jobs_lock:
        active = any(
            job["status"] in {"queued", "running"}
            for job in jobs.values()
        )

        if active:
            raise HTTPException(
                status_code=409,
                detail="A project is already running.",
            )

        job_id = uuid4().hex

        jobs[job_id] = {
            "job_id": job_id,
            "status": "queued",
            "stage": "queued",
            "progress": 0,
            "requirement": request.requirement,
            "warnings": check["warnings"],
            "logs": [{
                "stage": "queued",
                "message": "Project added to the execution queue.",
                "time": datetime.now(timezone.utc).isoformat(),
            }],
            "result": None,
            "project_path": None,
            "archive_path": None,
            "started_at": None,
            "finished_at": None,
        }

        for warning in check["warnings"]:
            jobs[job_id]["logs"].append({
                "stage": "queued",
                "message": f"Warning: {warning}",
                "time": datetime.now(timezone.utc).isoformat(),
            })

    try:
        executor.submit(
            execute_job,
            job_id,
            request.requirement,
        )
    except Exception as exc:
        with jobs_lock:
            jobs[job_id]["status"] = "failed"
            jobs[job_id]["stage"] = "failed"
            jobs[job_id]["result"] = {"error": str(exc)}

        raise HTTPException(
            status_code=500,
            detail="Could not start project execution.",
        )

    return {
        "job_id": job_id,
        "status": "queued",
        "warnings": check["warnings"],
    }


# --------------------------------------------------
# JOB STATUS AND HISTORY
# --------------------------------------------------

@app.get("/api/jobs")
def list_jobs():
    with jobs_lock:
        return {
            "jobs": [
                {
                    "job_id": job["job_id"],
                    "status": job["status"],
                    "stage": job["stage"],
                    "progress": job["progress"],
                    "requirement": job["requirement"],
                }
                for job in reversed(list(jobs.values()))
            ]
        }


@app.get("/api/jobs/{job_id}")
def get_job(job_id: str):
    with jobs_lock:
        job = jobs.get(job_id)

        if job is None:
            raise HTTPException(
                status_code=404,
                detail="Job not found.",
            )

        return {
            **job,
            "logs": list(job["logs"]),
        }


# --------------------------------------------------
# PROJECT FILE EXPLORER
# --------------------------------------------------

def get_job_project(job_id: str) -> Path:
    with jobs_lock:
        job = jobs.get(job_id)

        if job is None:
            raise HTTPException(404, "Job not found.")

        project_value = job.get("project_path")

    if not project_value:
        raise HTTPException(
            409,
            "Project files are not available yet.",
        )

    root = Path(project_value).resolve()

    if (
        not root.is_dir()
        or not root.is_relative_to(OUTPUT_ROOT.resolve())
    ):
        raise HTTPException(404, "Project directory not found.")

    return root


@app.get("/api/jobs/{job_id}/files")
def list_project_files(job_id: str):
    root = get_job_project(job_id)

    excluded_directories = {
        ".git",
        ".venv",
        "venv",
        "__pycache__",
        "node_modules",
    }

    excluded_files = {
        ".env",
        "handoff_state.json",
        "handoff_state.json.tmp",
    }

    files = []

    for item in root.rglob("*"):
        if not item.is_file():
            continue

        relative = item.relative_to(root)

        if any(
            part in excluded_directories
            for part in relative.parts
        ):
            continue

        if (
            item.name in excluded_files
            or item.suffix in {
                ".pyc",
                ".db",
                ".sqlite",
                ".sqlite3",
            }
        ):
            continue

        files.append({
            "path": relative.as_posix(),
            "size": item.stat().st_size,
        })

    return {"files": sorted(files, key=lambda f: f["path"])}


@app.get("/api/jobs/{job_id}/files/{file_path:path}")
def read_project_file(job_id: str, file_path: str):
    root = get_job_project(job_id)
    target = (root / file_path).resolve()

    if (
        not target.is_relative_to(root)
        or not target.is_file()
        or target.name in {
            ".env",
            "handoff_state.json",
            "handoff_state.json.tmp",
        }
        or target.suffix in {
            ".db",
            ".sqlite",
            ".sqlite3",
            ".pyc",
        }
    ):
        raise HTTPException(404, "File not found.")

    if target.stat().st_size > 500_000:
        raise HTTPException(413, "File is too large to preview.")

    try:
        content = target.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        raise HTTPException(415, "File is not a text file.")

    return {
        "path": file_path,
        "content": content,
    }


# --------------------------------------------------
# PROJECT DOWNLOAD
# --------------------------------------------------

@app.get("/api/jobs/{job_id}/download")
def download_project(job_id: str):
    with jobs_lock:
        job = jobs.get(job_id)

        if job is None:
            raise HTTPException(404, "Job not found.")

        archive_value = job.get("archive_path")
        current_status = job["status"]

    if current_status != "completed" or not archive_value:
        raise HTTPException(
            409,
            "Project delivery has not completed.",
        )

    archive = Path(archive_value).resolve()

    if (
        not archive.is_file()
        or archive.suffix != ".zip"
        or not archive.is_relative_to(OUTPUT_ROOT.resolve())
    ):
        raise HTTPException(404, "Download archive not found.")

    return FileResponse(
        path=archive,
        filename=archive.name,
        media_type="application/zip",
    )