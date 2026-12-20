"""Job runner: sends workflows to ComfyUI, waits, saves results into the gallery."""
from __future__ import annotations

import asyncio
import shutil
import subprocess
import time
import traceback
import uuid
from pathlib import Path

from . import config, workflows as W
from .comfy import Comfy, ComfyError, outputs_of
from .store import characters, gallery, stories

JOBS: dict[str, dict] = {}
_listeners: set[asyncio.Queue] = set()
# One GPU per target, so jobs for the same target run one after another.
_target_locks: dict[str, asyncio.Lock] = {}


def _lock_for(target: str) -> asyncio.Lock:
    return _target_locks.setdefault(target, asyncio.Lock())


def _emit(job: dict) -> None:
    for q in list(_listeners):
        q.put_nowait({k: v for k, v in job.items() if not k.startswith("_")})


def subscribe() -> asyncio.Queue:
    q: asyncio.Queue = asyncio.Queue()
    _listeners.add(q)
    return q


def unsubscribe(q: asyncio.Queue) -> None:
    _listeners.discard(q)


def public_jobs() -> list[dict]:
    return sorted(({k: v for k, v in j.items() if not k.startswith("_")} for j in JOBS.values()),
                  key=lambda j: j["created"], reverse=True)[:40]


def _set(job: dict, **kw) -> None:
    job.update(kw)
    _emit(job)


def media_path(media_id: str) -> Path:
    item = gallery.get(media_id)
    if not item:
        raise ComfyError("That image isn't in your gallery anymore.")
    return config.MEDIA / item["file"]


def character_bits(char_id: str | None) -> tuple[str, dict | None, str | None]:
    """Prompt prefix, LoRA and cover image for a character."""
    if not char_id:
        return "", None, None
    c = characters.get(char_id)
    if not c:
        return "", None, None
    bits = ", ".join(x for x in (c.get("trigger"), c.get("description")) if x)
    return bits, c.get("lora"), c.get("cover")


def submit(kind: str, target: str, params: dict, label: str) -> dict:
    job = {
        "id": uuid.uuid4().hex[:10], "kind": kind, "target": target, "label": label,
        "status": "waiting", "position": None, "created": time.time(),
        "outputs": [], "error": None, "params": params, "step": "",
    }
    JOBS[job["id"]] = job
    job["_task"] = asyncio.create_task(_run(job))
    _emit(job)
    return job


async def cancel(job_id: str) -> bool:
    job = JOBS.get(job_id)
    if not job or job["status"] in ("done", "failed", "cancelled"):
        return False
    job["_cancel"] = True
    if job["status"] == "running":
        try:
            comfy = Comfy(config.load()["targets"][job["target"]]["url"])
            await comfy.interrupt()
            await comfy.close()
        except Exception:
            pass
    task = job.get("_task")
    if task:
        task.cancel()
    _set(job, status="cancelled")
    return True


async def _run(job: dict) -> None:
    cfg = config.load()
    t = cfg["targets"][job["target"]]
    try:
        async with _lock_for("cpu" if job["kind"] in LOCAL_ONLY else job["target"]):
            _set(job, status="running")
            comfy = None if job["kind"] in LOCAL_ONLY else Comfy(t["url"])
            try:
                await RUNNERS[job["kind"]](job, comfy, cfg, t)
            finally:
                if comfy:
                    await comfy.close()
        _set(job, status="done", step="")
    except asyncio.CancelledError:
        _set(job, status="cancelled")
    except ComfyError as e:
        _set(job, status="failed", error=str(e))
    except Exception as e:  # network down, pod asleep, etc.
        traceback.print_exc()
        msg = str(e) or e.__class__.__name__
        if "ConnectError" in repr(e) or "connect" in msg.lower():
            msg = f"Couldn't reach ComfyUI on {t['label']}. Is it running? Check the address in Settings."
        _set(job, status="failed", error=msg)


