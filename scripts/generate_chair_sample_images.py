"""Generate chair-centric multi-view images with matplotlib-extracted camera poses."""
from __future__ import annotations

import io
import json
import shutil
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
from PIL import Image
from mpl_toolkits.mplot3d.proj3d import proj_transform

OUT_DIR = Path("G:/测试中/04_椅子特写_推荐JPG_100张")
IMG_W, IMG_H = 1080, 1080
DPI = 120


def cell_color(base: tuple[float, float, float], cell_id: int, jitter: float = 0.06) -> tuple[float, float, float]:
    rng = np.random.default_rng(cell_id)
    return tuple(max(0.0, min(1.0, c + rng.uniform(-jitter, jitter))) for c in base)


def checkerboard_floor(ax, squares: int = 10, extent: float = 0.42) -> None:
    n = squares + 1
    x = np.linspace(-extent, extent, n)
    y = np.linspace(-extent, extent, n)
    X, Y = np.meshgrid(x, y)
    Z = np.zeros_like(X)
    facecolors = np.zeros((squares, squares, 3))
    light, dark = (0.82, 0.82, 0.82), (0.58, 0.58, 0.58)
    for i in range(squares):
        for j in range(squares):
            facecolors[i, j] = light if (i + j) % 2 == 0 else dark
    ax.plot_surface(X, Y, Z, facecolors=facecolors, shade=False, linewidth=0, antialiased=False)


def draw_textured_box(
    ax, x, y, z, dx, dy, dz, base_rgb, divisions: int = 5, cell_seed: int = 0,
) -> None:
    sx, sy, sz = dx / divisions, dy / divisions, dz / divisions
    for i in range(divisions):
        for j in range(divisions):
            for k in range(divisions):
                cid = cell_seed + i * 100 + j * 10 + k
                ax.bar3d(
                    x + i * sx, y + j * sy, z + k * sz,
                    sx, sy, sz,
                    color=cell_color(base_rgb, cid),
                    shade=False, alpha=1.0, linewidth=0,
                )


def draw_chair(ax) -> None:
    draw_textured_box(ax, -0.38, -0.38, 0.48, 0.76, 0.76, 0.09, (0.45, 0.30, 0.15), cell_seed=1000)
    draw_textured_box(ax, -0.38, 0.28, 0.48, 0.76, 0.09, 0.58, (0.50, 0.22, 0.18), cell_seed=2000)
    leg_h, leg_w = 0.48, 0.09
    seed = 3000
    for lx, ly in [(-0.30, -0.30), (0.21, -0.30), (-0.30, 0.21), (0.21, 0.21)]:
        draw_textured_box(ax, lx, ly, 0.0, leg_w, leg_w, leg_h, (0.22, 0.14, 0.10), cell_seed=seed)
        seed += 500


def extract_matplotlib_c2w(ax) -> np.ndarray:
    """Camera-to-world matrix aligned with the matplotlib 3D view."""
    fig = ax.get_figure()
    fig.canvas.draw()
    eye = np.array(ax._get_camera_loc(), dtype=np.float64)
    cx, cy, cz, dx, dy, dz = ax._get_w_centers_ranges()
    center = np.array([cx, cy, cz], dtype=np.float64)
    forward = center - eye
    forward /= np.linalg.norm(forward)
    up_world = np.array([0.0, 0.0, 1.0], dtype=np.float64)
    right = np.cross(forward, up_world)
    if np.linalg.norm(right) < 1e-8:
        right = np.array([1.0, 0.0, 0.0], dtype=np.float64)
    right /= np.linalg.norm(right)
    up = np.cross(right, forward)
    up /= np.linalg.norm(up)
    c2w = np.eye(4, dtype=np.float64)
    c2w[:3, 0] = right
    c2w[:3, 1] = up
    c2w[:3, 2] = -forward
    c2w[:3, 3] = eye
    return c2w


def estimate_focal(ax) -> float:
    """Estimate focal length in pixels from matplotlib projection."""
    fig = ax.get_figure()
    fig.canvas.draw()
    eye = ax._get_camera_loc()
    cx, cy, cz, dx, dy, dz = ax._get_w_centers_ranges()
    center = np.array([cx, cy, cz], dtype=np.float64)
    depth = np.linalg.norm(eye - center)
    fls: list[float] = []
    for off in (
        np.array([dx * 0.2, 0.0, 0.0]),
        np.array([0.0, dy * 0.2, 0.0]),
        np.array([0.0, 0.0, dz * 0.2]),
    ):
        p1 = center + off

        def pix(pt: np.ndarray) -> np.ndarray:
            x, y, _ = proj_transform(*pt, ax.get_proj())
            return ax.transData.transform((x, y))

        du = float(np.linalg.norm(pix(p1) - pix(center)))
        du_w = float(np.linalg.norm(off))
        if du > 1e-3:
            fls.append(du * depth / du_w)
    return float(np.mean(fls)) if fls else float(IMG_W)


