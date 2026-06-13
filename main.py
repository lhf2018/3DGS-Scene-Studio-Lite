from __future__ import annotations

import io
import json
import os
import uuid
from datetime import datetime
from pathlib import Path
import shutil
import shutil as shell_shutil

from PIL import Image

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles

from app.config import load_settings
from app.models import UploadResponse
from app.sample_profiles import try_attach_bundle_transforms
from app.task_manager import QueueFullError, TaskManager

settings = load_settings()
task_manager = TaskManager(settings=settings)

app = FastAPI(title="3DGS Scene Studio Lite", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.mount("/models", StaticFiles(directory=str(settings.models_dir)), name="models")
app.mount("/app", StaticFiles(directory="static/app", html=True), name="app")


@app.middleware("http")
async def disable_cache_for_static(request: Request, call_next):
    response = await call_next(request)
    path = request.url.path
    if path.startswith("/app/") or path.startswith("/models/"):
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        response.headers["Pragma"] = "no-cache"
        response.headers["Expires"] = "0"
    return response


@app.get("/", include_in_schema=False)
async def root() -> RedirectResponse:
    return RedirectResponse(url="/app/")


@app.post("/upload", response_model=UploadResponse)
async def upload_images(files: list[UploadFile] = File(...)) -> UploadResponse:
    file_count = len(files)
    if file_count < 1:
        raise HTTPException(status_code=400, detail="No files uploaded.")

    task_id = uuid.uuid4().hex
    task_upload_dir = settings.uploads_dir / task_id
    task_upload_dir.mkdir(parents=True, exist_ok=True)

    allowed_suffixes = {".jpg", ".jpeg", ".png"}
    max_bytes = settings.max_image_mb * 1024 * 1024
    image_count = 0

    try:
        for index, upload in enumerate(files, start=1):
            name = upload.filename or ""
            suffix = Path(name).suffix.lower()
            if name.lower().endswith("transforms.json"):
                raw = await upload.read()
                await upload.close()
                if not raw:
                    raise HTTPException(status_code=400, detail="Empty transforms.json")
                try:
                    parsed = json.loads(raw.decode("utf-8-sig"))
                    (task_upload_dir / "transforms.json").write_text(
                        json.dumps(parsed, indent=4),
                        encoding="utf-8",
                    )
                except json.JSONDecodeError as exc:
                    raise HTTPException(
                        status_code=400,
                        detail=f"Invalid transforms.json: {exc}",
                    ) from exc
                continue

            if suffix not in allowed_suffixes:
                raise HTTPException(status_code=400, detail=f"Unsupported file type: {suffix}")
            if upload.content_type and not upload.content_type.startswith("image/"):
                raise HTTPException(status_code=400, detail="Non-image file detected.")

            raw = await upload.read()
            await upload.close()
            if len(raw) > max_bytes:
                raise HTTPException(
                    status_code=413,
                    detail=f"{upload.filename} exceeds per-file limit {settings.max_image_mb}MB.",
                )
            if not raw:
                raise HTTPException(status_code=400, detail=f"Empty file: {upload.filename}")

            stem = Path(upload.filename or f"image_{index:05d}").stem
            out_path = task_upload_dir / f"{stem}.jpg"
            try:
                with Image.open(io.BytesIO(raw)) as img:
                    img.convert("RGB").save(out_path, format="JPEG", quality=92)
            except Exception as exc:
                raise HTTPException(
                    status_code=400,
                    detail=f"Cannot read image {upload.filename}: {exc}",
                ) from exc
            image_count += 1

        if image_count < settings.min_images_per_task or image_count > settings.max_images_per_task:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"Image count must be {settings.min_images_per_task}~"
                    f"{settings.max_images_per_task}."
                ),
            )

        attached_profile = try_attach_bundle_transforms(task_upload_dir)

        record = task_manager.create_task(task_id=task_id)
    except QueueFullError as exc:
        shutil.rmtree(task_upload_dir, ignore_errors=True)
        raise HTTPException(status_code=429, detail=str(exc)) from exc
    except HTTPException:
        shutil.rmtree(task_upload_dir, ignore_errors=True)
        raise
    except Exception as exc:  # noqa: BLE001
        shutil.rmtree(task_upload_dir, ignore_errors=True)
        raise HTTPException(status_code=500, detail=f"Upload failed: {exc}") from exc

    return UploadResponse(
        task_id=record.task_id,
        status=record.status,
        sample_profile=attached_profile,
    )


@app.get("/status/{task_id}")
async def get_task_status(task_id: str) -> dict:
    record = task_manager.get_task(task_id=task_id)
    if record is not None:
        return record.model_dump()

    # Fallback for service restarts: in-memory task state may be lost,
    # but a completed model file can still be served.
    model_path = settings.models_dir / f"{task_id}.ply"
    if model_path.exists():
        now = datetime.utcnow()
        return {
            "task_id": task_id,
            "status": "done",
            "progress": 100,
            "created_at": now,
            "started_at": None,
            "finished_at": now,
            "ply_url": f"/models/{task_id}.ply",
            "error_msg": None,
            "queue_position": None,
        }

    raise HTTPException(status_code=404, detail="Task not found.")


@app.get("/scene/{task_id}", include_in_schema=False)
async def scene(task_id: str) -> RedirectResponse:
    return RedirectResponse(url=f"/app/?task_id={task_id}")


@app.get("/runtime-check")
async def runtime_check() -> dict:
    train_script = settings.train_script_path
    script_exists = bool(train_script) and Path(train_script).exists()
    env_colmap = os.getenv("COLMAP_PATH")
    env_ffmpeg = os.getenv("FFMPEG_PATH")
    env_ns_process = os.getenv("NS_PROCESS_DATA_PATH")
    env_ns_train = os.getenv("NS_TRAIN_PATH")
    env_ns_export = os.getenv("NS_EXPORT_PATH")

    def _exists(p: str | None) -> bool:
        return bool(p) and Path(p).exists()

    return {
        "use_train_stub": settings.use_train_stub,
        "train_script_path": train_script or None,
        "train_script_exists": script_exists,
        "env_colmap_path": env_colmap,
        "env_colmap_exists": _exists(env_colmap),
        "env_ffmpeg_path": env_ffmpeg,
        "env_ffmpeg_exists": _exists(env_ffmpeg),
        "env_ns_process_data_path": env_ns_process,
        "env_ns_process_data_exists": _exists(env_ns_process),
        "env_ns_train_path": env_ns_train,
        "env_ns_train_exists": _exists(env_ns_train),
        "env_ns_export_path": env_ns_export,
        "env_ns_export_exists": _exists(env_ns_export),
        "which_colmap": shell_shutil.which("colmap"),
        "which_ffmpeg": shell_shutil.which("ffmpeg"),
        "which_ns_process_data": shell_shutil.which("ns-process-data"),
        "which_ns_train": shell_shutil.which("ns-train"),
        "which_ns_export": shell_shutil.which("ns-export"),
    }


if __name__ == "__main__":
    import uvicorn

    host = os.getenv("APP_HOST", "127.0.0.1")
    port = int(os.getenv("APP_PORT", "8000"))
    reload_enabled = os.getenv("APP_RELOAD", "0") == "1"

    uvicorn.run("main:app", host=host, port=port, reload=reload_enabled)
