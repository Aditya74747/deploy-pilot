# DeployPilot

**AI-assisted canary releases.** A new version of a shop first gets 10% of the customer traffic. An AI agent compares it with the old version and recommends promoting it or rolling it back. A human decides.

Why an agent? A new version can answer every request with "success" and still save wrong data. Error alerts do not see that. The agent looks at the saved data, forms a theory and tests it.

PVL project for Modern Distributed Systems, HFT Stuttgart, winter semester 2026/27.

![DeployPilot recommends a rollback](docs/screenshot.png)

## Run it

You need Docker with Compose. No API key is needed.

```bash
docker compose up -d --build
```

| Open | What |
|---|---|
| **http://localhost:3000** | **DeployPilot: start here** |
| http://localhost:8000 | The shop, through the load balancer |
| http://localhost:8080 | Traefik dashboard |
| http://localhost:9090 | Prometheus |

Stop it with `docker compose down` (add `-v` to delete the data too).

## Try it

1. Open http://localhost:3000 and click **Start v2.0**. It now gets 10% of the traffic.
2. Wait up to a minute. The agent finds that v2.0 saves wrong quantities, although there are no errors.
3. Unfold the steps under "What the agent did" to see the evidence.
4. Click **Approve: roll back to v1.0**.

| Version | What is wrong with it | Expected recommendation |
|---|---|---|
| v2.0 | Orders of 10 or more are saved wrong (12 becomes 1) | Roll back |
| v2.1 | About a third of the order list requests are slow | Roll back |
| v2.2 | Nothing | Promote |

**Break it:** what happens when a part fails?

| Try this | What you see |
|---|---|
| `docker compose stop agent`, start a release, then `docker compose start agent` | The check waits in the queue (up to 24 hours) until the agent is back |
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

Every service has its own folder with its own `Dockerfile`:

| Service | Task |
|---|---|
| [`shop`](shop/) | Order API and web page (FastAPI). Stateless, all versions share one database |
| [`control`](control/) | Web UI, release state, routing for Traefik. The only service that changes the traffic |
| [`agent`](agent/) | Investigates a release and recommends what to do |
| [`tools`](tools/) | What the agent may do: read metrics, read order statistics, place test orders |
| [`loadgen`](loadgen/) | Simulated customers |

## Open source technologies, and what they add

- **NATS JetStream** (CNCF): queue between control and agent. A check takes up to two minutes, so nobody should wait for it on an open connection. If the agent crashes, the check is delivered again, up to three attempts in total.
- **Prometheus** (CNCF): collects requests, errors and response times per version from Traefik.
- **Traefik**: load balancer. Splits the traffic 90/10 and only uses healthy instances.
- **PostgreSQL**: keeps the state, so shop instances can be added, killed and replaced.

## How the agent is kept safe

- **It only recommends.** It has no tool for changing traffic, and shares no Docker network with the control service.
- **Fixed rules check the AI.** It cannot recommend "promote" without enough data, or if a test order went wrong ([`agent/guard.py`](agent/guard.py)).
- **You see the evidence**, not only the AI's summary.

## Use an AI model

Without a model, the agent uses a fixed checklist; the web UI says which one is active. To use AI, copy `.env.example` to `.env`, adjust it, and run `docker compose up -d` again. It works with any OpenAI-compatible API with tool calling. Tested with `qwen3:8b` on Ollama.

## Limits

- The control service runs only once. If it is down, the shop keeps working, but nobody can start or decide a release.
- A rollback does not repair data that the new version has already saved. The `written_by` column in the database shows which orders to check.
- All shop versions come from one image and differ by environment variables, to keep the demo small.
- There is no login. Except for the shop, all ports are only open on your own machine.

## Tests

```bash
python -m unittest discover agent   # safety rules
python scripts/e2e.py               # all three releases on the running system, about 3 minutes
```

More background: [docs/HOW-IT-WORKS.md](docs/HOW-IT-WORKS.md)