def render_frame(elev: float, azim: float) -> tuple[Image.Image, np.ndarray, float]:
    fig = plt.figure(figsize=(IMG_W / DPI, IMG_H / DPI), dpi=DPI)
    ax = fig.add_subplot(111, projection="3d")
    checkerboard_floor(ax)
    draw_chair(ax)
    ax.set_xlim(-0.52, 0.52)
    ax.set_ylim(-0.52, 0.52)
    ax.set_zlim(0.0, 1.08)
    ax.view_init(elev=elev, azim=azim)
    ax.set_axis_off()
    ax.set_facecolor("#D8D8D8")
    fig.patch.set_facecolor("#D8D8D8")
    c2w = extract_matplotlib_c2w(ax)
    fl_x = estimate_focal(ax)
    buf = io.BytesIO()
    fig.savefig(buf, format="png", pad_inches=0)
    plt.close(fig)
    buf.seek(0)
    return Image.open(buf).convert("RGB"), c2w, fl_x


def write_transforms(
    out_dir: Path,
    frames_meta: list[tuple[str, np.ndarray, float]],
) -> None:
    fl_x = float(np.median([f for _, _, f in frames_meta]))
    transforms = {
        "w": IMG_W,
        "h": IMG_H,
        "fl_x": fl_x,
        "fl_y": fl_x,
        "cx": IMG_W / 2.0,
        "cy": IMG_H / 2.0,
        "k1": 0.0,
        "k2": 0.0,
        "p1": 0.0,
        "p2": 0.0,
        "camera_model": "OPENCV",
        "orientation_override": "none",
        "frames": [
            {"file_path": name, "transform_matrix": c2w.tolist()}
            for name, c2w, _ in frames_meta
        ],
    }
    (out_dir / "transforms.json").write_text(json.dumps(transforms, indent=4), encoding="utf-8")


def main() -> None:
    out_dir = OUT_DIR
    out_dir.mkdir(parents=True, exist_ok=True)

    elevations = [18, 28, 38, 48]
    azimuth_steps = 25
    index = 1
    frames_meta: list[tuple[str, np.ndarray, float]] = []

    for elev in elevations:
        for step in range(azimuth_steps):
            azim = step * (360.0 / azimuth_steps)
            name = f"frame_{index:05d}.jpg"
            img, c2w, fl_x = render_frame(elev, azim)
            img.save(out_dir / name, format="JPEG", quality=95)
            frames_meta.append((name, c2w, fl_x))
            print(f"  [{index}] {name} fl={fl_x:.0f} eye={c2w[:3, 3]}")
            index += 1

    write_transforms(out_dir, frames_meta)
    bundled_dir = Path(__file__).resolve().parent.parent / "samples" / "chair_closeup"
    bundled_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(out_dir / "transforms.json", bundled_dir / "transforms.json")
    (bundled_dir / "profile.json").write_text(
        json.dumps(
            {
                "id": "chair_closeup",
                "name": "椅子特写样例（100 张）",
                "image_count": index - 1,
                "file_stem_format": "frame_{index:05d}",
            },
            indent=4,
        ),
        encoding="utf-8",
    )
    legacy_images = out_dir / "images"
    if legacy_images.is_dir():
        for p in legacy_images.glob("*.jpg"):
            p.unlink()
        try:
            legacy_images.rmdir()
        except OSError:
            pass

    print(f"Done: {index - 1} images + transforms.json in {out_dir}")

    guide_path = Path("G:/测试中/拍摄指南.txt")
    note = (
        "04_椅子特写：已更新相机参数（须重新下载/生成后上传 transforms.json + 全部 JPG）。\n"
    )
    if guide_path.exists():
        text = guide_path.read_text(encoding="utf-8")
        if "已更新相机参数" not in text:
            guide_path.write_text(text + "\n" + note, encoding="utf-8")


if __name__ == "__main__":
    main()
