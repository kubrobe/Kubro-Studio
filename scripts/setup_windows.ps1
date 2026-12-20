# Kubro Studio one-time setup for Windows 11 (HP Victus, RTX 3050 6 GB).
# Run in PowerShell from the kubro-studio folder:
#   powershell -ExecutionPolicy Bypass -File scripts\setup_windows.ps1
# It installs: Python 3.12, Git, ffmpeg, Tailscale, ComfyUI (+ GGUF nodes), the studio, and the laptop models (~15 GB).

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Tools = Join-Path $Root "tools"
$Comfy = Join-Path $Tools "ComfyUI"
New-Item -ItemType Directory -Force -Path $Tools | Out-Null

function Step($t) { Write-Host "`n== $t" -ForegroundColor DarkGreen }
function Have($cmd) { [bool](Get-Command $cmd -ErrorAction SilentlyContinue) }
function Refresh-Path { $env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [Environment]::GetEnvironmentVariable("Path", "User") }

Step "Apps (winget)"
$apps = @(
  @{ id = "Python.Python.3.12"; cmd = "py" },
  @{ id = "Git.Git"; cmd = "git" },
  @{ id = "Gyan.FFmpeg"; cmd = "ffmpeg" },
  @{ id = "Tailscale.Tailscale"; cmd = "tailscale" }
)
foreach ($a in $apps) {
  if (Have $a.cmd) { Write-Host "  ok  $($a.id)" }
  else { winget install --id $a.id -e --accept-source-agreements --accept-package-agreements; Refresh-Path }
}

Step "ComfyUI"
if (-not (Test-Path $Comfy)) { git clone --depth 1 https://github.com/comfyanonymous/ComfyUI $Comfy }
$Gguf = Join-Path $Comfy "custom_nodes\ComfyUI-GGUF"
if (-not (Test-Path $Gguf)) { git clone --depth 1 https://github.com/city96/ComfyUI-GGUF $Gguf }
$CVenv = Join-Path $Comfy "venv"
if (-not (Test-Path $CVenv)) { py -3.12 -m venv $CVenv }
$CPy = Join-Path $CVenv "Scripts\python.exe"
& $CPy -m pip install --upgrade pip
& $CPy -m pip install torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cu128
& $CPy -m pip install -r (Join-Path $Comfy "requirements.txt")
& $CPy -m pip install -r (Join-Path $Gguf "requirements.txt")

Step "Kubro Studio"
$SVenv = Join-Path $Root ".venv"
if (-not (Test-Path $SVenv)) { py -3.12 -m venv $SVenv }
$SPy = Join-Path $SVenv "Scripts\python.exe"
& $SPy -m pip install --upgrade pip
& $SPy -m pip install -r (Join-Path $Root "requirements.txt")

Step "Laptop models (about 15 GB, resumable)"
& $SPy (Join-Path $Root "scripts\get_models.py") --comfy $Comfy --profile local

Step "Firewall: let your phone reach the studio on port 7860"
try {
  if (-not (Get-NetFirewallRule -DisplayName "Kubro Studio" -ErrorAction SilentlyContinue)) {
    Start-Process powershell -Verb RunAs -Wait -ArgumentList "-Command", "New-NetFirewallRule -DisplayName 'Kubro Studio' -Direction Inbound -Protocol TCP -LocalPort 7860 -Action Allow -Profile Private"
  }
} catch { Write-Host "  Skipped. Allow port 7860 by hand if your phone can't connect." }

Write-Host "`nAll set. Next:" -ForegroundColor DarkGreen
Write-Host "  1. Open Tailscale, sign in, and install Tailscale on your phone with the same account."
Write-Host "  2. Double-click start.bat"
Write-Host "  3. Open the Tailscale address it prints on your phone, then Share > Add to Home screen."
