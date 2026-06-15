# Endpoint Health Monitor — Stability-Aware Scoring & Hysteresis Failover

A small but production-minded toolkit for monitoring a fleet of network
endpoints (servers, PoPs, CDN nodes, regional gateways — anything reachable
over the network), scoring their health, visualizing it in Grafana, and
automatically failing over to the best available endpoint **without flapping**.

This started as a home-lab project for monitoring multiple CDN PoPs and
auto-switching between them, but the core ideas generalize to any
multi-endpoint failover scenario: API gateways, DNS-based traffic steering,
read-replica selection, edge node selection, etc.

## Why this exists

Most simple "pick the best endpoint" scripts have two problems:

1. **They score on a single point-in-time measurement.** An endpoint that
   happens to be measured during a quiet moment looks perfect, even if it's
   wildly unstable the rest of the time.
2. **They flap.** If endpoint A and B are both "good enough" but trade the
   #1 spot every measurement cycle due to noise, a naive script will switch
   back and forth constantly — which is often worse than staying on a
   slightly-worse-but-stable endpoint.

This project solves both:

- **Stability-aware scoring**: in addition to the instantaneous
  latency/jitter/throughput measurement, the scorer pulls the standard
  deviation of recent history from InfluxDB and applies a penalty for
  volatile endpoints — even if their *current* reading looks great.
- **Hysteresis-based failover**: a candidate endpoint only triggers a
  switch if it beats the current endpoint's score by more than a
  configurable margin. Equal-ish endpoints don't cause churn.

## Architecture

```mermaid
flowchart LR
    subgraph Collection
        P[probe.py<br/>latency / jitter / throughput] -->|writes metrics| I[(InfluxDB)]
    end

    subgraph Visualization
        I --> G[Grafana dashboards]
    end

    subgraph Decisioning
        I -->|stddev over window| S[scoring.py<br/>instant score + stability penalty]
        S --> F[failover.py<br/>hysteresis logic]
        F -->|switch if margin exceeded| A[switch action<br/>your integration]
        F -->|notify| T[Telegram / Slack / etc.]
    end
```

## Components

| File | Purpose |
|---|---|
| `src/probe.py` | Measures latency (ICMP ping), jitter, and download throughput for each configured endpoint. |
| `src/influx_writer.py` | Writes probe results to InfluxDB (`endpoint_metrics` measurement). |
| `src/scoring.py` | Computes a 0–100 health score per endpoint: jitter penalty, throughput penalty, loss penalty, and a **stability penalty** based on historical `stddev()` of latency/throughput. |
| `src/failover.py` | Picks the best-scoring endpoint and decides whether to switch, applying a hysteresis margin to avoid flapping. |
| `grafana/dashboard.json` | Importable Grafana dashboard: latency, throughput, jitter, and stability panels per endpoint, using `v.timeRangeStart` / `v.timeRangeStop` so the time picker actually works (don't hardcode `range(-24h)`!). |
| `scripts/generate_demo_data.py` | Generates realistic synthetic data for 8 endpoints over the last 14 days and writes it to InfluxDB, so you can try the dashboard and scoring without any real infrastructure. |

## Quick start (demo mode)

1. **Spin up InfluxDB + Grafana** (e.g. via Docker):

   ```bash
   docker run -d -p 8086:8086 --name influxdb influxdb:2.7
   docker run -d -p 3000:3000 --name grafana grafana/grafana:11.0.0
   ```

2. **Create a bucket + token** in InfluxDB (via UI at `localhost:8086`),
   then copy `.env.example` to `.env` and fill in your values.

3. **Install dependencies**:

   ```bash
   pip install -r requirements.txt
   ```

4. **Generate demo data**:

   ```bash
   python3 scripts/generate_demo_data.py
   ```

5. **Import the dashboard**: in Grafana, go to
   Dashboards → New → Import, and upload `grafana/dashboard.json`.
   Select your InfluxDB datasource when prompted.

6. **Run the scorer**:

   ```bash
   python3 src/scoring.py
   ```

   You'll see a ranked table of endpoints, including a stability penalty
   derived from the synthetic data's historical volatility.

7. **Run the failover check**:

   ```bash
   python3 src/failover.py
   ```

   This shows whether a switch would happen, and — thanks to hysteresis —
   why it might *not*, even if another endpoint scores slightly higher.

## Using it for real

- Replace the endpoint list in `config.json` with your real targets
  (hostnames/IPs).
- `src/probe.py` runs `ping` and a simple HTTP download test against each
  endpoint — adapt the throughput probe to whatever your endpoints actually
  serve.
- Implement the `switch()` callback in `src/failover.py` with your real
  failover action (DNS update, load balancer config change, API call, etc.).
- Schedule `probe.py` + `influx_writer.py` via cron (e.g. every 30 min) and
  `failover.py` hourly.

## Configuration

All configuration is via environment variables — see `.env.example`:

```
INFLUX_URL=http://localhost:8086
INFLUX_TOKEN=...
INFLUX_ORG=homelab
INFLUX_BUCKET=endpoint_metrics

# Scoring
STABILITY_WINDOW=-6h

# Failover
HYSTERESIS=15
```

## License

MIT — do whatever you want with this.
