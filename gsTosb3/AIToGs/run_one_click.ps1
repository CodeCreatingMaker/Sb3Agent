$ErrorActionPreference = "Stop"

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$pythonExe = "D:\AI\anaconda\envs\pytorch39\python.exe"

if (-not (Test-Path $pythonExe)) {
    $pythonExe = "python"
}

Write-Host "============================================================"
Write-Host "[one-click-ps1] Start batch generate+auto-repair+build"
Write-Host "[one-click-ps1] data-dir: '$scriptDir\data'"
Write-Host "[one-click-ps1] python: '$pythonExe'"
Write-Host "============================================================"

$autoRepairScript = Join-Path $scriptDir "auto_repair_build.py"
$dataDir = Join-Path $scriptDir "data"

& $pythonExe $autoRepairScript --data-dir $dataDir @args
$exitCode = $LASTEXITCODE

if ($exitCode -ne 0) {
    Write-Host "[one-click-ps1] Failed with exit code $exitCode"
} else {
    Write-Host "[one-click-ps1] Success"
}

exit $exitCode
