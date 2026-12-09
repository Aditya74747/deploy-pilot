# DeployPilot

**Safer software releases: a new version is tested on 10% of the traffic, an agent investigates it, and a human decides.**

PVL project for Modern Distributed Systems, HFT Stuttgart, winter semester 2026/27.

**Team:** Aditya Ghatage, Ayesha Siddikha Shaikh, Harsha Vardhan Jammigumpula, Pranav Dhummansure

## What it does

A new version of a small online shop can answer every request with "success" and still save wrong data. Normal error alerts do not see that.

DeployPilot releases a new version step by step (a *canary release*):

1. The new version gets 10% of the customer traffic, the old one keeps 90%.
2. An agent compares both versions: errors, speed and the orders they really saved. It also places test orders.
3. The agent recommends promoting the new version or rolling it back.
4. A human decides. Only then does the traffic change.

![DeployPilot recommends a rollback](docs/screenshot.png)

## Run it

You need Docker with Compose, or a GitHub Codespace on this repository. You do not need an API key.

```bash
git clone https://github.com/Aditya74747/deploy-pilot.git
cd deploy-pilot
docker compose up -d
```

This downloads the published images. To build them yourself, add `--build`.

| Port | Open | What |
|---|---|---|
| **3000** | **http://localhost:3000** | **DeployPilot: start here** |
| 8000 | http://localhost:8000 | The shop, through the load balancer |
| 8080 | http://localhost:8080 | Traefik dashboard |
| 9090 | http://localhost:9090 | Prometheus |

In a Codespace, open the ports from the **Ports** tab. To stop everything, run `docker compose down` (add `-v` to delete the data too).

## Try it

1. Open http://localhost:3000 and click **Start v2.0**.
2. Wait about a minute. The agent finds that v2.0 saves wrong quantities, although no request fails.
3. Unfold the steps under "What the agent did" to see the evidence.
4. Click **Approve: roll back to v1.0**.

| Version | What is wrong with it | Expected recommendation |
|---|---|---|
| v2.0 | Orders of 10 or more are saved wrong (12 becomes 1) | Roll back |
| v2.1 | About a third of the order list requests are slow | Roll back |
| v2.2 | Nothing | Promote |

### Break it

| Try this | What you see |
|---|---|
| `docker compose stop agent`, start a release, then `docker compose start agent` | The check waits in the queue until the agent is back |
| `docker compose kill agent` during a check, then `docker compose start agent` | NATS delivers the check again ("attempt 2") |
| `docker compose stop control` | Customers notice nothing, Traefik keeps its last routing |
| `docker compose kill shop-v2-0` while it gets traffic | One or two errors, then v1.0 takes over |

## Architecture

```mermaid
flowchart LR
    customers([loadgen<br/>simulated customers]) --> proxy[proxy<br/>Traefik]
    proxy -- 90% --> v1[shop v1.0<br/>2 instances]
    proxy -- 10% --> v2[shop v2.x]
    v1 --> db[(PostgreSQL)]
    v2 --> db
    prometheus[Prometheus] -. collects metrics .-> proxy

    human([human]) -- decides --> control[control<br/>web UI + routing]
    proxy -. asks for routing .-> control
    control <-- "checks / reports" --> nats[[NATS queue]]
    nats <--> agent[agent]
    agent --> tools[tools<br/>read and test only]
    agent -.-> llm([AI model<br/>optional])
    tools --> prometheus
    tools --> v1
    tools --> v2
```

Our five services are written in Python. Each has its own folder, `Dockerfile` and container:

| Service | Task | Talks to |
|---|---|---|
| [`shop`](shop/) | Order API and web page, stateless | PostgreSQL |
| [`control`](control/) | Web UI and release state. The only service that changes the traffic | NATS. Traefik asks it for the routing over HTTP |
| [`agent`](agent/) | Investigates a release and recommends what to do | NATS, `tools` over HTTP, optionally an AI model |
| [`tools`](tools/) | What the agent may do: read metrics and order statistics, place test orders | Prometheus and `shop` over HTTP |
| [`loadgen`](loadgen/) | Simulates customers | Traefik over HTTP |

### Open source technologies, and what they add

| Technology | What it adds |
|---|---|
| **NATS JetStream** (CNCF) | Asynchronous communication. A check can take minutes, so `control` does not wait for it. If the agent crashes, the check is delivered again, up to three attempts in total |
| **Prometheus** (CNCF) | Observability: requests, errors and response times of each version |
| **Traefik** | Load balancing: splits the traffic 90/10 and only uses healthy instances |
| **PostgreSQL** | Keeps the state outside the shop, so instances can be added, killed and replaced |

## The agent

By default, the agent follows a **fixed checklist**, so the demo runs without an API key. With an **AI model**, the model chooses the next check itself. The web UI shows which one is active.

To use a model, copy `.env.example` to `.env`, adjust it, and run `docker compose up -d` again. Any OpenAI-compatible API with tool calling should work. Tested with `qwen3:8b` on Ollama.

How it is kept safe:

- **It only recommends.** It has no tool for changing traffic, and shares no Docker network with `control`.
- **Fixed rules check the AI.** It cannot recommend "promote" without enough data, or if a test order went wrong ([`agent/guard.py`](agent/guard.py)).
- **You see the evidence**, not only the recommendation.

## Limits

- `control` runs only once. If it is down, the shop keeps working, but nobody can start or decide a release.
- A rollback does not repair data that the new version has already saved. The `written_by` column in the database shows which orders to check.
- All shop versions come from one image and differ by environment variables, to keep the demo small.
- There is no login. On your own machine, all ports except the shop's are only open locally.

## Tests

```bash
python -m unittest discover agent   # safety rules
python scripts/e2e.py               # all three releases on the running system, about 3 minutes, resets the demo
```

More background, including the twelve factors and CAP: [docs/HOW-IT-WORKS.md](docs/HOW-IT-WORKS.md)

## Notice: use of AI tools

AI tools, mainly Claude Code by Anthropic, were used to create this project, including its code, tests and documentation.
