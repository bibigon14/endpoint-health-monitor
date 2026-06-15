#!/usr/bin/env python3
"""
probe.py — generic endpoint health probe.

For each endpoint defined in config.json, measures:
  - latency (ms)      via ICMP ping
  - jitter (ms)       via ICMP ping (mdev/stddev of round-trip times)
  - throughput (Mb/s) via a simple timed HTTP download
  - loss (%)          via ICMP ping packet loss

Usage:
    python3 probe.py [config.json]

Prints one JSON object per endpoint to stdout (one line each), suitable
for piping into influx_writer.py or jq.
"""
import json
import re
import subprocess
import sys
import time
import urllib.request


def ping(host: str, count: int = 10, timeout: int = 5):
    """Run system ping and parse avg latency, jitter (mdev), and loss%."""
    try:
        out = subprocess.run(
            ["ping", "-c", str(count), "-W", str(timeout), host],
            capture_output=True, text=True, timeout=timeout * count + 5,
        ).stdout
    except Exception:
        return None, None, None

    loss_match = re.search(r"(\d+(?:\.\d+)?)% packet loss", out)
    loss = float(loss_match.group(1)) if loss_match else 100.0

    # Linux: "rtt min/avg/max/mdev = 1.2/3.4/5.6/0.7 ms"
    # macOS:  "round-trip min/avg/max/stddev = 1.2/3.4/5.6/0.7 ms"
    rtt_match = re.search(
        r"(?:rtt|round-trip)\s+min/avg/max/(?:mdev|stddev)\s*=\s*"
        r"([\d.]+)/([\d.]+)/([\d.]+)/([\d.]+)",
        out,
    )
    if not rtt_match:
        return None, None, loss

    avg = float(rtt_match.group(2))
    jitter = float(rtt_match.group(4))
    return avg, jitter, loss


def measure_throughput(url: str, duration: float = 5.0):
    """Download from `url` for up to `duration` seconds, return Mb/s."""
    if not url:
        return None
    try:
        start = time.monotonic()
        total_bytes = 0
        req = urllib.request.Request(url, headers={"User-Agent": "endpoint-health-monitor/1.0"})
        with urllib.request.urlopen(req, timeout=duration + 5) as resp:
            while True:
                chunk = resp.read(64 * 1024)
                if not chunk:
                    break
                total_bytes += len(chunk)
                if time.monotonic() - start >= duration:
                    break
        elapsed = max(time.monotonic() - start, 0.001)
        mbps = (total_bytes * 8 / 1_000_000) / elapsed
        return round(mbps, 1)
    except Exception:
        return None


def probe_endpoint(ep: dict) -> dict:
    avg_ping, jitter, loss = ping(ep["host"])
    download = measure_throughput(ep.get("url"))
    return {
        "id": ep["id"],
        "name": ep["name"],
        "ping": avg_ping,
        "jitter": jitter,
        "loss": loss,
        "download": download,
    }


def main():
    config_path = sys.argv[1] if len(sys.argv) > 1 else "config.json"
    with open(config_path) as f:
        config = json.load(f)

    for ep in config["endpoints"]:
        result = probe_endpoint(ep)
        print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
