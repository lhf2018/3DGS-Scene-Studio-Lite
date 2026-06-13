from __future__ import annotations

import subprocess
import sys
import threading
from collections import deque
from datetime import datetime
from pathlib import Path
from queue import Queue

from .config import Settings
from .models import TaskRecord


class QueueFullError(Exception):
    pass


class TaskManager:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._tasks: dict[str, TaskRecord] = {}
        self._pending_queue: deque[str] = deque()
        self._run_queue: Queue[str] = Queue()
        self._lock = threading.RLock()
        self._running_count = 0

        self._ensure_dirs()
        self._start_workers()

    def _ensure_dirs(self) -> None:
        self.settings.uploads_dir.mkdir(parents=True, exist_ok=True)
        self.settings.output_dir.mkdir(parents=True, exist_ok=True)
        self.settings.models_dir.mkdir(parents=True, exist_ok=True)
        self.settings.logs_dir.mkdir(parents=True, exist_ok=True)

    def _start_workers(self) -> None:
        for idx in range(self.settings.max_concurrent_train):
            t = threading.Thread(target=self._worker, name=f"trainer-{idx}", daemon=True)
            t.start()

    def create_task(self, task_id: str) -> TaskRecord:
        with self._lock:
            if len(self._pending_queue) >= self.settings.max_pending_queue:
                raise QueueFullError(
                    f"Pending queue limit reached: {self.settings.max_pending_queue}"
                )
            record = TaskRecord(task_id=task_id, status="pending", progress=0)
            self._tasks[task_id] = record
            self._pending_queue.append(task_id)
            record.queue_position = len(self._pending_queue)
            self._run_queue.put(task_id)
            return record

    def get_task(self, task_id: str) -> TaskRecord | None:
        with self._lock:
            record = self._tasks.get(task_id)
            if record is None:
                return None
            return self._refresh_queue_position(record)

    def _refresh_queue_position(self, record: TaskRecord) -> TaskRecord:
        if record.status == "pending":
            try:
                record.queue_position = list(self._pending_queue).index(record.task_id) + 1
            except ValueError:
                record.queue_position = None
        else:
            record.queue_position = None
        return record

    def _worker(self) -> None:
        while True:
            task_id = self._run_queue.get()
            try:
                self._run_task(task_id)
            finally:
                self._run_queue.task_done()

    def _run_task(self, task_id: str) -> None:
        with self._lock:
            record = self._tasks.get(task_id)
            if record is None:
                return
            try:
                self._pending_queue.remove(task_id)
            except ValueError:
                pass
            self._running_count += 1
            record.status = "running"
            record.started_at = datetime.utcnow()
            record.progress = 5
            record.queue_position = None

        try:
            return_code, error_msg = self._invoke_trainer(task_id)
            model_path = self.settings.models_dir / f"{task_id}.ply"
            if return_code == 0 and model_path.exists():
                with self._lock:
                    task = self._tasks.get(task_id)
                    if task:
                        task.status = "done"
                        task.progress = 100
                        task.finished_at = datetime.utcnow()
                        task.ply_url = f"/models/{task_id}.ply"
                        task.error_msg = None
            else:
                with self._lock:
                    task = self._tasks.get(task_id)
                    if task:
                        task.status = "failed"
                        task.progress = 100
                        task.finished_at = datetime.utcnow()
                        task.error_msg = error_msg or "Training process exited abnormally."
        except Exception as exc:  # noqa: BLE001
            with self._lock:
                task = self._tasks.get(task_id)
                if task:
                    task.status = "failed"
                    task.progress = 100
                    task.finished_at = datetime.utcnow()
                    task.error_msg = f"Training pipeline error: {exc}"
        finally:
            with self._lock:
                self._running_count = max(0, self._running_count - 1)

    def _invoke_trainer(self, task_id: str) -> tuple[int, str | None]:
        output_dir = self.settings.output_dir / task_id
        output_dir.mkdir(parents=True, exist_ok=True)
        log_path = self.settings.logs_dir / f"{task_id}.log"

        try:
            cmd = self._build_train_command(task_id)
            with log_path.open("w", encoding="utf-8") as logf:
                logf.write(f"[{datetime.utcnow().isoformat()}] Running: {' '.join(cmd)}\n")
                completed = subprocess.run(
                    cmd,
                    stdout=logf,
                    stderr=logf,
                    text=True,
                    cwd=str(Path.cwd()),
                    check=False,
                )
            if completed.returncode == 0:
                return 0, None
            return completed.returncode, self._build_task_error(log_path)
        except Exception as exc:  # noqa: BLE001
            with log_path.open("a", encoding="utf-8") as logf:
                logf.write(f"\nException: {exc}\n")
            return 1, f"Training launcher error: {exc}"

    def _build_task_error(self, log_path: Path) -> str:
        try:
            text = log_path.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            return f"Training failed. Check log: {log_path}"

        if "JSONDecodeError" in text and "transforms.json" in text:
            return (
                "transforms.json 格式错误（含 BOM 或非法 JSON）。"
                "请重新上传 04_椅子特写 文件夹中的 transforms.json；服务已修复，直接重试即可。"
            )
        if "COLMAP quality too low" in text:
            return (
                "COLMAP 位姿估计失败：大部分照片未能匹配（常见原因：画面太单调、无纹理、"
                "或重叠不足）。若用的是旧版「合成椅子」样例，请重新从 G:\\测试中\\03_合成椅子_示例JPG_72张 "
                "上传（已更新为带棋盘格纹理的 120 张）；或改用 00_推荐_poster_原图JPG_100张 验证流程。"
            )
        if "Failed to create any sparse model" in text or "No good initial image pair found" in text:
            return (
                "COLMAP重建失败：图像重叠或视角变化不足。建议使用至少 12~20 张照片，"
                "相邻照片重叠约 70%，环绕目标拍摄并避免模糊/强反光。"
            )
        if "Could not find ffmpeg" in text:
            return "训练依赖缺失：未找到 ffmpeg，请检查 FFMPEG_PATH。"
        if "Missing dependency: 'ns-process-data'" in text:
            return "训练依赖缺失：未找到 ns-process-data，请检查虚拟环境和 PATH。"
        if "No module named 'sklearn'" in text:
            return "训练依赖缺失：未安装 scikit-learn（sklearn）。请在项目虚拟环境安装后重试。"
        if (
            "Invalid data found when processing input" in text
            or "huffman table decode error" in text
            or "Output file is empty, nothing was encoded" in text
        ):
            return (
                "图片无法被 ffmpeg 解码（常见原因：PNG 被命名为 .jpg，或文件损坏）。"
                "请重新上传；若使用 G:\\测试中 示例图，先运行 scripts/download_sample_images.py 修复。"
            )
        return f"Training failed. Check log: {log_path}"

    def _build_train_command(self, task_id: str) -> list[str]:
        if self.settings.train_script_path:
            script = Path(self.settings.train_script_path)
            ext = script.suffix.lower()
            if ext == ".py":
                return [sys.executable, str(script), task_id]
            if ext == ".ps1":
                return [
                    "powershell",
                    "-NoProfile",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-File",
                    str(script),
                    task_id,
                ]
            return [str(script), task_id]

        if not self.settings.use_train_stub:
            raise RuntimeError(
                "TRAIN_SCRIPT_PATH is not configured. "
                "Set TRAIN_SCRIPT_PATH to your real COLMAP/nerfstudio script, "
                "or set USE_TRAIN_STUB=1 for demo mode."
            )

        return [
            sys.executable,
            "-m",
            "app.train_stub",
            "--task-id",
            task_id,
            "--data-root",
            str(self.settings.data_root),
        ]
