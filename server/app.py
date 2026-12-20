"""Kubro Studio server. Run: python -m server  (then open http://<laptop>:7860 on your phone)."""
from __future__ import annotations

import asyncio
import json
import re
import secrets
import uuid
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import config, jobs, runpod
from .comfy import Comfy
from .store import characters, gallery, stories

WEB = config.ROOT / "web"
app = FastAPI(title="Kubro Studio", docs_url=None, redoc_url=None)


# ---------- optional PIN ----------

@app.middleware("http")
async def pin_guard(request: Request, call_next):
    pin = config.load().get("pin")
    path = request.url.path
    if pin and (path.startswith("/api") or path.startswith("/media")) and path not in ("/api/login", "/api/ping"):
        given = request.headers.get("x-pin") or request.cookies.get("kubro_pin") or ""
        if not secrets.compare_digest(given, pin):
            return JSONResponse({"detail": "locked"}, status_code=401)
    return await call_next(request)


class Login(BaseModel):
    pin: str


@app.post("/api/login")
async def login(body: Login):
    pin = config.load().get("pin")
    if pin and not secrets.compare_digest(body.pin, pin):
        raise HTTPException(401, "That PIN doesn't match. Try again.")
    resp = JSONResponse({"ok": True})
    resp.set_cookie("kubro_pin", body.pin, max_age=60 * 60 * 24 * 180, httponly=True, samesite="strict")
    return resp


@app.get("/api/ping")
async def ping():
    return {"ok": True, "locked": bool(config.load().get("pin"))}


# ---------- settings & status ----------

@app.get("/api/config")
async def get_config():
    return config.public(config.load())


@app.post("/api/config")
async def set_config(patch: dict):
    if patch.get("pin") == "set":  # masked value echoed back, keep the real PIN
        patch.pop("pin")
    rp = patch.get("runpod", {})
    if str(rp.get("api_key", "")).startswith("••••"):
        rp.pop("api_key")
    if rp.get("pod_id") and not re.fullmatch(r"[A-Za-z0-9]{6,32}", rp["pod_id"]):
        raise HTTPException(400, "Pod ID should be letters and numbers only.")
    return config.public(config.save(patch))


@app.get("/api/status")
async def status():
    cfg = config.load()

    async def check(name: str, t: dict) -> dict:
        info = {"name": name, "label": t["label"], "online": False, "configured": bool(t["url"])}
        if not t["url"]:
            return info
        try:
            c = Comfy(t["url"])
            stats = await c.ping()
            await c.close()
            dev = (stats.get("devices") or [{}])[0]
            info.update(online=True, gpu=re.sub(r"^cuda:\d+\s*", "", dev.get("name", "").split(" : ")[0]).replace("NVIDIA GeForce ", ""),
                        vram_total=dev.get("vram_total"), vram_free=dev.get("vram_free"))
        except Exception:
            pass
        return info

    results = await asyncio.gather(*(check(n, t) for n, t in cfg["targets"].items()))
    return {"targets": results, "cloud_control": bool(cfg["runpod"]["api_key"] and cfg["runpod"]["pod_id"])}


@app.get("/api/models/{target}/{folder}")
async def list_models(target: str, folder: str):
    t = _target(target)
    c = Comfy(t["url"])
    try:
        return await c.models(folder)
    finally:
        await c.close()


def _target(name: str) -> dict:
    t = config.load()["targets"].get(name)
    if not t:
        raise HTTPException(400, "Unknown target. Use 'local' or 'cloud'.")
    return t


# ---------- generation ----------

class ImageReq(BaseModel):
    target: str = "local"
    prompt: str = Field(min_length=1, max_length=2000)
    negative: str = ""
    aspect: str = "1:1"
    count: int = Field(1, ge=1, le=4)
    seed: int | None = None
    character: str | None = None
    source: str | None = None       # gallery id to remix
    strength: float = 0.55


class VideoReq(BaseModel):
    target: str = "local"
    prompt: str = Field(min_length=1, max_length=2000)
    negative: str = ""
    seconds: float = Field(3, ge=1, le=10)
    aspect: str = "9:16"
    seed: int | None = None
    image: str | None = None        # gallery id to start from
    character: str | None = None
    use_character_image: bool = True


def _short(text: str, n: int = 48) -> str:
    text = text.strip().replace("\n", " ")
    return text if len(text) <= n else text[: n - 1] + "…"


@app.post("/api/generate/image")
async def gen_image(req: ImageReq):
    _target(req.target)
    return _pub(jobs.submit("image", req.target, req.model_dump(), _short(req.prompt)))


@app.post("/api/generate/video")
async def gen_video(req: VideoReq):
    _target(req.target)
    return _pub(jobs.submit("video", req.target, req.model_dump(), _short(req.prompt)))


