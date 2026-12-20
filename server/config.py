"""Settings for Kubro Studio, stored in data/config.json and editable from the app."""
from __future__ import annotations

import json
import threading
from copy import deepcopy
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
MEDIA = DATA / "media"
UPLOADS = DATA / "uploads"
for d in (DATA, MEDIA, UPLOADS):
    d.mkdir(parents=True, exist_ok=True)

CONFIG_FILE = DATA / "config.json"

# Two targets: "local" (your laptop's ComfyUI, tuned for 6 GB VRAM + 8 GB RAM)
# and "cloud" (ComfyUI on a rented GPU). Every model name is editable in Settings.
DEFAULTS: dict = {
    "pin": "",  # optional: set a PIN so only you can open the studio
    "targets": {
        "local": {
            "label": "Laptop",
            "url": "http://127.0.0.1:8188",
            "image": {
                "family": "sdxl",
                "checkpoint": "DreamShaperXL_Lightning.safetensors",
                "steps": 6,
                "cfg": 2.0,
                "sampler": "dpmpp_sde",
                "scheduler": "karras",
                "max_side": 1024,
            },
            "video": {
                "loader": "gguf",  # gguf keeps Wan 2.2 5B inside 6 GB VRAM / 8 GB RAM
                "unet": "Wan2.2-TI2V-5B-Q4_K_M.gguf",
                "clip": "umt5-xxl-encoder-Q4_K_M.gguf",
                "vae": "wan2.2_vae.safetensors",
                "width": 480,
                "height": 832,
                "fps": 24,
                "steps": 20,
                "cfg": 5.0,
                "max_seconds": 3,
            },
            "upscale_model": "RealESRGAN_x4plus.pth",
            "inpaint_checkpoint": "DreamShaperXL_Lightning.safetensors",
        },
        "cloud": {
            "label": "Rented GPU",
            "url": "",  # e.g. https://<pod-id>-8188.proxy.runpod.net
            "image": {
                "family": "flux",
                "checkpoint": "flux1-dev-fp8.safetensors",
                "steps": 24,
                "cfg": 1.0,
                "guidance": 3.5,
                "sampler": "euler",
                "scheduler": "simple",
                "max_side": 1536,
            },
            "video": {
                "loader": "safetensors",
                "unet": "wan2.2_ti2v_5B_fp16.safetensors",
                "clip": "umt5_xxl_fp8_e4m3fn_scaled.safetensors",
                "vae": "wan2.2_vae.safetensors",
                "width": 704,
                "height": 1280,
                "fps": 24,
                "steps": 30,
                "cfg": 5.0,
                "max_seconds": 5,
            },
            "upscale_model": "4x-UltraSharp.pth",
            "inpaint_checkpoint": "DreamShaperXL_Lightning.safetensors",
        },
    },
    "runpod": {"api_key": "", "pod_id": ""},
    "negative": "blurry, lowres, deformed, extra fingers, watermark, text, jpeg artifacts",
    "video_negative": "static, still frame, blurry, distorted face, jitter, low quality, watermark, subtitles",
}

_lock = threading.Lock()


def _merge(base: dict, extra: dict) -> dict:
    out = deepcopy(base)
    for k, v in extra.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def load() -> dict:
    with _lock:
        if CONFIG_FILE.exists():
            try:
                return _merge(DEFAULTS, json.loads(CONFIG_FILE.read_text("utf-8")))
            except json.JSONDecodeError:
                pass
        return deepcopy(DEFAULTS)


def save(patch: dict) -> dict:
    cfg = _merge(load(), patch)
    with _lock:
        CONFIG_FILE.write_text(json.dumps(cfg, indent=2), "utf-8")
    return cfg


def public(cfg: dict) -> dict:
    """Config safe to send to the browser (secrets masked)."""
    c = deepcopy(cfg)
    if c["runpod"].get("api_key"):
        c["runpod"]["api_key"] = "••••" + c["runpod"]["api_key"][-4:]
    c["pin"] = "set" if c.get("pin") else ""
    return c
