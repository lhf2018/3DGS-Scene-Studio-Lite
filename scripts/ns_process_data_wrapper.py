from __future__ import annotations

import os
from pathlib import Path


def _prepend_tool_dir(env_key: str) -> None:
    raw = os.getenv(env_key, "").strip()
    if not raw:
        return
    p = Path(raw)
    if not p.exists():
        return
    tool_dir = str(p.parent.resolve())
    cur = os.environ.get("PATH", "")
    os.environ["PATH"] = tool_dir + os.pathsep + cur


def main() -> None:
    _prepend_tool_dir("FFMPEG_PATH")
    _prepend_tool_dir("COLMAP_PATH")
    _patch_colmap_flag_compat()
    from nerfstudio.scripts.process_data import entrypoint

    entrypoint()


def _patch_colmap_flag_compat() -> None:
    # Nerfstudio 1.1.5 uses legacy COLMAP GPU option names.
    # COLMAP 4.x renamed them to FeatureExtraction/FeatureMatching.use_gpu.
    from nerfstudio.process_data import colmap_utils
    from nerfstudio.process_data.colmap_utils import get_vocab_tree
    from nerfstudio.utils.rich_utils import CONSOLE, status
    from nerfstudio.utils.scripts import run_command
    from packaging.version import Version

    def run_colmap_compat(
        image_dir: Path,
        colmap_dir: Path,
        camera_model,
        camera_mask_path: Path | None = None,
        gpu: bool = True,
        verbose: bool = False,
        matching_method: str = "vocab_tree",
        refine_intrinsics: bool = True,
        colmap_cmd: str = "colmap",
    ) -> None:
        def q(v: object) -> str:
            return '"' + str(v) + '"'

        image_count = len(
            [
                p
                for p in image_dir.iterdir()
                if p.is_file() and p.suffix.lower() in {".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff", ".webp"}
            ]
        )
        colmap_version = colmap_utils.get_colmap_version(colmap_cmd)
        use_feature_gpu_flag = colmap_version >= Version("4.0")
        extraction_gpu_flag = "FeatureExtraction.use_gpu" if use_feature_gpu_flag else "SiftExtraction.use_gpu"
        matching_gpu_flag = "FeatureMatching.use_gpu" if use_feature_gpu_flag else "SiftMatching.use_gpu"
        use_relaxed_mapper = image_count <= 8

        (colmap_dir / "database.db").unlink(missing_ok=True)

        feature_extractor_cmd = [
            f'{q(colmap_cmd)} feature_extractor',
            f"--database_path {q(colmap_dir / 'database.db')}",
            f"--image_path {q(image_dir)}",
            "--ImageReader.single_camera 1",
            f"--ImageReader.camera_model {camera_model.value}",
            f"--{extraction_gpu_flag} {int(gpu)}",
        ]
        if camera_mask_path is not None:
            feature_extractor_cmd.append(f"--ImageReader.camera_mask_path {q(camera_mask_path)}")
        with status(msg="[bold yellow]Running COLMAP feature extractor...", spinner="moon", verbose=verbose):
            run_command(" ".join(feature_extractor_cmd), verbose=verbose)
        CONSOLE.log("[bold green]:tada: Done extracting COLMAP features.")

        feature_matcher_cmd = [
            f'{q(colmap_cmd)} {matching_method}_matcher',
            f"--database_path {q(colmap_dir / 'database.db')}",
            f"--{matching_gpu_flag} {int(gpu)}",
        ]
        if matching_method == "vocab_tree":
            vocab_tree_filename = get_vocab_tree()
            feature_matcher_cmd.append(f'--VocabTreeMatching.vocab_tree_path "{vocab_tree_filename}"')
        with status(msg="[bold yellow]Running COLMAP feature matcher...", spinner="runner", verbose=verbose):
            run_command(" ".join(feature_matcher_cmd), verbose=verbose)
        CONSOLE.log("[bold green]:tada: Done matching COLMAP features.")

        sparse_dir = colmap_dir / "sparse"
        sparse_dir.mkdir(parents=True, exist_ok=True)
        mapper_cmd = [
            f'{q(colmap_cmd)} mapper',
            f"--database_path {q(colmap_dir / 'database.db')}",
            f"--image_path {q(image_dir)}",
            f"--output_path {q(sparse_dir)}",
        ]
        if colmap_version >= Version("3.7"):
            mapper_cmd.append("--Mapper.ba_global_function_tolerance=1e-6")
        if use_relaxed_mapper:
            mapper_cmd.extend(
                [
                    "--Mapper.min_model_size 3",
                    "--Mapper.init_min_num_inliers 12",
                    "--Mapper.abs_pose_min_num_inliers 10",
                    "--Mapper.init_min_tri_angle 2",
                    "--Mapper.filter_min_tri_angle 0.5",
                ]
            )
        with status(
            msg="[bold yellow]Running COLMAP bundle adjustment... (This may take a while)",
            spinner="circle",
            verbose=verbose,
        ):
            run_command(" ".join(mapper_cmd), verbose=verbose)
        CONSOLE.log("[bold green]:tada: Done COLMAP bundle adjustment.")

        if refine_intrinsics:
            with status(msg="[bold yellow]Refine intrinsics...", spinner="dqpb", verbose=verbose):
                bundle_adjuster_cmd = [
                    f'{q(colmap_cmd)} bundle_adjuster',
                    f"--input_path {q(sparse_dir / '0')}",
                    f"--output_path {q(sparse_dir / '0')}",
                    "--BundleAdjustment.refine_principal_point 1",
                ]
                run_command(" ".join(bundle_adjuster_cmd), verbose=verbose)
            CONSOLE.log("[bold green]:tada: Done refining intrinsics.")

    colmap_utils.run_colmap = run_colmap_compat


if __name__ == "__main__":
    main()
