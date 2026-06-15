#!/usr/bin/env python3
"""
influx_writer.py — write probe results to InfluxDB.

Reads JSON lines (as produced by probe.py) from stdin and writes them to
the `endpoint_metrics` measurement, tagged by endpoint id and name.

Usage:
    python3 probe.py config.json | python3 influx_writer.py
"""
import json
import os
import sys

from dotenv import load_dotenv
from influxdb_client import InfluxDBClient, Point
from influxdb_client.client.write_api import SYNCHRONOUS

load_dotenv()

INFLUX_URL = os.getenv("INFLUX_URL", "http://localhost:8086")
INFLUX_TOKEN = os.getenv("INFLUX_TOKEN")
INFLUX_ORG = os.getenv("INFLUX_ORG", "homelab")
INFLUX_BUCKET = os.getenv("INFLUX_BUCKET", "endpoint_metrics")

MEASUREMENT = "endpoint_metrics"


def main():
    client = InfluxDBClient(url=INFLUX_URL, token=INFLUX_TOKEN, org=INFLUX_ORG)
    write_api = client.write_api(write_options=SYNCHRONOUS)

    points = []
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        data = json.loads(line)

        point = Point(MEASUREMENT).tag("endpoint", data["id"]).tag("name", data["name"])
        for field in ("ping", "jitter", "loss", "download"):
            value = data.get(field)
            if value is not None:
                point = point.field(field, float(value))
        points.append(point)

    if points:
        write_api.write(bucket=INFLUX_BUCKET, record=points)
        print(f"Wrote {len(points)} points to {INFLUX_BUCKET}")
    else:
        print("No points to write")

    client.close()


if __name__ == "__main__":
    main()
