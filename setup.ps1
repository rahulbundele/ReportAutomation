# One-time setup: creates .venv, installs the app and Playwright's browser,
# and puts data-load-report / data-streaming-report on the user PATH.
$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
$venv = Join-Path $root ".venv"
$bin = Join-Path $root "bin"

if (-not (Test-Path (Join-Path $venv "Scripts\python.exe"))) {
    python -m venv $venv
}
$py = Join-Path $venv "Scripts\python.exe"

& $py -m pip install --upgrade pip
& $py -m pip install -e $root
& $py -m playwright install chromium

# Shims in bin\ expose only our commands, not the venv's python/pip.
New-Item -ItemType Directory -Force $bin | Out-Null
foreach ($cmd in "data-load-report", "data-streaming-report") {
    $exe = Join-Path $venv "Scripts\$cmd.exe"
    Set-Content -Path (Join-Path $bin "$cmd.cmd") -Value "@echo off`r`n`"$exe`" %*" -Encoding ASCII
}

$userPath = [Environment]::GetEnvironmentVariable("Path", "User")
if (($userPath -split ";") -notcontains $bin) {
    [Environment]::SetEnvironmentVariable("Path", ($userPath.TrimEnd(";") + ";" + $bin), "User")
}

Write-Host "Done. Open a NEW terminal and run: data-streaming-report  or  data-load-report"