class EditReq(BaseModel):
    target: str = "local"
    image: str


@app.post("/api/edit/upscale")
async def edit_upscale(req: EditReq):
    _need_media(req.image)
    return _pub(jobs.submit("upscale", req.target, req.model_dump(), "Upscale"))


@app.post("/api/edit/remove-bg")
async def edit_remove_bg(req: EditReq):
    _need_media(req.image)
    return _pub(jobs.submit("remove_bg", "local", req.model_dump(), "Remove background"))


@app.post("/api/edit/inpaint")
async def edit_inpaint(image: str = Form(...), prompt: str = Form(...), target: str = Form("local"),
                       file: UploadFile = File(...)):
    _need_media(image)
    name = f"{uuid.uuid4().hex[:12]}.png"
    (config.UPLOADS / name).write_bytes(await file.read())
    return _pub(jobs.submit("inpaint", target, {"image": image, "prompt": prompt, "masked_file": name},
                            "Repaint: " + _short(prompt, 32)))


def _need_media(media_id: str) -> None:
    if not gallery.get(media_id):
        raise HTTPException(404, "That image isn't in your gallery anymore.")


def _pub(job: dict) -> dict:
    return {k: v for k, v in job.items() if not k.startswith("_")}


# ---------- jobs ----------

@app.get("/api/jobs")
async def list_jobs():
    return jobs.public_jobs()


@app.post("/api/jobs/{job_id}/cancel")
async def cancel_job(job_id: str):
    return {"ok": await jobs.cancel(job_id)}


@app.get("/api/jobs/stream")
async def stream(request: Request):
    q = jobs.subscribe()

    async def events():
        try:
            yield "retry: 3000\n\n"
            while not await request.is_disconnected():
                try:
                    job = await asyncio.wait_for(q.get(), timeout=15)
                    yield f"data: {json.dumps(job)}\n\n"
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
        finally:
            jobs.unsubscribe(q)

    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# ---------- gallery & uploads ----------

ALLOWED = {".png", ".jpg", ".jpeg", ".webp", ".mp4", ".webm", ".mov"}


@app.post("/api/upload")
async def upload(file: UploadFile = File(...)):
    ext = Path(file.filename or "").suffix.lower()
    if ext not in ALLOWED:
        raise HTTPException(400, "Use a PNG, JPG, WEBP or MP4 file.")
    data = await file.read()
    if len(data) > 200 * 1024 * 1024:
        raise HTTPException(400, "That file is over 200 MB.")
    name = f"{uuid.uuid4().hex[:12]}{ext}"
    (config.MEDIA / name).write_bytes(data)
    kind = "video" if ext in (".mp4", ".webm", ".mov") else "image"
    return gallery.add({"file": name, "kind": kind, "target": "local", "source": "upload",
                        "prompt": Path(file.filename or "").stem})


@app.get("/api/gallery")
async def list_gallery(kind: str | None = None, character: str | None = None):
    items = gallery.all()
    if kind:
        items = [i for i in items if i["kind"] == kind]
    if character:
        items = [i for i in items if i.get("character") == character]
    return items


class GalleryPatch(BaseModel):
    favorite: bool | None = None


@app.patch("/api/gallery/{media_id}")
async def patch_gallery(media_id: str, body: GalleryPatch):
    item = gallery.update(media_id, body.model_dump(exclude_none=True))
    if not item:
        raise HTTPException(404, "Not found")
    return item


@app.delete("/api/gallery/{media_id}")
async def delete_gallery(media_id: str):
    item = gallery.remove(media_id)
    if item:
        (config.MEDIA / item["file"]).unlink(missing_ok=True)
    return {"ok": True}


@app.get("/media/{name}")
async def media(name: str):
    path = (config.MEDIA / name).resolve()
    if path.parent != config.MEDIA.resolve() or not path.exists():
        raise HTTPException(404, "Not found")
    return FileResponse(path, headers={"Cache-Control": "public, max-age=31536000, immutable"})


# ---------- characters ----------