async def _execute(job: dict, comfy: Comfy, wf: dict, source: str, extra: dict) -> list[dict]:
    prompt_id = await comfy.queue(wf)
    started = time.time()
    while True:
        if job.get("_cancel"):
            raise asyncio.CancelledError
        entry = await comfy.history(prompt_id)
        if entry:
            status = entry.get("status", {})
            if status.get("status_str") == "error":
                msgs = [m[1].get("exception_message", "") for m in status.get("messages", []) if m[0] == "execution_error"]
                hint = " Try fewer seconds or a smaller size." if any("out of memory" in m.lower() for m in msgs) else ""
                raise ComfyError(("ComfyUI stopped: " + (msgs[0].strip() if msgs else "unknown error")) + hint)
            files = outputs_of(entry)
            if files or status.get("completed"):
                break
        pos = await comfy.queue_position(prompt_id)
        _set(job, position=pos, elapsed=round(time.time() - started))
        await asyncio.sleep(1.5)

    saved = []
    for f in outputs_of(entry):
        ext = Path(f["filename"]).suffix.lower()
        kind = "video" if ext in (".mp4", ".webm", ".mov", ".gif") else "image"
        name = f"{uuid.uuid4().hex[:12]}{ext}"
        await comfy.download(f["filename"], f.get("subfolder", ""), f.get("type", "output"), config.MEDIA / name)
        item = gallery.add({"file": name, "kind": kind, "target": job["target"], "source": source,
                            "seconds": round(time.time() - started), **extra})
        saved.append(item)
        job["outputs"].append(item["id"])
    _emit(job)
    return saved


async def _upload(comfy: Comfy, media_id: str) -> str:
    path = media_path(media_id)
    return await comfy.upload(path, f"kubro_{path.name}")


# ---------- runners ----------

async def run_image(job, comfy, cfg, t):
    p = job["params"]
    bits, lora, _ = character_bits(p.get("character"))
    prompt = ", ".join(x for x in (bits, p["prompt"]) if x)
    if p.get("source"):  # remix an existing image
        name = await _upload(comfy, p["source"])
        wf = W.image_to_image(t, name, prompt, p.get("negative") or cfg["negative"],
                              p.get("strength", 0.55), p.get("seed"), lora)
    else:
        wf = W.text_to_image(t, prompt, p.get("negative") or cfg["negative"], p.get("aspect", "1:1"),
                             p.get("seed"), lora, batch=int(p.get("count", 1)))
    _set(job, step="Painting")
    await _execute(job, comfy, wf, "image", {"prompt": p["prompt"], "character": p.get("character")})


async def run_video(job, comfy, cfg, t):
    p = job["params"]
    bits, _, cover = character_bits(p.get("character"))
    prompt = ", ".join(x for x in (bits, p["prompt"]) if x)
    start = p.get("image") or (cover if p.get("use_character_image", True) else None)
    name = await _upload(comfy, start) if start else None
    wf = W.video(t, prompt, p.get("negative") or cfg["video_negative"], p.get("seconds", 3),
                 p.get("seed"), name, p.get("aspect", "9:16"))
    _set(job, step="Animating")
    await _execute(job, comfy, wf, "video", {"prompt": p["prompt"], "character": p.get("character"),
                                             "from_image": start})


async def run_upscale(job, comfy, cfg, t):
    name = await _upload(comfy, job["params"]["image"])
    _set(job, step="Upscaling")
    await _execute(job, comfy, W.upscale(t, name), "upscale", {"from_image": job["params"]["image"]})


async def run_inpaint(job, comfy, cfg, t):
    p = job["params"]
    name = await comfy.upload(config.UPLOADS / p["masked_file"], f"kubro_mask_{p['masked_file']}")
    _set(job, step="Repainting")
    await _execute(job, comfy, W.inpaint(t, name, p["prompt"], cfg["negative"], p.get("seed")),
                   "inpaint", {"prompt": p["prompt"], "from_image": p.get("image")})


async def run_remove_bg(job, comfy, cfg, t):
    """Runs on the laptop's CPU with rembg, no GPU needed."""
    src = media_path(job["params"]["image"])
    _set(job, step="Cutting out")

    def work() -> Path:
        try:
            from rembg import remove
        except ImportError as e:
            raise ComfyError("Background removal needs rembg. Run: pip install rembg[cpu]") from e
        from PIL import Image
        out = config.MEDIA / f"{uuid.uuid4().hex[:12]}.png"
        remove(Image.open(src)).save(out)
        return out

    out = await asyncio.to_thread(work)
    item = gallery.add({"file": out.name, "kind": "image", "target": "local", "source": "cutout",
                        "from_image": job["params"]["image"]})
    job["outputs"].append(item["id"])


