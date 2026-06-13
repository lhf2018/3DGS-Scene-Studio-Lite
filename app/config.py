from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


@dataclass(frozen=True)
class Settings:
    data_root: Path
    max_concurrent_train: int
    max_pending_queue: int
    min_images_per_task: int
    max_images_per_task: int
    max_image_mb: int
    train_script_path: str
    use_train_stub: bool

    @property
    def uploads_dir(self) -> Path:
        return self.data_root / "uploads"

    @property
    def output_dir(self) -> Path:
        return self.data_root / "output"

    @property
    def models_dir(self) -> Path:
        return self.data_root / "static" / "models"

    @property
    def logs_dir(self) -> Path:
        return self.data_root / "logs"


def load_settings() -> Settings:
    load_dotenv(override=False)
    data_root = Path(os.getenv("DATA_ROOT", "./data")).resolve()
    return Settings(
        data_root=data_root,
        max_concurrent_train=max(1, int(os.getenv("MAX_CONCURRENT_TRAIN", "1"))),
        max_pending_queue=max(1, int(os.getenv("MAX_PENDING_QUEUE", "10"))),
        min_images_per_task=max(1, int(os.getenv("MIN_IMAGES_PER_TASK", "3"))),
        max_images_per_task=max(1, int(os.getenv("MAX_IMAGES_PER_TASK", "200"))),
        max_image_mb=max(1, int(os.getenv("MAX_IMAGE_MB", "20"))),
        train_script_path=os.getenv("TRAIN_SCRIPT_PATH", "").strip(),
        use_train_stub=os.getenv("USE_TRAIN_STUB", "0") == "1",
    )
