# Builds a portable PaySentry folder that runs on any Windows PC with nothing installed
# (Python, the packages, Ollama and the phi4-mini model are all inside the folder).
# Copy the finished folder to a pen drive, or zip it and upload it to Google Drive.
#
#   powershell -ExecutionPolicy Bypass -File scripts\build_portable.ps1
#   powershell -ExecutionPolicy Bypass -File scripts\build_portable.ps1 -Out E:\PaySentry_PenDrive   (straight to the pen drive)
#   add -NoAI to leave out Ollama and the model (about 100 MB instead of about 2.5 GB)
param(
  [string]$Out = (Join-Path (Split-Path (Split-Path $PSScriptRoot)) "PaySentry_PenDrive"),
  [switch]$NoAI
)
$ErrorActionPreference = "Stop"
$Project = Split-Path $PSScriptRoot

function Copy-Tree($from, $to, [string[]]$xd = @(), [string[]]$xf = @()) {
  $ra = @($from, $to, "/E", "/NFL", "/NDL", "/NJH", "/NJS", "/NP", "/R:1", "/W:1")
  if ($xd) { $ra += "/XD"; $ra += $xd }
  if ($xf) { $ra += "/XF"; $ra += $xf }
  & robocopy @ra | Out-Null
  if ($LASTEXITCODE -ge 8) { throw "Copy failed: $from" }
}

Write-Host "Building portable PaySentry in $Out"
New-Item -ItemType Directory -Force $Out | Out-Null

# 1. The app (no virtual environment, no local database, no caches)
Copy-Tree $Project (Join-Path $Out "PaySentry") `
  @((Join-Path $Project ".venv"), (Join-Path $Project "data"), (Join-Path $Project "tests\_data"), ".pytest_cache", "__pycache__", ".git", ".claude") `
  @("*.pyc")

# 2. Python: the installed Python that .venv was made from, without extras
$cfg = Get-Content (Join-Path $Project ".venv\pyvenv.cfg") | Where-Object { $_ -match "^home\s*=" }
$PyHome = ($cfg -split "=", 2)[1].Trim()
$PyOut = Join-Path $Out "runtime\python"
Copy-Tree $PyHome $PyOut `
  @((Join-Path $PyHome "Lib\site-packages"), (Join-Path $PyHome "Lib\test"), (Join-Path $PyHome "Lib\idlelib"),
    (Join-Path $PyHome "Lib\tkinter"), (Join-Path $PyHome "Lib\turtledemo"), (Join-Path $PyHome "Lib\ensurepip"),
    (Join-Path $PyHome "Doc"), (Join-Path $PyHome "tcl"), (Join-Path $PyHome "Scripts"), (Join-Path $PyHome "include"),
    (Join-Path $PyHome "libs"), (Join-Path $PyHome "share"), "__pycache__") `
  @("NEWS.txt", "*.pyc")

# 3. Only the packages PaySentry needs
$Site = Join-Path $Project ".venv\Lib\site-packages"
$SiteOut = Join-Path $PyOut "Lib\site-packages"
New-Item -ItemType Directory -Force $SiteOut | Out-Null
foreach ($p in "flask", "werkzeug", "jinja2", "markupsafe", "itsdangerous", "click", "blinker", "colorama", "openpyxl", "et_xmlfile", "waitress") {
  Get-ChildItem $Site -Directory | Where-Object { $_.Name -eq $p -or $_.Name -like "$p-*.dist-info" } |
    ForEach-Object { Copy-Tree $_.FullName (Join-Path $SiteOut $_.Name) @("__pycache__") @("*.pyc") }
}

