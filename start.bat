@echo off
title Kubro Studio
cd /d "%~dp0"
if not exist tools\ComfyUI\venv\Scripts\python.exe (
  echo ComfyUI isn't installed yet. Run scripts\setup_windows.ps1 first.
  pause & exit /b 1
)
rem ComfyUI tuned for RTX 3050 6 GB + 8 GB RAM:
rem   --lowvram     moves model parts to RAM when VRAM is full
rem   --cache-none  frees RAM between jobs (remove it after a RAM upgrade for faster repeats)
start "ComfyUI" /min tools\ComfyUI\venv\Scripts\python.exe tools\ComfyUI\main.py --listen 127.0.0.1 --port 8188 --lowvram --cache-none --preview-method none
echo Starting ComfyUI in the background...
timeout /t 6 /nobreak >nul
.venv\Scripts\python.exe -m server
pause
