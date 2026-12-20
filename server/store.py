"""Tiny JSON store: gallery, characters and stories, saved in data/*.json."""
from __future__ import annotations

import json
import threading
import time
import uuid
from pathlib import Path

from .config import DATA

_lock = threading.Lock()


class Collection:
    def __init__(self, name: str):
        self.path: Path = DATA / f"{name}.json"
        self.items: dict[str, dict] = {}
        if self.path.exists():
            try:
                self.items = {i["id"]: i for i in json.loads(self.path.read_text("utf-8"))}
            except (json.JSONDecodeError, KeyError):
                self.items = {}

    def _flush(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(list(self.items.values()), indent=1, ensure_ascii=False), "utf-8")
        tmp.replace(self.path)

    def all(self, newest_first: bool = True) -> list[dict]:
        return sorted(self.items.values(), key=lambda i: i.get("created", 0), reverse=newest_first)

    def get(self, item_id: str) -> dict | None:
        return self.items.get(item_id)

    def add(self, data: dict) -> dict:
        with _lock:
            item = {"id": uuid.uuid4().hex[:12], "created": time.time(), **data}
            self.items[item["id"]] = item
            self._flush()
            return item

    def update(self, item_id: str, patch: dict) -> dict | None:
        with _lock:
            item = self.items.get(item_id)
            if not item:
                return None
            item.update(patch)
            item["updated"] = time.time()
            self._flush()
            return item

    def remove(self, item_id: str) -> dict | None:
        with _lock:
            item = self.items.pop(item_id, None)
            self._flush()
            return item


gallery = Collection("gallery")        # {id, file, kind: image|video, prompt, target, source, character}
characters = Collection("characters")  # {id, name, description, trigger, lora:{file,strength}, refs:[media ids], cover}
stories = Collection("stories")        # {id, title, aspect, target, shots:[{id, text, prompt, character, seconds, image, video, status}], final}
