"""Auto-attach bundled transforms.json for known sample image sets."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SAMPLES_DIR = PROJECT_ROOT / "samples"


def _jpg_stems(upload_dir: Path) -> list[str]:
    return sorted(p.stem for p in upload_dir.glob("*.jpg"))


def _matches_profile(stems: list[str], profile: dict) -> bool:
    count = int(profile.get("image_count", 0))
    if len(stems) != count or count <= 0:
        return False
    stem_fmt = profile.get("file_stem_format", "frame_{index:05d}")
    for index, stem in enumerate(stems, start=1):
        if stem != stem_fmt.format(index=index):
            return False
    return True


def try_attach_bundle_transforms(upload_dir: Path) -> str | None:
    """
    Copy bundled transforms.json into the upload folder when images match a sample profile.
    Returns profile id when attached, else None.
    """
    if (upload_dir / "transforms.json").exists():
        return None

    if not SAMPLES_DIR.is_dir():
        return None

    for profile_dir in sorted(SAMPLES_DIR.iterdir()):
        if not profile_dir.is_dir():
            continue
        profile_path = profile_dir / "profile.json"
        transforms_path = profile_dir / "transforms.json"
        if not profile_path.is_file() or not transforms_path.is_file():
            continue
        profile = json.loads(profile_path.read_text(encoding="utf-8"))
        stems = _jpg_stems(upload_dir)
        if not _matches_profile(stems, profile):
            continue
        shutil.copy2(transforms_path, upload_dir / "transforms.json")
        return str(profile.get("id", profile_dir.name))

    return None
