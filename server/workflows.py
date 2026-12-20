"""ComfyUI API-format workflows built in code, so every setting is visible and editable.

All nodes used here ship with ComfyUI itself, except UnetLoaderGGUF / CLIPLoaderGGUF,
which come from the ComfyUI-GGUF custom node (installed by the setup script).
"""
from __future__ import annotations

import random


def _seed(seed: int | None) -> int:
    return seed if seed not in (None, -1) else random.randint(0, 2**48)


def _snap(v: int, step: int = 16) -> int:
    return max(step, int(round(v / step)) * step)


def size_for(aspect: str, max_side: int) -> tuple[int, int]:
    w, h = {"1:1": (1, 1), "4:5": (4, 5), "9:16": (9, 16), "16:9": (16, 9), "3:4": (3, 4)}.get(aspect, (1, 1))
    scale = max_side / max(w, h)
    # keep total pixels sensible for SDXL/FLUX (~1 MP on laptop)
    return _snap(w * scale), _snap(h * scale)


def _model_and_clip(wf: dict, ckpt: str, lora: dict | None) -> tuple[list, list, list]:
    wf["1"] = {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": ckpt}}
    model, clip, vae = ["1", 0], ["1", 1], ["1", 2]
    if lora and lora.get("file"):
        s = float(lora.get("strength", 0.85))
        wf["2"] = {
            "class_type": "LoraLoader",
            "inputs": {"model": model, "clip": clip, "lora_name": lora["file"],
                       "strength_model": s, "strength_clip": s},
        }
        model, clip = ["2", 0], ["2", 1]
    return model, clip, vae


def _conditioning(wf: dict, clip: list, prompt: str, negative: str, family: str, guidance: float) -> tuple[list, list]:
    wf["3"] = {"class_type": "CLIPTextEncode", "inputs": {"text": prompt, "clip": clip}}
    wf["4"] = {"class_type": "CLIPTextEncode", "inputs": {"text": "" if family == "flux" else negative, "clip": clip}}
    pos = ["3", 0]
    if family == "flux":
        wf["5"] = {"class_type": "FluxGuidance", "inputs": {"conditioning": pos, "guidance": guidance}}
        pos = ["5", 0]
    return pos, ["4", 0]


def text_to_image(t: dict, prompt: str, negative: str, aspect: str, seed: int | None,
                  lora: dict | None = None, batch: int = 1, prefix: str = "kubro/img") -> dict:
    im = t["image"]
    family = im.get("family", "sdxl")
    w, h = size_for(aspect, im["max_side"])
    wf: dict = {}
    model, clip, vae = _model_and_clip(wf, im["checkpoint"], lora)
    pos, neg = _conditioning(wf, clip, prompt, negative, family, im.get("guidance", 3.5))
    latent_node = "EmptySD3LatentImage" if family == "flux" else "EmptyLatentImage"
    wf["6"] = {"class_type": latent_node, "inputs": {"width": w, "height": h, "batch_size": batch}}
    wf["7"] = {"class_type": "KSampler", "inputs": {
        "model": model, "positive": pos, "negative": neg, "latent_image": ["6", 0],
        "seed": _seed(seed), "steps": im["steps"], "cfg": im["cfg"],
        "sampler_name": im["sampler"], "scheduler": im["scheduler"], "denoise": 1.0}}
    wf["8"] = {"class_type": "VAEDecode", "inputs": {"samples": ["7", 0], "vae": vae}}
    wf["9"] = {"class_type": "SaveImage", "inputs": {"images": ["8", 0], "filename_prefix": prefix}}
    return wf


def image_to_image(t: dict, image_name: str, prompt: str, negative: str, strength: float,
                   seed: int | None, lora: dict | None = None, prefix: str = "kubro/remix") -> dict:
    im = t["image"]
    family = im.get("family", "sdxl")
    wf: dict = {}
    model, clip, vae = _model_and_clip(wf, im["checkpoint"], lora)
    pos, neg = _conditioning(wf, clip, prompt, negative, family, im.get("guidance", 3.5))
    mp = 1.0 if im["max_side"] <= 1024 else 1.6
    wf["10"] = {"class_type": "LoadImage", "inputs": {"image": image_name}}
    wf["11"] = {"class_type": "ImageScaleToTotalPixels",
                "inputs": {"image": ["10", 0], "upscale_method": "lanczos", "megapixels": mp}}
    wf["12"] = {"class_type": "VAEEncode", "inputs": {"pixels": ["11", 0], "vae": vae}}
    wf["7"] = {"class_type": "KSampler", "inputs": {
        "model": model, "positive": pos, "negative": neg, "latent_image": ["12", 0],
        "seed": _seed(seed), "steps": max(im["steps"], 8), "cfg": im["cfg"],
        "sampler_name": im["sampler"], "scheduler": im["scheduler"],
        "denoise": max(0.05, min(1.0, strength))}}
    wf["8"] = {"class_type": "VAEDecode", "inputs": {"samples": ["7", 0], "vae": vae}}
    wf["9"] = {"class_type": "SaveImage", "inputs": {"images": ["8", 0], "filename_prefix": prefix}}
    return wf


def inpaint(t: dict, image_with_alpha: str, prompt: str, negative: str, seed: int | None,
            prefix: str = "kubro/inpaint") -> dict:
    """The uploaded PNG's transparent pixels are the area to repaint (ComfyUI turns alpha into the mask)."""
    im = t["image"]
    wf: dict = {}
    wf["1"] = {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": t["inpaint_checkpoint"]}}
    wf["3"] = {"class_type": "CLIPTextEncode", "inputs": {"text": prompt, "clip": ["1", 1]}}
    wf["4"] = {"class_type": "CLIPTextEncode", "inputs": {"text": negative, "clip": ["1", 1]}}
    wf["10"] = {"class_type": "LoadImage", "inputs": {"image": image_with_alpha}}
    wf["12"] = {"class_type": "VAEEncodeForInpaint", "inputs": {
        "pixels": ["10", 0], "vae": ["1", 2], "mask": ["10", 1], "grow_mask_by": 8}}
    sdxl_like = im.get("family", "sdxl") != "flux"
    wf["7"] = {"class_type": "KSampler", "inputs": {
        "model": ["1", 0], "positive": ["3", 0], "negative": ["4", 0], "latent_image": ["12", 0],
        "seed": _seed(seed), "steps": im["steps"] if sdxl_like else 25,
        "cfg": im["cfg"] if sdxl_like else 5.0,
        "sampler_name": im["sampler"] if sdxl_like else "dpmpp_2m",
        "scheduler": im["scheduler"] if sdxl_like else "karras", "denoise": 1.0}}
    wf["8"] = {"class_type": "VAEDecode", "inputs": {"samples": ["7", 0], "vae": ["1", 2]}}
    wf["9"] = {"class_type": "SaveImage", "inputs": {"images": ["8", 0], "filename_prefix": prefix}}
    return wf


def upscale(t: dict, image_name: str, prefix: str = "kubro/upscale") -> dict:
    return {
        "1": {"class_type": "LoadImage", "inputs": {"image": image_name}},
        "2": {"class_type": "UpscaleModelLoader", "inputs": {"model_name": t["upscale_model"]}},
        "3": {"class_type": "ImageUpscaleWithModel", "inputs": {"upscale_model": ["2", 0], "image": ["1", 0]}},
        "4": {"class_type": "SaveImage", "inputs": {"images": ["3", 0], "filename_prefix": prefix}},
    }


def frames_for(seconds: float, fps: int) -> int:
    """Wan needs 4n+1 frames."""
    n = max(1, round(seconds * fps / 4))
    return n * 4 + 1


def video(t: dict, prompt: str, negative: str, seconds: float, seed: int | None,
          start_image: str | None = None, aspect: str = "9:16", prefix: str = "kubro/video") -> dict:
    v = t["video"]
    seconds = min(float(seconds), float(v["max_seconds"]))
    long_side, short_side = max(v["width"], v["height"]), min(v["width"], v["height"])
    w, h = (long_side, short_side) if aspect == "16:9" else (short_side, short_side) if aspect == "1:1" else (short_side, long_side)
    gguf = v.get("loader") == "gguf"
    wf: dict = {
        "1": {"class_type": "UnetLoaderGGUF", "inputs": {"unet_name": v["unet"]}} if gguf else
             {"class_type": "UNETLoader", "inputs": {"unet_name": v["unet"], "weight_dtype": "default"}},
        "2": {"class_type": "CLIPLoaderGGUF", "inputs": {"clip_name": v["clip"], "type": "wan"}} if gguf else
             {"class_type": "CLIPLoader", "inputs": {"clip_name": v["clip"], "type": "wan", "device": "default"}},
        "3": {"class_type": "VAELoader", "inputs": {"vae_name": v["vae"]}},
        "4": {"class_type": "ModelSamplingSD3", "inputs": {"model": ["1", 0], "shift": 8.0}},
        "5": {"class_type": "CLIPTextEncode", "inputs": {"text": prompt, "clip": ["2", 0]}},
        "6": {"class_type": "CLIPTextEncode", "inputs": {"text": negative, "clip": ["2", 0]}},
        "7": {"class_type": "Wan22ImageToVideoLatent", "inputs": {
            "vae": ["3", 0], "width": _snap(w, 32), "height": _snap(h, 32),
            "length": frames_for(seconds, v["fps"]), "batch_size": 1}},
        "8": {"class_type": "KSampler", "inputs": {
            "model": ["4", 0], "positive": ["5", 0], "negative": ["6", 0], "latent_image": ["7", 0],
            "seed": _seed(seed), "steps": v["steps"], "cfg": v["cfg"],
            "sampler_name": "uni_pc", "scheduler": "simple", "denoise": 1.0}},
        "10": {"class_type": "VAEDecode", "inputs": {"samples": ["8", 0], "vae": ["3", 0]}},
        "11": {"class_type": "CreateVideo", "inputs": {"images": ["10", 0], "fps": float(v["fps"])}},
        "12": {"class_type": "SaveVideo", "inputs": {
            "video": ["11", 0], "filename_prefix": prefix, "format": "auto", "codec": "auto"}},
    }
    if start_image:
        wf["9"] = {"class_type": "LoadImage", "inputs": {"image": start_image}}
        wf["7"]["inputs"]["start_image"] = ["9", 0]
    return wf
