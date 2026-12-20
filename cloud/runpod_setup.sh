#!/usr/bin/env bash
# Run once inside a RunPod pod built from a ComfyUI template (ComfyUI in /workspace/ComfyUI, port 8188).
# Lives on the pod's volume, so models survive stop/start.
set -e
COMFY=${COMFY:-/workspace/ComfyUI}
cd "$COMFY"
[ -d custom_nodes/ComfyUI-GGUF ] || git clone --depth 1 https://github.com/city96/ComfyUI-GGUF custom_nodes/ComfyUI-GGUF
pip install -q -r custom_nodes/ComfyUI-GGUF/requirements.txt
curl -fsSL https://raw.githubusercontent.com/kubrobe/kubro-studio/main/scripts/get_models.py -o /tmp/get_models.py
python /tmp/get_models.py --comfy "$COMFY" --profile cloud
echo "Done. Restart ComfyUI from the RunPod page, then paste https://<pod-id>-8188.proxy.runpod.net into Kubro Studio > Settings."