async def run_shot(job, comfy, cfg, t):
    """Story shot: keyframe image (unless one exists), then animate it."""
    p = job["params"]
    story = stories.get(p["story"])
    shot = next((s for s in story["shots"] if s["id"] == p["shot"]), None) if story else None
    if not shot:
        raise ComfyError("This shot was deleted.")
    bits, lora, _ = character_bits(shot.get("character"))
    prompt = ", ".join(x for x in (bits, story.get("style", ""), shot["prompt"] or shot["text"]) if x)
    _update_shot(story, shot["id"], status="rendering")
    try:
        if not shot.get("image") or p.get("redo_image"):
            _set(job, step="Keyframe")
            img = await _execute(job, comfy, W.text_to_image(t, prompt, cfg["negative"], story.get("aspect", "9:16"),
                                                             None, lora, prefix="kubro/story"),
                                 "story", {"prompt": prompt, "character": shot.get("character")})
            _update_shot(story, shot["id"], image=img[0]["id"])
            shot["image"] = img[0]["id"]
        _set(job, step="Animating")
        name = await _upload(comfy, shot["image"])
        vid = await _execute(job, comfy, W.video(t, prompt + ", " + (shot.get("motion") or "subtle cinematic motion"),
                                                 cfg["video_negative"], shot.get("seconds", 3), None, name,
                                                 story.get("aspect", "9:16"), prefix="kubro/story"),
                             "story", {"prompt": prompt, "from_image": shot["image"]})
        _update_shot(story, shot["id"], video=vid[0]["id"], status="done")
    except BaseException:
        _update_shot(story, shot["id"], status="failed")
        raise


def _update_shot(story: dict, shot_id: str, **patch) -> None:
    fresh = stories.get(story["id"])
    if not fresh:
        return
    for s in fresh["shots"]:
        if s["id"] == shot_id:
            s.update(patch)
    stories.update(story["id"], {"shots": fresh["shots"]})


async def run_stitch(job, comfy, cfg, t):
    """Join the story's clips into one MP4 with ffmpeg (runs on the laptop)."""
    story = stories.get(job["params"]["story"])
    clips = [media_path(s["video"]) for s in story["shots"] if s.get("video")]
    if len(clips) < 1:
        raise ComfyError("Render at least one shot first.")
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise ComfyError("ffmpeg isn't installed. Run scripts/setup_windows.ps1 again, or: winget install ffmpeg")
    _set(job, step="Stitching")
    w, h = (1080, 1920) if story.get("aspect", "9:16") == "9:16" else (1920, 1080) if story.get("aspect") == "16:9" else (1080, 1080)
    out = config.MEDIA / f"{uuid.uuid4().hex[:12]}.mp4"
    inputs, chains = [], []
    for i, c in enumerate(clips):
        inputs += ["-i", str(c)]
        chains.append(f"[{i}:v]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},fps=24,setsar=1,format=yuv420p[v{i}]")
    graph = ";".join(chains) + ";" + "".join(f"[v{i}]" for i in range(len(clips))) + f"concat=n={len(clips)}:v=1:a=0[out]"
    cmd = [ffmpeg, "-y", *inputs, "-filter_complex", graph, "-map", "[out]",
           "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-movflags", "+faststart", str(out)]
    proc = await asyncio.to_thread(subprocess.run, cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise ComfyError("ffmpeg couldn't join the clips: " + proc.stderr.strip().splitlines()[-1][:200])
    item = gallery.add({"file": out.name, "kind": "video", "target": "local", "source": "story-final",
                        "prompt": story.get("title", "")})
    stories.update(story["id"], {"final": item["id"]})
    job["outputs"].append(item["id"])


RUNNERS = {
    "image": run_image, "video": run_video, "upscale": run_upscale, "inpaint": run_inpaint,
    "remove_bg": run_remove_bg, "shot": run_shot, "stitch": run_stitch,
}
# These don't need ComfyUI, but go through the same queue so the phone sees progress.
LOCAL_ONLY = {"remove_bg", "stitch"}