# 4. Ollama and the model (CPU and Vulkan only; the large CUDA / ROCm GPU libraries are left out)
if (-not $NoAI) {
  $OllamaExe = (Get-Command ollama -ErrorAction Stop).Source
  $OllamaDir = Split-Path $OllamaExe
  Copy-Tree $OllamaDir (Join-Path $Out "runtime\ollama") @("cuda_v12", "cuda_v13", "rocm_v7_1", "rocm") @("ollama app.exe", "unins*", "app.ico")
  $Models = if ($env:OLLAMA_MODELS) { $env:OLLAMA_MODELS } else { Join-Path $env:USERPROFILE ".ollama\models" }
  Copy-Tree $Models (Join-Path $Out "runtime\models")
}

# 5. A practice copy of the sample file, so the original in PaySentry\sample_data stays untouched
$Demo = Join-Path $Out "Demo files"
New-Item -ItemType Directory -Force $Demo | Out-Null
Copy-Item (Join-Path $Project "sample_data\payroll_sample_300.csv") $Demo -Force
Copy-Item (Join-Path $Project "sample_data\payroll_sample_300.xlsx") $Demo -Force -ErrorAction SilentlyContinue

# 6. Start file
$bat = @'
@echo off
title PaySentry (keep this window open; close it to stop)
cd /d "%~dp0"
set "ROOT=%~dp0"
set PYTHONHOME=
set PYTHONPATH=
set PYTHONDONTWRITEBYTECODE=1
set PYTHONUTF8=1
set "PAYSENTRY_DATA=%ROOT%data"
set HOST=127.0.0.1
set PORT=8765
set OLLAMA_HOST=127.0.0.1:11435
set OLLAMA_URL=http://127.0.0.1:11435
set OLLAMA_MODEL=phi4-mini
set "OLLAMA_MODELS=%ROOT%runtime\models"

echo.
echo   PaySentry - payroll anomaly detector
echo   ------------------------------------
if exist "%ROOT%runtime\ollama\ollama.exe" (
  echo   Starting the local AI ^(Ollama, phi4-mini^)...
  start "" /b "%ROOT%runtime\ollama\ollama.exe" serve >nul 2>&1
) else (
  echo   Local AI not included: AI helpers use their offline versions.
)
echo   Opening http://localhost:8765 in the browser...
echo   Keep this window open during the demo. Close it to stop PaySentry.
echo.
start "" /b cmd /c "timeout /t 4 /nobreak >nul & start http://localhost:8765"
"%ROOT%runtime\python\python.exe" -s "%ROOT%PaySentry\run_server.py"
echo.
echo PaySentry stopped. If you saw an error above, take a photo of it.
pause
'@
Set-Content -Path (Join-Path $Out "START PaySentry.bat") -Value $bat -Encoding ASCII

$readme = @'
PaySentry - run from a pen drive (Windows, nothing to install)
================================================================

1. Copy this whole folder to the computer's Desktop (faster than running from the pen drive).
   From Google Drive: download the zip, right-click > Extract All, then open the extracted folder.
2. Double-click "START PaySentry.bat".
   If Windows shows "Windows protected your PC": click "More info" > "Run anyway".
3. The browser opens http://localhost:8765 (if not, type it in the address bar).
4. Upload "Demo files\payroll_sample_300.csv".
   For Check again: edit that same file in Excel or Notepad, save, then click Check again.
5. To stop: close the black PaySentry window.

The AI badge turns green ("AI ready") after a few seconds. On a slow computer the AI answers
take longer; everything else (upload, rules, report, export, history) never waits for the AI.

Folder contents
  START PaySentry.bat  start file
  PaySentry\           the app (same as the GitHub repository)
  Demo files\          a copy of the sample payroll file to use and edit during the demo
  runtime\             portable Python, Ollama and the phi4-mini model
  data\                created on first start: checks, rules and history of this computer
'@
Set-Content -Path (Join-Path $Out "READ ME FIRST.txt") -Value $readme -Encoding UTF8

$size = (Get-ChildItem $Out -Recurse -File | Measure-Object Length -Sum).Sum / 1GB
Write-Host ("Done: {0:N2} GB in {1}" -f $size, $Out)
