$ErrorActionPreference = "Stop"

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$pythonExe = "D:\AI\anaconda\envs\pytorch39\python.exe"

if (-not (Test-Path $pythonExe)) {
    $pythonExe = "python"
}

Write-Host "============================================================"
Write-Host "[gen-repair-ps1] Start: generate once, then repair+build"
Write-Host "[gen-repair-ps1] data-dir: '$scriptDir\data'"
Write-Host "[gen-repair-ps1] python: '$pythonExe'"
Write-Host "============================================================"

$genRepairScript = Join-Path $scriptDir "generate_once_repair_loop.py"
$dataDir = Join-Path $scriptDir "data"

& $pythonExe $genRepairScript --data-dir $dataDir @args
$exitCode = $LASTEXITCODE

if ($exitCode -ne 0) {
    Write-Host "[gen-repair-ps1] Failed with exit code $exitCode"
} else {
    Write-Host "[gen-repair-ps1] Success"
}

exit $exitCode
