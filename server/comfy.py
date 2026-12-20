"""Thin async client for a ComfyUI server (local or on a rented GPU)."""
from __future__ import annotations

import uuid
from pathlib import Path

import httpx


class ComfyError(RuntimeError):
    pass


class Comfy:
    def __init__(self, url: str, timeout: float = 30.0):
        if not url:
            raise ComfyError("No ComfyUI address set for this target. Add it in Settings.")
        self.url = url.rstrip("/")
        self.client_id = uuid.uuid4().hex
        self._http = httpx.AsyncClient(base_url=self.url, timeout=timeout)

    async def close(self) -> None:
        await self._http.aclose()

    async def ping(self) -> dict:
        r = await self._http.get("/system_stats", timeout=6)
        r.raise_for_status()
        return r.json()

    async def models(self, folder: str) -> list[str]:
        """List model files ComfyUI sees in a folder (checkpoints, loras, ...)."""
        try:
            r = await self._http.get(f"/models/{folder}", timeout=8)
            r.raise_for_status()
            return r.json()
        except httpx.HTTPError:
            return []

    async def upload(self, path: Path, name: str | None = None) -> str:
        name = name or path.name
        with path.open("rb") as f:
            r = await self._http.post(
                "/upload/image",
                files={"image": (name, f, "image/png")},
                data={"overwrite": "true"},
            )
        r.raise_for_status()
        info = r.json()
        sub = info.get("subfolder") or ""
        return f"{sub}/{info['name']}" if sub else info["name"]

    async def queue(self, workflow: dict) -> str:
        r = await self._http.post("/prompt", json={"prompt": workflow, "client_id": self.client_id})
        if r.status_code != 200:
            raise ComfyError(_explain(r))
        return r.json()["prompt_id"]

    async def history(self, prompt_id: str) -> dict | None:
        r = await self._http.get(f"/history/{prompt_id}")
        r.raise_for_status()
        return r.json().get(prompt_id)

    async def queue_position(self, prompt_id: str) -> int | None:
        try:
            r = await self._http.get("/queue", timeout=6)
            q = r.json()
        except (httpx.HTTPError, ValueError):
            return None
        if any(item[1] == prompt_id for item in q.get("queue_running", [])):
            return 0
        for i, item in enumerate(q.get("queue_pending", []), start=1):
            if item[1] == prompt_id:
                return i
        return None

    async def interrupt(self) -> None:
        await self._http.post("/interrupt")

    async def download(self, filename: str, subfolder: str, kind: str, dest: Path) -> Path:
        params = {"filename": filename, "subfolder": subfolder, "type": kind}
        async with self._http.stream("GET", "/view", params=params, timeout=300) as r:
            r.raise_for_status()
            with dest.open("wb") as f:
                async for chunk in r.aiter_bytes():
                    f.write(chunk)
        return dest


def outputs_of(entry: dict) -> list[dict]:
    """Flatten every saved image/video from a ComfyUI history entry."""
    files = []
    for node_out in entry.get("outputs", {}).values():
        for key in ("images", "videos", "gifs", "video"):
            for item in node_out.get(key, []) or []:
                if item.get("type") == "output":
                    files.append(item)
    return files


def _explain(r: httpx.Response) -> str:
    try:
        data = r.json()
    except ValueError:
        return f"ComfyUI refused the job ({r.status_code})."
    err = data.get("error", {})
    msg = err.get("message", "ComfyUI refused the job.")
    details = []
    for node in (data.get("node_errors") or {}).values():
        for e in node.get("errors", []):
            details.append(f"{node.get('class_type')}: {e.get('details') or e.get('message')}")
    if details:
        msg += " " + "; ".join(details[:3])
    if "not in list" in msg or "value_not_in_list" in str(data):
        msg += " A model file is missing. Check the model names in Settings."
    return msg
