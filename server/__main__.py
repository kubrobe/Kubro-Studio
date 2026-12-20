import argparse
import socket

import uvicorn


def lan_ips() -> list[str]:
    ips = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(info[4][0])
    except socket.gaierror:
        pass
    return sorted(ip for ip in ips if not ip.startswith("127."))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Kubro Studio")
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=7860)
    a = ap.parse_args()
    print("\n  Kubro Studio is running")
    print(f"  On this laptop:  http://localhost:{a.port}")
    for ip in lan_ips():
        label = "Tailscale" if ip.startswith("100.") else "Wi-Fi"
        print(f"  From your phone ({label}):  http://{ip}:{a.port}")
    print()
    uvicorn.run("server.app:app", host=a.host, port=a.port, log_level="warning")
