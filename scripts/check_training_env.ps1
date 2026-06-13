Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

function Load-DotEnv {
  param([string]$Path)
  if (-not (Test-Path -LiteralPath $Path)) { return }
  Get-Content -LiteralPath $Path | ForEach-Object {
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

function Find-Cmd {
  param([string]$Name)
  $c = Get-Command $Name -ErrorAction SilentlyContinue
  if ($c) { return $c.Source }
  return $null
}

Load-DotEnv -Path ".\.env"

Write-Host "=== 3DGS training environment check ==="
Write-Host "Python: $(python --version 2>$null)"
Write-Host "Conda : $(conda --version 2>$null)"
Write-Host ""

$items = @(
  @{ Name = "colmap"; Env = "COLMAP_PATH" },
  @{ Name = "ffmpeg"; Env = "FFMPEG_PATH" },
  @{ Name = "ns-process-data"; Env = "NS_PROCESS_DATA_PATH" },
  @{ Name = "ns-train"; Env = "NS_TRAIN_PATH" },
  @{ Name = "ns-export"; Env = "NS_EXPORT_PATH" }
)

foreach ($it in $items) {
  $envOverride = [Environment]::GetEnvironmentVariable($it.Env)
  $fromPath = Find-Cmd $it.Name
  Write-Host "Tool: $($it.Name)"
  Write-Host "  PATH        : $fromPath"
  Write-Host "  ENV override: $envOverride"
  if (-not $envOverride -and -not $fromPath) {
    Write-Host "  STATUS      : MISSING" -ForegroundColor Red
  } else {
    Write-Host "  STATUS      : OK" -ForegroundColor Green
  }
}

Write-Host ""
Write-Host "If missing, set in .env:"
Write-Host "  COLMAP_PATH=...\\colmap.exe"
Write-Host "  FFMPEG_PATH=...\\ffmpeg.exe"
Write-Host "  NS_PROCESS_DATA_PATH=...\\ns-process-data.exe"
Write-Host "  NS_TRAIN_PATH=...\\ns-train.exe"
Write-Host "  NS_EXPORT_PATH=...\\ns-export.exe"
