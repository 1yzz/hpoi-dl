<#
.SYNOPSIS
    Build standalone Windows executable (dist\hpoi-dl.exe) using PyInstaller.
.EXAMPLE
    .\build.ps1
#>
[CmdletBinding()]
param()

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $ProjectRoot

$VenvPython = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $VenvPython)) {
    Write-Host "[1/3] Creating virtual environment (.venv)..." -ForegroundColor Cyan
    python -m venv .venv
    & $VenvPython -m pip install --upgrade pip
    & $VenvPython -m pip install -e ".[build]"
} else {
    & $VenvPython -c "import importlib.util, sys; sys.exit(0 if importlib.util.find_spec('PyInstaller') else 1)"
    if ($LASTEXITCODE -ne 0) {
        Write-Host "[1/3] Installing PyInstaller build dependency..." -ForegroundColor Cyan
        & $VenvPython -m pip install -e ".[build]"
        if ($LASTEXITCODE -ne 0) {
            throw "pip install failed with exit code $LASTEXITCODE"
        }
    } else {
        Write-Host "[1/3] Virtual environment and PyInstaller ready." -ForegroundColor Green
    }
}

Write-Host "[2/3] Cleaning previous build/ and dist/ outputs..." -ForegroundColor Cyan
Remove-Item -Recurse -Force -ErrorAction SilentlyContinue build, dist

Write-Host "[3/3] Building dist\hpoi-dl.exe with PyInstaller..." -ForegroundColor Cyan
& $VenvPython -m PyInstaller --clean --noconfirm hpoi-dl.spec
if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller build failed with exit code $LASTEXITCODE"
}

$ExePath = Join-Path $ProjectRoot "dist\hpoi-dl.exe"
if (-not (Test-Path $ExePath)) {
    throw "Expected executable not found at $ExePath"
}

$SizeMB = [math]::Round((Get-Item $ExePath).Length / 1MB, 2)
Write-Host ""
Write-Host "Build succeeded!" -ForegroundColor Green
Write-Host "  Output: $ExePath ($SizeMB MB)" -ForegroundColor Green
