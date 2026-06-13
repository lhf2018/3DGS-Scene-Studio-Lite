param(
  [Parameter(Mandatory = $true)]
  [string]$TaskId
)

$DataRoot = if ($env:DATA_ROOT) { $env:DATA_ROOT } else { ".\\data" }
$ImgDir = Join-Path $DataRoot "uploads\\$TaskId"
$OutBase = Join-Path $DataRoot "output\\$TaskId"
$PlyTarget = Join-Path $DataRoot "static\\models\\$TaskId.ply"

New-Item -ItemType Directory -Path $OutBase -Force | Out-Null
New-Item -ItemType Directory -Path (Split-Path $PlyTarget -Parent) -Force | Out-Null

# Replace these commands with your real COLMAP / nerfstudio setup.
colmap feature_extractor --database_path "$OutBase\\database.db" --image_path $ImgDir
colmap exhaustive_matcher --database_path "$OutBase\\database.db"
New-Item -ItemType Directory -Path "$OutBase\\sparse" -Force | Out-Null
colmap mapper --database_path "$OutBase\\database.db" --image_path $ImgDir --output_path "$OutBase\\sparse"

ns-process-data images --data $ImgDir --output-dir "$OutBase\\ns_data"
ns-train splatfacto --data "$OutBase\\ns_data" --output-dir "$OutBase\\ns_output"

$PlySrc = Get-ChildItem -Path "$OutBase\\ns_output" -Filter *.ply -Recurse | Select-Object -First 1
if (-not $PlySrc) {
  throw "No .ply file found under $OutBase\\ns_output"
}
Copy-Item -LiteralPath $PlySrc.FullName -Destination $PlyTarget -Force
Write-Host "Done: $PlyTarget"

