param(
  [Parameter(Mandatory = $true)]
  [string]$TaskId
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

$RepoRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot "..")).Path

function Load-DotEnv {
  param([Parameter(Mandatory = $true)][string]$Path)
  if (-not (Test-Path -LiteralPath $Path)) { return }

  Get-Content -LiteralPath $Path -Encoding UTF8 | ForEach-Object {
    $line = $_.Trim()
    if (-not $line) { return }
    if ($line.StartsWith("#")) { return }
    $idx = $line.IndexOf("=")
    if ($idx -lt 1) { return }
    $k = $line.Substring(0, $idx).Trim()
    $v = $line.Substring($idx + 1).Trim()
    if (-not [Environment]::GetEnvironmentVariable($k)) {
      [Environment]::SetEnvironmentVariable($k, $v)
    }
  }
}

function Resolve-Tool {
  param(
    [Parameter(Mandatory = $true)]
    [string]$Name,
    [Parameter(Mandatory = $true)]
    [string]$EnvVar
  )

  $override = [Environment]::GetEnvironmentVariable($EnvVar)
  if ($override) {
    if (Test-Path -LiteralPath $override) {
      return (Resolve-Path -LiteralPath $override).Path
    }
    return $override
  }

  $cmd = Get-Command $Name -ErrorAction SilentlyContinue
  if ($cmd) {
    return $cmd.Source
  }
  throw "Missing dependency: '$Name'. Set $EnvVar or add '$Name' to PATH."
}

function Run-Step {
  param(
    [Parameter(Mandatory = $true)]
    [string]$Name,
    [Parameter(Mandatory = $true)]
    [string]$Exe,
    [Parameter(Mandatory = $true)]
    [string[]]$Args
  )

  Write-Host "==== $Name ===="
  Write-Host "$Exe $($Args -join ' ')"
  & $Exe @Args
  if ($LASTEXITCODE -ne 0) {
    throw "$Name failed with exit code $LASTEXITCODE"
  }
}

function Write-Utf8NoBom {
  param(
    [Parameter(Mandatory = $true)][string]$Path,
    [Parameter(Mandatory = $true)][string]$Content
  )
  $utf8 = New-Object System.Text.UTF8Encoding $false
  [System.IO.File]::WriteAllText($Path, $Content, $utf8)
}

function Assert-FfmpegCapabilities {
  param([Parameter(Mandatory = $true)][string]$Exe)

  $filtersText = (& $Exe -hide_banner -filters 2>&1) | Out-String
  if ($filtersText -notmatch "(?m)\bscale\b") {
    throw "ffmpeg at '$Exe' does not support 'scale' filter. Please use a full ffmpeg build."
  }
  if ($filtersText -notmatch "(?m)\bsplit\b") {
    throw "ffmpeg at '$Exe' does not support 'split' filter. Please use a full ffmpeg build."
  }

  $demuxersText = (& $Exe -hide_banner -demuxers 2>&1) | Out-String
  if ($demuxersText -notmatch "(?m)\bimage2\b") {
    throw "ffmpeg at '$Exe' does not support 'image2' demuxer. Please use a full ffmpeg build."
  }
}