class CharacterReq(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    description: str = ""
    trigger: str = ""
    lora_file: str = ""
    lora_strength: float = 0.85
    refs: list[str] = []
    cover: str | None = None


def _char_data(req: CharacterReq) -> dict:
    d = req.model_dump()
    d["lora"] = {"file": d.pop("lora_file"), "strength": d.pop("lora_strength")} if req.lora_file else None
    d["cover"] = req.cover or (req.refs[0] if req.refs else None)
    return d


@app.get("/api/characters")
async def list_characters():
    return characters.all()


@app.post("/api/characters")
async def add_character(req: CharacterReq):
    return characters.add(_char_data(req))


@app.put("/api/characters/{char_id}")
async def update_character(char_id: str, req: CharacterReq):
    item = characters.update(char_id, _char_data(req))
    if not item:
        raise HTTPException(404, "Character not found")
    return item


@app.delete("/api/characters/{char_id}")
async def delete_character(char_id: str):
    characters.remove(char_id)
    return {"ok": True}


# ---------- stories ----------

class StoryReq(BaseModel):
    title: str = Field("Untitled story", max_length=80)
    script: str = ""
    aspect: str = "9:16"
    style: str = "cinematic, soft film grain, warm faded colors"
    character: str | None = None
    seconds: float = 3


def split_script(script: str, character: str | None, seconds: float) -> list[dict]:
    """One shot per paragraph; long paragraphs are split into ~2-sentence beats."""
    shots = []
    for para in [p.strip() for p in re.split(r"\n\s*\n", script) if p.strip()]:
        sentences = re.split(r"(?<=[.!?])\s+", para)
        for i in range(0, len(sentences), 2):
            text = " ".join(sentences[i:i + 2]).strip()
            if text:
                shots.append({"id": uuid.uuid4().hex[:8], "text": text, "prompt": "", "motion": "",
                              "character": character, "seconds": seconds, "image": None, "video": None,
                              "status": "draft"})
    return shots


@app.get("/api/stories")
async def list_stories():
    return stories.all()


@app.post("/api/stories")
async def add_story(req: StoryReq):
    d = req.model_dump()
    d["shots"] = split_script(req.script, req.character, req.seconds)
    d["final"] = None
    return stories.add(d)


@app.put("/api/stories/{story_id}")
async def update_story(story_id: str, body: dict):
    allowed = {k: v for k, v in body.items() if k in ("title", "aspect", "style", "character", "shots", "script")}
    item = stories.update(story_id, allowed)
    if not item:
        raise HTTPException(404, "Story not found")
    return item


@app.post("/api/stories/{story_id}/resplit")
async def resplit_story(story_id: str):
    s = stories.get(story_id) or _404()
    return stories.update(story_id, {"shots": split_script(s.get("script", ""), s.get("character"), s.get("seconds", 3))})


@app.delete("/api/stories/{story_id}")
async def delete_story(story_id: str):
    stories.remove(story_id)
    return {"ok": True}


class RenderReq(BaseModel):
    target: str = "local"
    shots: list[str] | None = None   # None = every shot without a video
    redo_image: bool = False


@app.post("/api/stories/{story_id}/render")
async def render_story(story_id: str, req: RenderReq):
    s = stories.get(story_id) or _404()
    _target(req.target)
    todo = [sh for sh in s["shots"] if (req.shots and sh["id"] in req.shots) or (not req.shots and not sh.get("video"))]
    out = []
    for n, sh in enumerate(todo, 1):
        out.append(_pub(jobs.submit("shot", req.target, {"story": story_id, "shot": sh["id"], "redo_image": req.redo_image},
                                    f"{_short(s['title'], 24)} · shot {s['shots'].index(sh) + 1}")))
    return out


@app.post("/api/stories/{story_id}/stitch")
async def stitch_story(story_id: str):
    s = stories.get(story_id) or _404()
    return _pub(jobs.submit("stitch", "local", {"story": story_id}, f"Stitch · {_short(s['title'], 28)}"))


def _404():
    raise HTTPException(404, "Story not found")


# ---------- rented GPU control ----------

def _rp() -> tuple[str, str]:
    rp = config.load()["runpod"]
    if not rp["api_key"] or not rp["pod_id"]:
        raise HTTPException(400, "Add your RunPod API key and pod ID in Settings first.")
    return rp["api_key"], rp["pod_id"]


@app.get("/api/cloud")
async def cloud_status():
    try:
        return await runpod.status(*_rp())
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(502, f"Couldn't reach RunPod: {e}")


@app.post("/api/cloud/{action}")
async def cloud_action(action: str):
    if action not in ("start", "stop"):
        raise HTTPException(404, "Unknown action")
    key, pod = _rp()
    try:
        res = await (runpod.start if action == "start" else runpod.stop)(key, pod)
    except Exception as e:
        raise HTTPException(502, f"RunPod said: {e}")
    if action == "start":  # point the cloud target at this pod automatically
        config.save({"targets": {"cloud": {"url": f"https://{pod}-8188.proxy.runpod.net"}}})
    return res


# ---------- web app ----------

app.mount("/static", StaticFiles(directory=WEB), name="static")


@app.get("/manifest.webmanifest")
async def manifest():
    return FileResponse(WEB / "manifest.webmanifest", media_type="application/manifest+json")


@app.get("/sw.js")
async def sw():
    return FileResponse(WEB / "sw.js", media_type="text/javascript")


@app.get("/{path:path}")
async def spa(path: str):
    return FileResponse(WEB / "index.html", headers={"Cache-Control": "no-cache"})
