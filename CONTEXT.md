# Project Context

Background for anyone, human or AI assistant, who continues this project. Usage is in [README.md](README.md), the concepts are in [docs/HOW-IT-WORKS.md](docs/HOW-IT-WORKS.md).

## What and why

DeployPilot is a PVL (Prüfungsvorleistung, required for admission to the exam) for Modern Distributed Systems, HFT Stuttgart, winter semester 2026/27. A new shop version gets 10% of the traffic, an agent investigates it, and a human promotes it or rolls it back.

The focus is the **system architecture**, not the business logic. The exam asks about the PVL, so the code must stay small enough to explain line by line.

## Course requirements

Based on last year's. This semester's description and the submission date were not published as of 2026-12-08: check the course repository.

- Several services in their own containers, talking over a network
- One Dockerfile per service, **one** Compose file, started with one command
- At least one open source/CNCF technology, and what it adds
- Short English README: what it does, how to run it, which ports
- Recommended: images in a registry, no `latest` tags, an architecture sketch
- No student ID in the repository

## Status (2026-12-08)

Done and tested on Windows with Docker Desktop:
- All services, web UI, unit tests, end-to-end test
- Checklist mode, and AI mode with `qwen3:8b` on Ollama: both judged v2.0, v2.1 and v2.2 correctly
- Failures: agent stopped or killed, control stopped, candidate killed, database and NATS restarted

Open:
- [ ] Enter topic and team in the Moodle spreadsheet
- [ ] Push to a Git repository the lecturer can access
- [ ] Push tag `v1.0.0` to publish the images, then make the packages public. The workflow has never run
- [ ] Test in a fresh GitHub Codespace
- [ ] If the GitHub owner is not `aditya74747`: change `IMAGE_PREFIX` in `compose.yaml`

## Where things are

| To change | Look in |
|---|---|
| Shop versions and their bugs | `compose.yaml` (`SHOP_VERSION`, `SHOP_BUG`), `shop/main.py` |
| Release notes, routing, approval | `control/main.py` |
| Web UI | `control/index.html` (plain JavaScript, no build step) |
| AI prompt, tool list, checklist | `agent/investigate.py` |
| Safety rules and limits | `agent/guard.py` |
| What the tools do | `tools/main.py` |

To **add a shop version**: a service in `compose.yaml`, `VERSIONS` of `tools` in `compose.yaml`, and `CANDIDATES` in `control/main.py`. Names must match: version `v2.3` is Compose service `shop-v2-3`.

NATS subjects, all in the stream `RELEASES`: `release.requested` (control → agent), `release.event` (agent → control), `release.finished` (control → agent, stops a check nobody needs).

## Rules to keep

1. **The agent only recommends.** Only `control` changes traffic, and only after a human decision.
2. **`agent` and `control` share no Docker network.** They meet only through NATS, which is in both networks. They once shared a "queue" network, and the agent could reach `control` directly.
3. **`guard.py` stays plain code.** It must not depend on the AI. Rollback is always allowed.
4. **It runs without an API key.** The UI must say honestly whether AI or the checklist is active.
5. **The agent must not learn the bugs in advance.** Nothing about them in the prompt, release notes or tool descriptions.
6. **Pin versions**, and never commit `.env`.

## Decisions

| Decision | Reason |
|---|---|
| Traefik gets its routing from `control` over HTTP | No access to the Docker socket needed |
| NATS instead of HTTP between control and agent | Checks take minutes and must survive a crash |
| Plain HTTP tools instead of MCP | Less code, easier to explain |
| OpenAI-compatible API through `httpx`, no SDK | Works with Ollama and most providers |
| One shop image, versions by environment variable | Keeps the demo small |
| One `control` instance with a state file | Simple. Known limit, listed in the README |

## Check your changes

```bash
python -m unittest discover agent    # fast, needs no Docker
docker compose up -d --build
python scripts/e2e.py                # about 3 minutes, without .env (checklist mode), resets the demo
```

Logs: `docker compose logs -f agent control`

## Known pitfalls

- **Ports** 3000, 8000, 8080 and 9090 must be free.
- **`db/init.sql` runs only on an empty volume.** After changing it: `docker compose down -v` (deletes all orders).
- **Ollama on a small GPU is slow**, and its first request can fail while the model loads. The agent tries once more.
- **On Docker Desktop, containers can reach ports on the host** through `host.docker.internal`, including `control` on 3000. The AI has no tool for that, but network isolation alone does not prevent it.
