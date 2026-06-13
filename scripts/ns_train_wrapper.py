from __future__ import annotations

import os
from pathlib import Path
import warnings

import numpy as np
import torch
import torchmetrics.image.lpip as tm_lpip
import torch.utils.cpp_extension as torch_cpp_ext
from nerfstudio.data.datamanagers import full_images_datamanager as ns_full_images_datamanager
from nerfstudio.data.datasets import base_dataset as ns_base_dataset
from nerfstudio.data.utils import dataloaders as ns_dataloaders
from nerfstudio.data.utils import data_utils as ns_data_utils
from nerfstudio.scripts.train import entrypoint


def _ensure_ninja_on_path() -> None:
    path_dirs = os.environ.get("PATH", "").split(";")
    candidates = [
        Path(__file__).resolve().parents[1] / ".venv" / "Scripts",
        Path(__file__).resolve().parents[1] / "tools" / "ninja",
    ]
    for d in candidates:
        if (d / "ninja.exe").exists():
            ds = str(d)
            if ds not in path_dirs:
                path_dirs.append(ds)
    os.environ["PATH"] = ";".join([p for p in path_dirs if p])


_ensure_ninja_on_path()


def _ensure_cl_on_path() -> None:
    path_dirs = [p for p in os.environ.get("PATH", "").split(";") if p]
    cl_override = os.environ.get("NS_MSVC_CL_PATH", "").strip()
    candidate_dirs: list[Path] = []

    if cl_override:
        override_path = Path(cl_override)
        if override_path.is_file() and override_path.name.lower() == "cl.exe":
            candidate_dirs.append(override_path.parent)

    msvc_roots = [
        Path("G:/software/visualstudio/VC/Tools/MSVC"),
        Path("C:/BuildTools/VC/Tools/MSVC"),
    ]
    for root in msvc_roots:
        if not root.exists():
            continue
        candidate_dirs.extend(sorted(root.glob("*/bin/Hostx64/x64"), reverse=True))

    selected_cl: Path | None = None
    for d in candidate_dirs:
        cl = d / "cl.exe"
        if cl.exists():
            selected_cl = cl
            ds = str(d)
            if ds in path_dirs:
                path_dirs.remove(ds)
            path_dirs.insert(0, ds)
            break

    if selected_cl is not None:
        os.environ["CXX"] = str(selected_cl)
        os.environ["CC"] = str(selected_cl)
        os.environ.setdefault("CUDAHOSTCXX", str(selected_cl))

    os.environ["PATH"] = ";".join(path_dirs)
    # Let torch.cpp_extension activate a complete VC build environment (INCLUDE/LIB).
    os.environ.pop("VSCMD_ARG_TGT_ARCH", None)


_ensure_cl_on_path()
if "NVCC_PREPEND_FLAGS" not in os.environ:
    os.environ["NVCC_PREPEND_FLAGS"] = (
        "-allow-unsupported-compiler -Xcompiler /D_ALLOW_COMPILER_AND_STL_VERSION_MISMATCH"
    )


def _ensure_cuda_home_on_g() -> Path | None:
    override = os.environ.get("NS_CUDA_HOME", "").strip()
    candidates = []
    if override:
        candidates.append(Path(override))
    candidates.extend(
        [
            Path("G:/DevTools/CUDA/v12.4"),
            Path("G:/DevTools/CUDA/v12.3"),
            Path("G:/DevTools/CUDA/v12.2"),
            Path("G:/DevTools/CUDA/v12.1.1"),
            Path("G:/DevTools/CUDA/v12.1"),
            Path("G:/DevTools/CUDA/v11.8"),
        ]
    )
    cuda_root = None
    for c in candidates:
        if c.exists() and (c / "bin" / "nvcc.exe").exists():
            cuda_root = c
            break
    if cuda_root is None:
        return None
    os.environ["CUDA_PATH"] = str(cuda_root)
    os.environ["CUDA_HOME"] = str(cuda_root)
    path_dirs = [p for p in os.environ.get("PATH", "").split(";") if p]
    for d in [cuda_root / "bin", cuda_root / "libnvvp"]:
        ds = str(d)
        if d.exists() and ds not in path_dirs:
            path_dirs.insert(0, ds)
    os.environ["PATH"] = ";".join(path_dirs)
    return cuda_root


