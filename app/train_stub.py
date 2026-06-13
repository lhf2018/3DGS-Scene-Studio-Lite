from __future__ import annotations

import argparse
import math
import random
import time
from pathlib import Path


def generate_demo_ply(target: Path, count: int = 25000) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    random.seed(42)

    with target.open("w", encoding="utf-8") as f:
        f.write("ply\n")
        f.write("format ascii 1.0\n")
        f.write(f"element vertex {count}\n")
        f.write("property float x\n")
        f.write("property float y\n")
        f.write("property float z\n")
        f.write("property uchar red\n")
        f.write("property uchar green\n")
        f.write("property uchar blue\n")
        f.write("end_header\n")

        for i in range(count):
            t = i / max(1, count - 1)
            angle = 24.0 * math.pi * t
            radius = 0.15 + 1.2 * t
            x = radius * math.cos(angle) + random.uniform(-0.015, 0.015)
            y = radius * math.sin(angle) + random.uniform(-0.015, 0.015)
            z = 1.6 * (t - 0.5) + random.uniform(-0.02, 0.02)
            r = int(90 + 165 * (1 - t))
            g = int(80 + 140 * abs(math.sin(angle * 0.25)))
            b = int(120 + 120 * t)
            f.write(f"{x:.6f} {y:.6f} {z:.6f} {r} {g} {b}\n")


def main() -> int:
    parser = argparse.ArgumentParser(description="Fallback demo train pipeline")
    parser.add_argument("--task-id", required=True)
    parser.add_argument("--data-root", required=True)
    args = parser.parse_args()

    data_root = Path(args.data_root)
    task_id = args.task_id

    output_dir = data_root / "output" / task_id
    models_dir = data_root / "static" / "models"
    output_dir.mkdir(parents=True, exist_ok=True)
    models_dir.mkdir(parents=True, exist_ok=True)

    # Simulate work to make polling UI behavior visible in local demo.
    time.sleep(3)

    model_path = models_dir / f"{task_id}.ply"
    generate_demo_ply(model_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

