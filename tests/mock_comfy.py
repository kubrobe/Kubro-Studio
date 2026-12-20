"""A fake ComfyUI for testing Kubro Studio without a GPU.
Run: python -m uvicorn tests.mock_comfy:app --port 8188
It checks every node type against the real ComfyUI names the studio relies on,
then returns a placeholder image or video after a short delay."""
from __future__ import annotations

import asyncio
import shutil
import subprocess
import tempfile
import time
import uuid
from pathlib import Path

from fastapi import FastAPI, File, Form, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from PIL import Image, ImageDraw

KNOWN = {
    "CheckpointLoaderSimple", "LoraLoader", "CLIPTextEncode", "FluxGuidance", "EmptyLatentImage",
    "EmptySD3LatentImage", "KSampler", "VAEDecode", "SaveImage", "LoadImage", "ImageScaleToTotalPixels",
    "VAEEncode", "VAEEncodeForInpaint", "UpscaleModelLoader", "ImageUpscaleWithModel", "UNETLoader",
    "UnetLoaderGGUF", "CLIPLoader", "CLIPLoaderGGUF", "VAELoader", "ModelSamplingSD3",
    "Wan22ImageToVideoLatent", "CreateVideo", "SaveVideo",
}
OUT = Path(tempfile.mkdtemp(prefix="mockcomfy_"))
app = FastAPI()
HISTORY: dict[str, dict] = {}
SEEN: list[dict] = []


@app.get("/system_stats")
async def stats():
    return {"devices": [{"name": "cuda:0 NVIDIA GeForce RTX 3050 6GB Laptop GPU : cudaMallocAsync",
                         "vram_total": 6 * 1024**3, "vram_free": 5 * 1024**3}]}


@app.get("/models/{folder}")
async def models(folder: str):
    return {"checkpoints": ["DreamShaperXL_Lightning.safetensors"], "loras": ["kubro_char.safetensors"]}.get(folder, [])


@app.post("/upload/image")
async def upload(image: UploadFile = File(...), overwrite: str = Form("true")):
    (OUT / image.filename).write_bytes(await image.read())
    return {"name": image.filename, "subfolder": "", "type": "input"}


@app.post("/prompt")
async def prompt(body: dict):
    wf = body["prompt"]
    SEEN.append(wf)
    errors = {nid: {"class_type": n["class_type"], "errors": [{"message": "unknown node"}]}
              for nid, n in wf.items() if n["class_type"] not in KNOWN}
    for nid, n in wf.items():  # every link must point to an existing node
        for v in n["inputs"].values():
            if isinstance(v, list) and len(v) == 2 and isinstance(v[0], str) and v[0] not in wf:
                errors[nid] = {"class_type": n["class_type"], "errors": [{"message": f"missing link {v}"}]}
    if errors:
        return JSONResponse({"error": {"message": "Prompt outputs failed validation"}, "node_errors": errors}, 400)
    pid = uuid.uuid4().hex
    asyncio.create_task(_work(pid, wf))
    return {"prompt_id": pid}


async def _work(pid: str, wf: dict):
    await asyncio.sleep(2)
    outputs = {}
    for nid, n in wf.items():
        if n["class_type"] == "SaveImage":
            batch = next((x["inputs"].get("batch_size", 1) for x in wf.values() if "batch_size" in x["inputs"]), 1)
            lat = next((x["inputs"] for x in wf.values() if x["class_type"].startswith("Empty")), {"width": 768, "height": 768})
            imgs = []
            for b in range(batch):
                name = f"img_{uuid.uuid4().hex[:6]}.png"
                _fake_image(OUT / name, lat.get("width", 768), lat.get("height", 768), b)
                imgs.append({"filename": name, "subfolder": "", "type": "output"})
            outputs[nid] = {"images": imgs}
        if n["class_type"] == "SaveVideo":
            lat = next(x["inputs"] for x in wf.values() if x["class_type"] == "Wan22ImageToVideoLatent")
            name = f"vid_{uuid.uuid4().hex[:6]}.mp4"
            _fake_video(OUT / name, lat["width"], lat["height"], lat["length"])
            outputs[nid] = {"images": [{"filename": name, "subfolder": "", "type": "output"}], "animated": [True]}
    HISTORY[pid] = {"outputs": outputs, "status": {"status_str": "success", "completed": True, "messages": []}}


def _fake_image(path: Path, w: int, h: int, seed: int):
    img = Image.new("RGB", (w, h), (12, 12, 12))
    d = ImageDraw.Draw(img)
    for y in range(h):
        t = y / h
        d.line([(0, y), (w, y)], fill=(int(40 + 60 * t + seed * 20), int(38 + 50 * t), int(30 + 30 * t)))
    d.ellipse([w * .3, h * .3, w * .7, h * .7], outline=(154, 170, 148), width=4)
    img.save(path)


def _fake_video(path: Path, w: int, h: int, frames: int):
    ff = shutil.which("ffmpeg")
    subprocess.run([ff, "-y", "-f", "lavfi", "-i", f"testsrc2=size={w}x{h}:rate=24", "-frames:v", str(frames),
                    "-pix_fmt", "yuv420p", str(path)], capture_output=True)


@app.get("/history/{pid}")
async def history(pid: str):
    return {pid: HISTORY[pid]} if pid in HISTORY else {}


@app.get("/queue")
async def queue():
    return {"queue_running": [], "queue_pending": []}


@app.post("/interrupt")
async def interrupt():
    return {}


@app.get("/view")
async def view(filename: str, subfolder: str = "", type: str = "output"):
    return FileResponse(OUT / filename)


@app.get("/_seen")
async def seen():
    return SEEN
