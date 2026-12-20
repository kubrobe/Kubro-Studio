# Kubro Studio

Your own Higgsfield-style studio. It runs open AI models on your laptop for drafts and on a rented GPU for finals, and you use it from your phone. No subscription.

- **Create**: text to image, image to image (remix), text or image to video
- **Edit**: upscale, cut out background, repaint part of an image
- **Cast**: save characters (photos + look + optional LoRA) and reuse them in every shot
- **Story**: paste a script, get one shot per scene, render them all, stitch one film

Under the hood: a small FastAPI server drives [ComfyUI](https://github.com/comfyanonymous/ComfyUI). Models are Wan 2.2 5B (video), DreamShaper XL Lightning (images, laptop) and FLUX.1-dev (images, rented GPU).

## What to expect

| | Laptop (RTX 3050 6 GB, 8 GB RAM) | Rented GPU (24 GB) |
|---|---|---|
| Image | ~30–90 s, 1024 px | ~15–30 s, FLUX quality |
| Video | 480p, 1–3 s, several minutes per clip | 704×1280, up to 5 s, ~1–3 min |
| Cost | free | only while the pod runs |

Laptop video is for drafts. The weak spot is 8 GB RAM: upgrading to 16 or 32 GB is the single best speed-up. Until then, set the Windows page file to "System managed" on your SSD.

## Setup (once, on the laptop)

1. Get the code: `git clone https://github.com/kubrobe/kubro-studio` (or download the ZIP).
2. In that folder, right-click → Open in Terminal, then run:
   ```powershell
   powershell -ExecutionPolicy Bypass -File scripts\setup_windows.ps1
   ```
   It installs Python, Git, ffmpeg, Tailscale, ComfyUI with GGUF support, the studio, and about 15 GB of models. You can stop and rerun it at any point, and it picks up where it stopped.
3. Open **Tailscale**, sign in. Install Tailscale on your phone with the same account.
4. Double-click **start.bat**. It prints a `http://100.x.x.x:7860` address.
5. Open that address on your phone → browser menu → **Add to Home screen**. It now opens like an app, anywhere you have internet, as long as the laptop is on.

Optional: Settings → PIN lock. Tailscale already keeps the studio private to your devices. Don't port-forward 7860 to the open internet.

## Rented GPU (for finals)

1. Make a [RunPod](https://www.runpod.io) account and add a little credit.
2. Deploy a pod from a **ComfyUI** template on a 24 GB card (RTX 4090, RTX A5000, L4 or similar), with a **network volume of about 60 GB** so models stay between sessions.
3. Open the pod's web terminal and run:
   ```bash
   curl -fsSL https://raw.githubusercontent.com/kubrobe/kubro-studio/main/cloud/runpod_setup.sh | bash
   ```
4. In Kubro Studio → Settings → **RunPod start and stop**, paste your RunPod API key and the pod ID.
5. Tap the pill at the top right → **Start**. When it's up, pick **Rented GPU** and render. **Stop** it when done.

Cost tips: you pay per hour while the pod runs, plus a small monthly fee for the volume. Draft on the laptop, batch your finals, then stop the pod. A story render of 10 shots is usually well under an hour.

## Consistent characters

- **Quick way:** in Cast, add a character with 3–6 photos and a short look description. Images use the description, and videos start from the first photo.
- **Strong way (LoRA):** train a LoRA from 15–25 photos on your rented GPU with [ai-toolkit](https://github.com/ostris/ai-toolkit) (SDXL or FLUX, 20–40 minutes on a 24 GB card). Put the `.safetensors` file in `ComfyUI/models/loras` (laptop and pod), then pick it in the character's "Trained look" section with its trigger word.

## Troubleshooting

- **"A model file is missing"**: the name in Settings → models doesn't match a file in ComfyUI. Rerun `get_models.py` or fix the name.
- **Out of memory on the laptop**: lower the seconds, use 9:16 at 480p, close Chrome tabs and games, keep `--lowvram --cache-none` in start.bat.
- **Phone can't connect**: both devices on Tailscale? Laptop awake (set Windows sleep to "Never" while plugged in)? Firewall rule for port 7860 created?
- **Cut out says rembg is missing**: `.venv\Scripts\pip install rembg[cpu]`.

## Project layout

```
server/        FastAPI app, ComfyUI client, workflows, job queue, RunPod control
web/           phone-first UI (plain HTML/CSS/JS, installable as an app)
scripts/       Windows setup and model downloader
cloud/         RunPod pod setup
tests/         fake ComfyUI for testing without a GPU
data/          your gallery, characters, stories, settings (not in git)
```

All model names, steps and sizes are editable in Settings, so you can swap in new open models (for example Wan 2.2 14B or LTX) without touching code.

### Testing without a GPU

```bash
python -m uvicorn tests.mock_comfy:app --port 8188   # fake ComfyUI
python -m server                                       # studio on :7860
```
