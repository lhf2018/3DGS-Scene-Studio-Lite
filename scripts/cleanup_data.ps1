param(
  [switch]$KeepModels,
  [switch]$WhatIf
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

$RepoRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot "..")).Path
$DataRoot = if ($env:DATA_ROOT) { $env:DATA_ROOT } else { Join-Path $RepoRoot "data" }
$DataRoot = (Resolve-Path -LiteralPath $DataRoot).Path

function Remove-TreeContents {
  param(
    [Parameter(Mandatory = $true)][string]$Path,
    [Parameter(Mandatory = $true)][string]$Label
  )

  if (-not (Test-Path -LiteralPath $Path)) {
    Write-Host "Skip ${Label} (not found): $Path"
    return
  }

  $items = @(Get-ChildItem -LiteralPath $Path -Force -ErrorAction SilentlyContinue)
  if ($items.Count -eq 0) {
    Write-Host "Skip ${Label} (already empty): $Path"
    return
  }

    Write-Host "Cleaning ${Label}: $Path ($($items.Count) items)"
  foreach ($item in $items) {
    $target = $item.FullName
    if ($WhatIf) {
      Write-Host "  would remove $target"
      continue
    }
    if ($item.PSIsContainer) {
      Remove-Item -LiteralPath $target -Recurse -Force
    } else {
      Remove-Item -LiteralPath $target -Force
    }
  }
}

Write-Host "==== 3DGS data cleanup ===="
Write-Host "DATA_ROOT: $DataRoot"

Remove-TreeContents -Path (Join-Path $DataRoot "uploads") -Label "uploads"
Remove-TreeContents -Path (Join-Path $DataRoot "output") -Label "output"
Remove-TreeContents -Path (Join-Path $DataRoot "logs") -Label "logs"
Remove-TreeContents -Path (Join-Path $DataRoot "cache") -Label "cache"

if (-not $KeepModels) {
  Remove-TreeContents -Path (Join-Path $DataRoot "static\models") -Label "models (.ply)"
} else {
  Write-Host "Keeping models: $(Join-Path $DataRoot 'static\models')"
}

Write-Host "Done."
