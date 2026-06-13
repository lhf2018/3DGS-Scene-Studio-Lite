"""Download full-resolution nerfstudio sample images for 3DGS testing."""
from __future__ import annotations

import io
import json
import ssl
import urllib.request
from pathlib import Path

from PIL import Image

HF_MIRROR = "https://hf-mirror.com"
DATASET = "nerfstudioteam/datasets"
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) 3DGS-SampleDownloader/3.0"
JPEG_QUALITY = 96

DATASETS = [
    (
        "00_推荐_poster_原图JPG_100张",
        "poster",
        "images",
        "Nerfstudio 海报小人，100 张原图分辨率环绕照，重建效果最好的官方小物体示例。",
    ),
    (
        "01_dozer_原图JPG_100张",
        "dozer",
        "images",
        "Nerfstudio 推土机模型，100 张原图分辨率，中等复杂度物体。",
    ),
    (
        "02_redwoods2_高清JPG_100张",
        "redwoods2",
        "images_2",
        "Nerfstudio 红杉林场景，100 张，适合练习大场景（非小物体）。",
    ),
]


def open_url(url: str, timeout: int = 180) -> bytes:
    ctx = ssl.create_default_context()
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
        return resp.read()


def list_image_paths(scene: str, tier: str) -> list[str]:
    url = (
        f"{HF_MIRROR}/api/datasets/{DATASET}/tree/main/{scene}/"
        f"{tier}?recursive=false&expand=false"
    )
    items = json.loads(open_url(url, timeout=60).decode("utf-8"))
    return sorted(item["path"] for item in items if item.get("type") == "file")


def download_bytes(remote_path: str) -> bytes:
    url = f"{HF_MIRROR}/datasets/{DATASET}/resolve/main/{remote_path}"
    return open_url(url, timeout=240)


def save_as_jpg(data: bytes, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if data[:3] == b"\xff\xd8\xff":
        dest.write_bytes(data)
        return
    with Image.open(io.BytesIO(data)) as img:
        rgb = img.convert("RGB")
        rgb.save(dest, format="JPEG", quality=JPEG_QUALITY)


def main() -> None:
    out_root = Path("G:/测试中")
    out_root.mkdir(parents=True, exist_ok=True)

    guide_lines = [
        "3DGS 高质量标准示例图片（升级版）",
        "=" * 40,
        "",
        "来源：Nerfstudio 官方数据集 + 本地合成椅子示例",
        "格式：标准 JPG，连续编号 frame_00001.jpg ...",
        "",
        "★ 小物体首选：00_推荐_poster_原图JPG_100张",
        "★ 想看椅子：03_合成椅子_示例JPG_72张",
        "",
        "── 拍摄要点 ──",
        "数量 30~100 张 | 重叠约 70% | 绕物体一圈 + 上下补拍 | 用 JPG",
        "",
        "── 子文件夹 ──",
        "",
    ]

    for folder_name, scene, tier, desc in DATASETS:
        print(f"\n=== {scene}/{tier} -> {folder_name} ===")
        paths = list_image_paths(scene, tier)
        scene_dir = out_root / folder_name
        scene_dir.mkdir(parents=True, exist_ok=True)

        ok = 0
        for i, remote_path in enumerate(paths, start=1):
            dest = scene_dir / f"frame_{i:05d}.jpg"
            if dest.exists() and dest.stat().st_size > 80000:
                head = dest.read_bytes()[:3]
                if head == b"\xff\xd8\xff":
                    ok += 1
                    continue
                print(f"  repair {dest.name}")
            print(f"  [{i}/{len(paths)}] {Path(remote_path).name}")
            raw = download_bytes(remote_path)
            save_as_jpg(raw, dest)
            ok += 1

        guide_lines.append(f"{folder_name}/  ({tier})")
        guide_lines.append(f"  {desc}")
        guide_lines.append(f"  共 {ok} 张 JPG")
        guide_lines.append("")

    guide_path = out_root / "拍摄指南.txt"
    guide_path.write_text("\n".join(guide_lines), encoding="utf-8")
    print(f"\nDone. {guide_path}")


if __name__ == "__main__":
    main()
