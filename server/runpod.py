"""Start, stop and check a RunPod pod so you only pay while you render."""
from __future__ import annotations

import httpx

API = "https://api.runpod.io/graphql"


async def _gql(api_key: str, query: str) -> dict:
    async with httpx.AsyncClient(timeout=20) as c:
        r = await c.post(API, params={"api_key": api_key}, json={"query": query})
        r.raise_for_status()
        data = r.json()
    if data.get("errors"):
        raise RuntimeError(data["errors"][0].get("message", "RunPod error"))
    return data["data"]


async def status(api_key: str, pod_id: str) -> dict:
    q = f'query {{ pod(input: {{podId: "{pod_id}"}}) {{ id name desiredStatus costPerHr machine {{ gpuDisplayName }} runtime {{ uptimeInSeconds }} }} }}'
    pod = (await _gql(api_key, q))["pod"]
    if not pod:
        raise RuntimeError("Pod not found. Check the pod ID in Settings.")
    return {
        "id": pod["id"], "name": pod["name"], "state": pod["desiredStatus"],
        "cost_per_hr": pod.get("costPerHr"),
        "gpu": (pod.get("machine") or {}).get("gpuDisplayName"),
        "uptime": (pod.get("runtime") or {}).get("uptimeInSeconds"),
        "comfy_url": f"https://{pod['id']}-8188.proxy.runpod.net",
    }


async def start(api_key: str, pod_id: str) -> dict:
    q = f'mutation {{ podResume(input: {{podId: "{pod_id}", gpuCount: 1}}) {{ id desiredStatus }} }}'
    return (await _gql(api_key, q))["podResume"]


async def stop(api_key: str, pod_id: str) -> dict:
    q = f'mutation {{ podStop(input: {{podId: "{pod_id}"}}) {{ id desiredStatus }} }}'
    return (await _gql(api_key, q))["podStop"]
