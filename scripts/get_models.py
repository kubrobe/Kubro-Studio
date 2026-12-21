"""Download the models Kubro Studio expects into a ComfyUI folder.

    python scripts/get_models.py --comfy C:/kubro/ComfyUI --profile local
    python scripts/get_models.py --comfy /workspace/ComfyUI --profile cloud

Safe to run again: files already there are skipped. Uses only the standard library.
"""
from __future__ import annotations

import argparse
import shutil
import sys
import time
import urllib.request
from pathlib import Path

HF = "https://huggingface.co"
FILES = {
    # (subfolder, filename, url, size note)
    "sdxl": ("checkpoints", "DreamShaperXL_Lightning.safetensors",
             f"{HF}/Lykon/dreamshaper-xl-lightning/resolve/main/DreamShaperXL_Lightning.safetensors", "6.9 GB"),
    "wan5b_gguf": ("unet", "Wan2.2-TI2V-5B-Q4_K_M.gguf",
                   f"{HF}/QuantStack/Wan2.2-TI2V-5B-GGUF/resolve/main/Wan2.2-TI2V-5B-Q4_K_M.gguf", "3.4 GB"),
    "umt5_gguf": ("text_encoders", "umt5-xxl-encoder-Q4_K_M.gguf",
                  f"{HF}/city96/umt5-xxl-encoder-gguf/resolve/main/umt5-xxl-encoder-Q4_K_M.gguf", "3.7 GB"),
    "wan_vae": ("vae", "wan2.2_vae.safetensors",
                f"{HF}/Comfy-Org/Wan_2.2_ComfyUI_Repackaged/resolve/main/split_files/vae/wan2.2_vae.safetensors", "1.4 GB"),
    "esrgan": ("upscale_models", "RealESRGAN_x4plus.pth",
               "https://github.com/xinntao/Real-ESRGAN/releases/download/v0.1.0/RealESRGAN_x4plus.pth", "64 MB"),
    # rented GPU extras
    "flux": ("checkpoints", "flux1-dev-fp8.safetensors",
             f"{HF}/Comfy-Org/flux1-dev/resolve/main/flux1-dev-fp8.safetensors", "17 GB"),
    "wan5b": ("diffusion_models", "wan2.2_ti2v_5B_fp16.safetensors",
              f"{HF}/Comfy-Org/Wan_2.2_ComfyUI_Repackaged/resolve/main/split_files/diffusion_models/wan2.2_ti2v_5B_fp16.safetensors", "10 GB"),
    "umt5": ("text_encoders", "umt5_xxl_fp8_e4m3fn_scaled.safetensors",
             f"{HF}/Comfy-Org/Wan_2.1_ComfyUI_repackaged/resolve/main/split_files/text_encoders/umt5_xxl_fp8_e4m3fn_scaled.safetensors", "6.7 GB"),
    "ultrasharp": ("upscale_models", "4x-UltraSharp.pth",
                   f"{HF}/Kim2091/UltraSharp/resolve/main/4x-UltraSharp.pth", "67 MB"),
}
PROFILES = {
    "local": ["sdxl", "esrgan", "wan5b_gguf", "umt5_gguf", "wan_vae"],
    "images": ["sdxl", "esrgan"],                       # ~7 GB: images, remix, repaint, upscale
    "video": ["wan5b_gguf", "umt5_gguf", "wan_vae"],     # ~8.5 GB: add when you have time
    "cloud": ["flux", "sdxl", "wan5b", "umt5", "wan_vae", "ultrasharp"],
}


def fetch(url: str, dest: Path, tries: int = 30) -> None:
    """Resumable download: keeps the .part file and continues after a dropped connection."""
    tmp = dest.with_suffix(dest.suffix + ".part")
    for attempt in range(1, tries + 1):
        have = tmp.stat().st_size if tmp.exists() else 0
        headers = {"User-Agent": "kubro-studio"}
        if have:
            headers["Range"] = f"bytes={have}-"
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=60) as r:
                if have and r.status != 206:  # server ignored the range: start over
                    have = 0
                total = have + int(r.headers.get("Content-Length") or 0)
                with tmp.open("ab" if have else "wb") as f:
                    done = have
                    last = time.time()
                    while chunk := r.read(1 << 20):
                        f.write(chunk)
                        done += len(chunk)
                        if total and time.time() - last > 5:
                            last = time.time()
                            print(f"    {done / 2**30:5.2f} / {total / 2**30:.2f} GB  {done * 100 // total:3d}%", flush=True)
            if total and tmp.stat().st_size < total:
                raise IOError("connection closed early")
            tmp.replace(dest)
            return
        except Exception as e:
            print(f"    attempt {attempt} interrupted ({e}); resuming in 10s", flush=True)
            time.sleep(10)
    raise IOError(f"gave up after {tries} attempts")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--comfy", required=True, help="Path to your ComfyUI folder")
    ap.add_argument("--profile", choices=PROFILES, default="local")
    a = ap.parse_args()
    models = Path(a.comfy) / "models"
    if not models.exists():
        sys.exit(f"Couldn't find {models}. Point --comfy at the ComfyUI folder.")
    keys = PROFILES[a.profile]
    print(f"Kubro Studio models ({a.profile}):")
    for k in keys:
        sub, name, url, size = FILES[k]
        dest = models / sub / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.exists() and dest.stat().st_size > 1_000_000:
            print(f"  [ok] {name} already there")
            continue
        free = shutil.disk_usage(dest.parent).free / 2**30
        print(f"  [get] {name} ({size}, {free:.0f} GB free on disk)", flush=True)
        try:
            fetch(url, dest)
        except Exception as e:  # keep going so one failure doesn't block the rest
            print(f"    Couldn't download {name}: {e}. Run this again later to retry.")
    print("Done.", flush=True)


if __name__ == "__main__":
    main()
