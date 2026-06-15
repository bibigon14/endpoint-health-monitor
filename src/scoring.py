#!/usr/bin/env python3
"""
scoring.py — compute a 0-100 health score per endpoint.

The score combines:
  - Jitter penalty       (instantaneous, from the latest probe)
  - Throughput penalty   (instantaneous)
  - Loss penalty         (instantaneous)
  - Stability penalty    (historical stddev of latency/throughput over
                           STABILITY_WINDOW, pulled from InfluxDB)

The stability penalty is the interesting part: an endpoint can look
perfect in a single measurement (low jitter, high throughput) while still
being wildly inconsistent over time. Penalizing on stddev catches that.

Usage:
    python3 scoring.py [config.json]

Prints a ranked table to stdout.
"""
import json
import os
import sys

from dotenv import load_dotenv
from influxdb_client import InfluxDBClient

# Reuse the probe so this can run standalone end-to-end
sys.path.insert(0, os.path.dirname(__file__))
from probe import probe_endpoint  # noqa: E402

load_dotenv()

INFLUX_URL = os.getenv("INFLUX_URL")
INFLUX_TOKEN = os.getenv("INFLUX_TOKEN")
INFLUX_ORG = os.getenv("INFLUX_ORG", "homelab")
INFLUX_BUCKET = os.getenv("INFLUX_BUCKET", "endpoint_metrics")
STABILITY_WINDOW = os.getenv("STABILITY_WINDOW", "-6h")

MEASUREMENT = "endpoint_metrics"


def get_stability_penalty(endpoint_id: str):
    """
    Returns (penalty, ping_stddev, download_stddev).

    Graceful fallback: if InfluxDB is unreachable or has no history yet,
    returns (0.0, None, None) rather than failing the whole run.
    """
    if not INFLUX_URL or not INFLUX_TOKEN:
        return 0.0, None, None

    try:
        client = InfluxDBClient(url=INFLUX_URL, token=INFLUX_TOKEN, org=INFLUX_ORG, timeout=5_000)
        query_api = client.query_api()

        flux = f'''
        ping_std = from(bucket: "{INFLUX_BUCKET}")
          |> range(start: {STABILITY_WINDOW})
          |> filter(fn: (r) => r._measurement == "{MEASUREMENT}")
          |> filter(fn: (r) => r._field == "ping")
          |> filter(fn: (r) => r.endpoint == "{endpoint_id}")
          |> stddev()
          |> set(key: "_field", value: "ping_stddev")

        dl_std = from(bucket: "{INFLUX_BUCKET}")
          |> range(start: {STABILITY_WINDOW})
          |> filter(fn: (r) => r._measurement == "{MEASUREMENT}")
          |> filter(fn: (r) => r._field == "download")
          |> filter(fn: (r) => r.endpoint == "{endpoint_id}")
          |> stddev()
          |> set(key: "_field", value: "dl_stddev")

        union(tables: [ping_std, dl_std])
        '''

        tables = query_api.query(flux, org=INFLUX_ORG)
        client.close()

        ping_stddev = None
        dl_stddev = None
        for table in tables:
            for record in table.records:
                if record.get_field() == "ping_stddev":
                    ping_stddev = record.get_value()
                elif record.get_field() == "dl_stddev":
                    dl_stddev = record.get_value()

        penalty = 0.0
        if dl_stddev is not None:
            if dl_stddev > 100:
                penalty += 30
            elif dl_stddev > 60:
                penalty += 15
            elif dl_stddev > 30:
                penalty += 5

        if ping_stddev is not None:
            if ping_stddev > 20:
                penalty += 15
            elif ping_stddev > 10:
                penalty += 5

        return penalty, ping_stddev, dl_stddev

    except Exception:
        return 0.0, None, None


def compute_score(probe: dict, stability_penalty: float = 0.0) -> float:
    """
    Score 0-100. Weighting:
      - Jitter (up to -60)     — dominant factor for real-time traffic
      - Throughput (up to -15) — minimum availability check
      - Loss (up to -25)       — sustained packet loss on the path
      - Stability (variable)   — historical volatility penalty
    """
    score = 100.0

    jitter = probe.get("jitter")
    if jitter is None:
        score -= 60
    elif jitter > 80:
        score -= 60
    elif jitter > 50:
        score -= 40
    elif jitter > 30:
        score -= 20
    elif jitter > 15:
        score -= 10
    elif jitter > 8:
        score -= 5

    download = probe.get("download") or 0
    if download == 0:
        score -= 15
    elif download < 10:
        score -= 15
    elif download < 25:
        score -= 10

    loss = probe.get("loss") or 0
    if loss > 30:
        score -= 25
    elif loss > 15:
        score -= 10

    score -= stability_penalty
    return max(0.0, min(100.0, score))


def status(score: float) -> str:
    if score >= 85:
        return "GOOD"
    if score >= 65:
        return "WARNING"
    return "CRITICAL"


def main():
    config_path = sys.argv[1] if len(sys.argv) > 1 else "config.json"
    with open(config_path) as f:
        config = json.load(f)

    results = []
    for ep in config["endpoints"]:
        probe = probe_endpoint(ep)
        penalty, ping_std, dl_std = get_stability_penalty(ep["id"])
        score = compute_score(probe, penalty)
        results.append({**probe, "score": score, "penalty": penalty,
                         "ping_stddev": ping_std, "dl_stddev": dl_std})

    ranked = sorted(results, key=lambda r: (-r["score"], r.get("jitter") or 999))

    print(f"{'#':<3} {'Endpoint':<28} {'Status':<20} {'DL Mb/s':<10} {'Jitter':<10} {'Stability'}")
    print("-" * 90)
    for i, r in enumerate(ranked, 1):
        dl = r.get("download")
        jitter = r.get("jitter")
        dl_s = f"{dl}" if dl is not None else "N/A"
        jitter_s = f"{jitter}ms" if jitter is not None else "N/A"
        stab = f"-{r['penalty']:.0f}" if r["penalty"] else "OK"
        label = f"{status(r['score'])} ({int(r['score'])})"
        print(f"{i:<3} {r['name']:<28} {label:<20} {dl_s:<10} {jitter_s:<10} {stab}")


if __name__ == "__main__":
    main()