_CUDA_ROOT = _ensure_cuda_home_on_g()
if _CUDA_ROOT is not None:
    # cpp_extension caches CUDA_HOME at import time; keep it in sync with our override.
    torch_cpp_ext.CUDA_HOME = str(_CUDA_ROOT)
if "TORCH_EXTENSIONS_DIR" not in os.environ:
    torch_ext_dir = Path(__file__).resolve().parents[1] / "data" / "cache" / "torch_extensions"
    torch_ext_dir.mkdir(parents=True, exist_ok=True)
    os.environ["TORCH_EXTENSIONS_DIR"] = str(torch_ext_dir)
if "MAX_JOBS" not in os.environ:
    # gsplat CUDA build can exhaust RAM on Windows when ninja spawns many workers.
    os.environ["MAX_JOBS"] = "1"
if "TORCH_CUDA_ARCH_LIST" not in os.environ:
    # Keep CUDA extension compile scope minimal for stability on Windows.
    os.environ["TORCH_CUDA_ARCH_LIST"] = "8.6"
# Torch defaults to OEM decoding on Windows, which can crash on some code pages.
torch_cpp_ext.SUBPROCESS_DECODE_ARGS = ("utf-8", "ignore")


class _ZeroLPIPS(torch.nn.Module):
    """Offline fallback metric used when LPIPS pretrained weights cannot be downloaded."""

    def forward(self, prediction: torch.Tensor, target: torch.Tensor) -> torch.Tensor:
        return torch.zeros((), device=prediction.device, dtype=prediction.dtype)


_ORIG_LPIPS = tm_lpip.LearnedPerceptualImagePatchSimilarity


def _safe_lpips(*args, **kwargs):
    lpips_mode = os.getenv("NS_LPIPS_MODE", "zero").strip().lower()
    if lpips_mode in {"zero", "off", "disable", "disabled"}:
        warnings.warn("LPIPS download disabled by NS_LPIPS_MODE; using zero LPIPS metric for offline training.")
        return _ZeroLPIPS()

    try:
        return _ORIG_LPIPS(*args, **kwargs)
    except Exception as exc:  # pragma: no cover - runtime/environment dependent
        warnings.warn(
            f"LPIPS initialization failed ({exc!r}); falling back to a zero LPIPS metric for offline training."
        )
        return _ZeroLPIPS()


tm_lpip.LearnedPerceptualImagePatchSimilarity = _safe_lpips

# Pillow 12+ changed low-level encoder behavior used by nerfstudio's pil_to_numpy helper.
# Use a robust NumPy conversion path to avoid runtime TypeError on Windows.
def _safe_pil_to_numpy(pil_image):
    return np.asarray(pil_image)


ns_data_utils.pil_to_numpy = _safe_pil_to_numpy
ns_base_dataset.pil_to_numpy = _safe_pil_to_numpy


_ORIG_UNDISTORT_IMAGE = ns_dataloaders._undistort_image


def _safe_undistort_image(camera, distortion_params, data, image, K):
    """Guard against invalid undistortion outputs on sparse/degenerate COLMAP intrinsics."""
    original_image = image
    original_K = K.copy()
    original_mask = data.get("mask")

    try:
        new_K, undistorted_image, undistorted_mask = _ORIG_UNDISTORT_IMAGE(camera, distortion_params, data, image, K)
    except Exception as exc:  # pragma: no cover - runtime/environment dependent
        warnings.warn(
            f"Image undistortion failed ({exc!r}); falling back to original image/intrinsics for this frame."
        )
        return original_K, original_image, original_mask

    height = int(undistorted_image.shape[0]) if undistorted_image.ndim >= 2 else 0
    width = int(undistorted_image.shape[1]) if undistorted_image.ndim >= 2 else 0
    if height < 4 or width < 4:
        warnings.warn(
            f"Undistortion produced tiny ROI ({width}x{height}); using original image/intrinsics for this frame."
        )
        return original_K, original_image, original_mask

    return new_K, undistorted_image, undistorted_mask


ns_dataloaders._undistort_image = _safe_undistort_image
ns_full_images_datamanager._undistort_image = _safe_undistort_image


if __name__ == "__main__":
    entrypoint()
