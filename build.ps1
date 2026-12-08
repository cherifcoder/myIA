# build.ps1 — installe les dépendances et compile myIA.exe
# Usage :  powershell -ExecutionPolicy Bypass -File .\build.ps1

$ErrorActionPreference = "Stop"
Set-Location -LiteralPath $PSScriptRoot

$pythonExe = $null
$pythonArgs = @()
if (Get-Command py -ErrorAction SilentlyContinue) {
    $pythonExe = "py"
    $pythonArgs = @("-3")
} elseif (Get-Command python -ErrorAction SilentlyContinue) {
    $pythonExe = "python"
} else {
    Write-Error "Python 3.10+ est introuvable. Installez-le depuis https://www.python.org/downloads/windows/ en cochant 'tcl/tk' et 'Add python.exe to PATH'."
    exit 1
}

$venvPython = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $venvPython)) {
    Write-Host "==> Création de l'environnement virtuel .venv"
    & $pythonExe @pythonArgs -m venv .venv
}

Write-Host "==> Mise à jour de pip"
& $venvPython -m pip install --upgrade pip

Write-Host "==> Installation des dépendances"
& $venvPython -m pip install -r requirements-dev.txt

Write-Host "==> Compilation de l'exécutable"
& $venvPython -m PyInstaller --noconfirm --clean myIA.spec

Write-Host ""
Write-Host "Terminé : $(Join-Path $PSScriptRoot 'dist\myIA.exe')"
Write-Host "Testez l'exécutable avec : .\dist\myIA.exe"
