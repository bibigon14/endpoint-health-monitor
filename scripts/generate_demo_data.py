#!/usr/bin/env python3
"""
generate_demo_data.py — generate 14 days of realistic synthetic metrics
for 8 endpoints and write them to InfluxDB, so the Grafana dashboard and
scoring/failover scripts have something to chew on without any real
infrastructure.

Endpoint ep-05 is deliberately modeled as "looks great right now, but
wildly inconsistent over time" — high-variance download throughput with
an otherwise excellent jitter — to demonstrate why the stability penalty
in scoring.py matters.

Usage:
    python3 scripts/generate_demo_data.py
"""
import os
import random
from datetime import datetime, timedelta, timezone

from dotenv import load_dotenv
from influxdb_client import InfluxDBClient, Point
from influxdb_client.client.write_api import SYNCHRONOUS

load_dotenv()

INFLUX_URL = os.getenv("INFLUX_URL", "http://localhost:8086")
INFLUX_TOKEN = os.getenv("INFLUX_TOKEN")
INFLUX_ORG = os.getenv("INFLUX_ORG", "homelab")
INFLUX_BUCKET = os.getenv("INFLUX_BUCKET", "endpoint_metrics")

MEASUREMENT = "endpoint_metrics"

# id, name, baseline ping (ms), baseline jitter (ms), baseline download (Mb/s),
# download volatility (stddev), ping volatility (stddev)
ENDPOINTS = [
    ("ep-01", "Endpoint A (eu-central)",   150, 3.0, 240,  90, 4),
    ("ep-02", "Endpoint B (eu-east)",      165, 2.5, 230,  30, 3),
    ("ep-03", "Endpoint C (eu-west)",      164, 3.0, 225,  40, 3),
    ("ep-04", "Endpoint D (eu-south)",     146, 4.0, 235,  60, 6),
    # The "trap": excellent instantaneous numbers, terrible stability
    ("ep-05", "Endpoint E (us-east)",       65, 0.5, 280, 130, 5),
    ("ep-06", "Endpoint F (eastern-eu)",   188, 4.5, 225,  40, 4),
    ("ep-07", "Endpoint G (uk)",           144, 4.0, 225,  35, 3),
    ("ep-08", "Endpoint H (eu-central-2)", 155, 3.0, 230,  70, 3),
]

DAYS = 14
INTERVAL_MINUTES = 30


def generate_points():
    points = []
    now = datetime.now(timezone.utc)
    start = now - timedelta(days=DAYS)
    total_steps = int(DAYS * 24 * 60 / INTERVAL_MINUTES)

    for ep_id, name, base_ping, base_jitter, base_dl, dl_std, ping_std in ENDPOINTS:
        for step in range(total_steps):
            ts = start + timedelta(minutes=step * INTERVAL_MINUTES)

            ping = max(1, random.gauss(base_ping, ping_std))
            jitter = max(0.1, random.gauss(base_jitter, base_jitter * 0.3))
            download = max(0, random.gauss(base_dl, dl_std))

            # Occasionally simulate a sharper dip for the volatile endpoint
            if ep_id == "ep-05" and random.random() < 0.05:
                download = max(0, download * random.uniform(0.05, 0.3))

            loss = 0.0
            if random.random() < 0.01:
                loss = random.uniform(5, 30)

            point = (
                Point(MEASUREMENT)
                .tag("endpoint", ep_id)
                .tag("name", name)
                .field("ping", round(ping, 1))
                .field("jitter", round(jitter, 2))
                .field("download", round(download, 1))
                .field("loss", round(loss, 1))
                .time(ts)
            )
            points.append(point)

    return points


def main():
    if not INFLUX_TOKEN:
        raise SystemExit("INFLUX_TOKEN not set — copy .env.example to .env and fill it in")

    client = InfluxDBClient(url=INFLUX_URL, token=INFLUX_TOKEN, org=INFLUX_ORG)
    write_api = client.write_api(write_options=SYNCHRONOUS)

    points = generate_points()
    print(f"Generated {len(points)} points across {len(ENDPOINTS)} endpoints "
          f"over {DAYS} days")

    # Write in batches
    batch_size = 5000
    for i in range(0, len(points), batch_size):
        batch = points[i:i + batch_size]
        write_api.write(bucket=INFLUX_BUCKET, record=batch)
        print(f"  wrote {i + len(batch)}/{len(points)}")

    client.close()
    print("Done. Open Grafana and import grafana/dashboard.json to view.")


if __name__ == "__main__":
    main()
