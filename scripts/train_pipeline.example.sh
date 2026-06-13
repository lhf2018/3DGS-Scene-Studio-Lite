#!/usr/bin/env bash
set -euo pipefail

TASK_ID="$1"
DATA_ROOT="${DATA_ROOT:-./data}"

IMG_DIR="${DATA_ROOT}/uploads/${TASK_ID}"
OUT_BASE="${DATA_ROOT}/output/${TASK_ID}"
PLY_TARGET="${DATA_ROOT}/static/models/${TASK_ID}.ply"

mkdir -p "${OUT_BASE}" "${DATA_ROOT}/static/models"

# Replace these commands with your installed COLMAP / nerfstudio pipeline.
colmap feature_extractor --database_path "${OUT_BASE}/database.db" --image_path "${IMG_DIR}"
colmap exhaustive_matcher --database_path "${OUT_BASE}/database.db"
mkdir -p "${OUT_BASE}/sparse"
colmap mapper --database_path "${OUT_BASE}/database.db" --image_path "${IMG_DIR}" --output_path "${OUT_BASE}/sparse"

ns-process-data images --data "${IMG_DIR}" --output-dir "${OUT_BASE}/ns_data"
ns-train splatfacto --data "${OUT_BASE}/ns_data" --output-dir "${OUT_BASE}/ns_output"

PLY_SRC="$(find "${OUT_BASE}/ns_output" -name '*.ply' | head -n 1)"
cp "${PLY_SRC}" "${PLY_TARGET}"
echo "Done: ${PLY_TARGET}"