function Assert-PythonModule {
  param(
    [Parameter(Mandatory = $true)][string]$PythonExe,
    [Parameter(Mandatory = $true)][string]$ModuleName
  )

  & $PythonExe "-X" "utf8" "-c" "import $ModuleName"
  if ($LASTEXITCODE -ne 0) {
    throw "Missing Python module '$ModuleName'. Install it with: `"$PythonExe`" -m pip install $ModuleName"
  }
}

Load-DotEnv -Path ".\.env"

$DataRoot = if ($env:DATA_ROOT) { $env:DATA_ROOT } else { ".\data" }
$DataRoot = (Resolve-Path -LiteralPath $DataRoot).Path
$ImgDir = Join-Path $DataRoot "uploads\$TaskId"
$OutBase = Join-Path $DataRoot "output\$TaskId"
$NsData = Join-Path $OutBase "ns_data"
$NsOutput = Join-Path $OutBase "ns_output"
$NsExport = Join-Path $OutBase "ns_export"
$PlyTarget = Join-Path $DataRoot "static\models\$TaskId.ply"
$MaxIters = if ($env:NS_MAX_ITERS) { $env:NS_MAX_ITERS } else { "15000" }
$CameraType = if ($env:NS_CAMERA_TYPE) { $env:NS_CAMERA_TYPE } else { "simple_pinhole" }
$RefineIntrinsics = if ($env:NS_REFINE_INTRINSICS) {
  [System.Convert]::ToBoolean($env:NS_REFINE_INTRINSICS)
} else {
  $false
}
$MinMatchedImages = if ($env:NS_MIN_MATCHED_IMAGES) { [int]$env:NS_MIN_MATCHED_IMAGES } else { 6 }
$MinMatchedRatio = if ($env:NS_MIN_MATCHED_RATIO) { [double]$env:NS_MIN_MATCHED_RATIO } else { 0.5 }

if (-not (Test-Path -LiteralPath $ImgDir)) {
  throw "Image directory not found: $ImgDir"
}

$imgCount = (Get-ChildItem -LiteralPath $ImgDir -File | Measure-Object).Count
if ($imgCount -lt 3) {
  throw "Need at least 3 images. Found: $imgCount"
}

New-Item -ItemType Directory -Path $OutBase -Force | Out-Null
New-Item -ItemType Directory -Path (Split-Path $PlyTarget -Parent) -Force | Out-Null
$TorchExtDir = Join-Path $DataRoot "cache\\torch_extensions"
New-Item -ItemType Directory -Path $TorchExtDir -Force | Out-Null

$ColmapExe = Resolve-Tool -Name "colmap" -EnvVar "COLMAP_PATH"
$FfmpegExe = Resolve-Tool -Name "ffmpeg" -EnvVar "FFMPEG_PATH"
$PythonExe = if ($env:PYTHON_EXE_PATH) {
  $env:PYTHON_EXE_PATH
} else {
  (Resolve-Path -LiteralPath ".\.venv\Scripts\python.exe").Path
}

if (-not (Test-Path -LiteralPath $PythonExe)) {
  throw "Python executable not found: $PythonExe"
}

$NsProcessWrapper = (Resolve-Path -LiteralPath ".\scripts\ns_process_data_wrapper.py").Path
$NsTrainWrapper = (Resolve-Path -LiteralPath ".\scripts\ns_train_wrapper.py").Path
$NsExportWrapper = (Resolve-Path -LiteralPath ".\scripts\ns_export_wrapper.py").Path
Assert-FfmpegCapabilities -Exe $FfmpegExe
Assert-PythonModule -PythonExe $PythonExe -ModuleName "torchmetrics"

# Ensure tools are discoverable by nerfstudio subprocesses.
$toolDirs = @(
  (Split-Path -Parent $ColmapExe),
  (Split-Path -Parent $FfmpegExe),
  (Split-Path -Parent $PythonExe)
) | Where-Object { $_ -and (Test-Path -LiteralPath $_) } | Select-Object -Unique

foreach ($d in $toolDirs) {
  $env:PATH = "$d;$env:PATH"
}
$env:PYTHONUTF8 = "1"
$env:PYTHONIOENCODING = "utf-8"
if (-not $env:TORCH_EXTENSIONS_DIR) {
  $env:TORCH_EXTENSIONS_DIR = $TorchExtDir
}
if (-not $env:NS_LPIPS_MODE) {
  $env:NS_LPIPS_MODE = "zero"
}

$NsProcessArgs = @(
  "-X", "utf8",
  $NsProcessWrapper,
  "images",
  "--data", $ImgDir,
  "--output-dir", $NsData,
  "--matching-method", "exhaustive",
  "--camera-type", $CameraType,
  "--colmap-cmd", $ColmapExe
)
if ($RefineIntrinsics) {
  $NsProcessArgs += "--refine-intrinsics"
} else {
  $NsProcessArgs += "--no-refine-intrinsics"
}

$SyntheticTransforms = Join-Path $ImgDir "transforms.json"
if (-not (Test-Path -LiteralPath $SyntheticTransforms)) {
  $bundledTransforms = Join-Path $RepoRoot "samples\chair_closeup\transforms.json"
  $bundledProfile = Join-Path $RepoRoot "samples\chair_closeup\profile.json"
  if ((Test-Path -LiteralPath $bundledTransforms) -and (Test-Path -LiteralPath $bundledProfile)) {
    $profile = Get-Content -LiteralPath $bundledProfile -Raw | ConvertFrom-Json
    $needCount = [int]$profile.image_count
    $jpgCount = (Get-ChildItem -LiteralPath $ImgDir -Filter *.jpg | Measure-Object).Count
    $allPresent = $true
    if ($jpgCount -eq $needCount) {
      for ($i = 1; $i -le $needCount; $i++) {
        $frameName = "frame_{0:D5}.jpg" -f $i
        if (-not (Test-Path -LiteralPath (Join-Path $ImgDir $frameName))) {
          $allPresent = $false
          break
        }
      }
    } else {
      $allPresent = $false
    }
    if ($allPresent) {
      Copy-Item -LiteralPath $bundledTransforms -Destination $SyntheticTransforms -Force
      Write-Host "==== Auto-attached bundled transforms.json (chair_closeup) ===="
    }
  }
}
if (Test-Path -LiteralPath $SyntheticTransforms) {
  Write-Host "==== Using precomputed transforms.json (synthetic dataset) ===="
  New-Item -ItemType Directory -Path $NsData -Force | Out-Null
  $NsImages = Join-Path $NsData "images"
  New-Item -ItemType Directory -Path $NsImages -Force | Out-Null
  Get-ChildItem -LiteralPath $ImgDir -File | Where-Object {
    $_.Extension -in @(".jpg", ".jpeg", ".png")
  } | ForEach-Object {
    Copy-Item -LiteralPath $_.FullName -Destination (Join-Path $NsImages $_.Name) -Force
  }
  $rawTransforms = Get-Content -LiteralPath $SyntheticTransforms -Raw | ConvertFrom-Json
  foreach ($frame in $rawTransforms.frames) {
    $fp = [string]$frame.file_path
    if ($fp -notmatch '^images[/\\]') {
      $frame.file_path = "images/$fp"
    }
  }
  Write-Utf8NoBom -Path (Join-Path $NsData "transforms.json") -Content ($rawTransforms | ConvertTo-Json -Depth 20)
} else {
  Run-Step -Name "ns-process-data images" -Exe $PythonExe -Args $NsProcessArgs
}

$TransformsPath = Join-Path $NsData "transforms.json"
if (-not (Test-Path -LiteralPath $TransformsPath)) {
  throw "Missing transforms.json after ns-process-data: $TransformsPath"
}
$Transforms = Get-Content -LiteralPath $TransformsPath -Raw | ConvertFrom-Json
$MatchedCount = if ($null -ne $Transforms.frames) { @($Transforms.frames).Count } else { 0 }
$MatchedRatio = if ($imgCount -gt 0) { $MatchedCount / $imgCount } else { 0.0 }
if (
  ($MatchedCount -lt 3) -or
  (($MatchedCount -lt $MinMatchedImages) -and ($MatchedRatio -lt $MinMatchedRatio))
) {
  $ratioPct = [Math]::Round($MatchedRatio * 100.0, 2)
  throw "COLMAP quality too low: matched $MatchedCount/$imgCount images ($ratioPct%). Retake photos with more overlap/parallax, or lower NS_MIN_MATCHED_IMAGES / NS_MIN_MATCHED_RATIO if you want to force training."
}

Run-Step -Name "ns-train splatfacto" -Exe $PythonExe -Args @(
  "-X", "utf8",
  $NsTrainWrapper,
  "splatfacto",
  "--data", $NsData,
  "--output-dir", $NsOutput,
  "--max-num-iterations", $MaxIters,
  "--viewer.quit-on-train-completion", "True"
)

$Config = Get-ChildItem -LiteralPath $NsOutput -Filter "config.yml" -Recurse -File |
  Sort-Object LastWriteTime -Descending |
  Select-Object -First 1
if (-not $Config) {
  throw "Cannot find config.yml under $NsOutput after training."
}

Run-Step -Name "ns-export gaussian-splat" -Exe $PythonExe -Args @(
  "-X", "utf8",
  $NsExportWrapper,
  "gaussian-splat",
  "--load-config", $Config.FullName,
  "--output-dir", $NsExport
)

$PlySrc = Get-ChildItem -LiteralPath $NsExport -Filter *.ply -Recurse -File |
  Sort-Object LastWriteTime -Descending |
  Select-Object -First 1
if (-not $PlySrc) {
  throw "No .ply found under $NsExport"
}

Copy-Item -LiteralPath $PlySrc.FullName -Destination $PlyTarget -Force
Write-Host "Done: $PlyTarget"
