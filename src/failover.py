#!/usr/bin/env python3
"""
failover.py — decide whether to fail over to a different endpoint,
using a hysteresis margin to prevent flapping.

The core idea:

    Don't switch just because another endpoint scores *slightly* higher.
    Only switch if the candidate beats the current endpoint by more than
    HYSTERESIS points.

This avoids the classic failure mode where two roughly-equal endpoints
trade the #1 spot every cycle due to measurement noise, causing constant
(and disruptive) switching.

Usage:
    python3 failover.py [config.json]
"""
import json
import os
import sys

from dotenv import load_dotenv

sys.path.insert(0, os.path.dirname(__file__))
from probe import probe_endpoint  # noqa: E402
from scoring import compute_score, get_stability_penalty  # noqa: E402

load_dotenv()

HYSTERESIS = float(os.getenv("HYSTERESIS", "15"))
STATE_FILE = os.getenv("STATE_FILE", ".current_endpoint")


def get_current() -> str:
    try:
        return open(STATE_FILE).read().strip()
    except FileNotFoundError:
        return None


def save_current(endpoint_id: str):
    with open(STATE_FILE, "w") as f:
        f.write(endpoint_id)


def switch(endpoint_id: str, name: str):
    """
    Placeholder for your real failover action.

    Examples of what this could do in a real deployment:
      - update a DNS record (Route53 / Cloudflare API)
      - update a load balancer's active backend
      - call a provider API to change a session/server selection
      - flip a feature flag / config value read by other services
    """
    print(f"[switch] would switch to {endpoint_id} ({name}) — implement me")


def decide(config_path: str = "config.json"):
    with open(config_path) as f:
        config = json.load(f)

    scored = []
    for ep in config["endpoints"]:
        probe = probe_endpoint(ep)
        penalty, _, _ = get_stability_penalty(ep["id"])
        score = compute_score(probe, penalty)
        scored.append({"id": ep["id"], "name": ep["name"], "score": score})

    best = max(scored, key=lambda r: r["score"])
    current_id = get_current()
    current = next((r for r in scored if r["id"] == current_id), None)

    if current is None:
        print(f"No current endpoint recorded — initializing to best: "
              f"{best['id']} ({best['score']:.0f})")
        save_current(best["id"])
        switch(best["id"], best["name"])
        return

    if current["id"] == best["id"]:
        print(f"Already on best endpoint {best['id']} ({best['score']:.0f}) "
              f"— no change")
        return

    diff = best["score"] - current["score"]
    if diff <= HYSTERESIS:
        print(f"{best['id']} ({best['score']:.0f}) beats {current['id']} "
              f"({current['score']:.0f}) by only {diff:.0f} <= "
              f"HYSTERESIS({HYSTERESIS:.0f}) — staying on {current['id']}")
        return

    print(f"{best['id']} ({best['score']:.0f}) beats {current['id']} "
          f"({current['score']:.0f}) by {diff:.0f} > "
          f"HYSTERESIS({HYSTERESIS:.0f}) — switching")
    save_current(best["id"])
    switch(best["id"], best["name"])


if __name__ == "__main__":
    config_path = sys.argv[1] if len(sys.argv) > 1 else "config.json"
    decide(config_path)
