# How It Works

## One release, step by step

1. A human clicks **Start v2.0**. `control` stores the release and puts a message on `release.requested` in NATS.
2. Traefik asks `control` for its routing every two seconds. It now gets: v1.0 weight 90, v2.0 weight 10.
3. `agent` takes the message from the queue and starts to investigate. While it works, it tells NATS every five seconds that it is alive.
4. With each step, it calls `tools` over HTTP:
   - `compare_metrics` asks Prometheus for requests, errors and response times.
   - `compare_orders` asks the shop what was really saved.
   - `place_test_orders` orders something on both versions, reads it back, compares and deletes it.
5. Each step and the recommendation go back over NATS on `release.event`. `control` shows them.
6. The agent acknowledges the message only at the end. If it crashes before that, NATS delivers it again, up to three attempts in total. After that, the human decides without a recommendation.
7. The human decides. `control` changes the weights, and Traefik picks them up within two seconds.

## Questions you should be able to answer

**Why NATS and not a plain HTTP call?**
A check takes a minute or two. With HTTP, `control` would have to wait, and if the agent crashed, the request would be lost. With a queue, the check is delivered again (up to three attempts), and the two do not have to run at the same time.

**Can a check run twice?**
Yes. If the agent crashes before it acknowledges the message, NATS delivers it again. That is fine here: a check only reads and cleans up its test orders, so running it again does no harm.

**Why can the shop be scaled?**
It keeps no state, all orders are in PostgreSQL. `docker compose up -d --no-recreate --scale shop-v1-0=3` adds an instance, and `control` finds it through Docker's DNS. That is service discovery.

**Why does `control` list one address per instance, not just the name `shop-v1-0`?**
Name resolution is no load balancing. With the separate addresses, Traefik distributes the requests itself and checks the health of each instance.

**What about CAP?**
CAP is about a network *partition*: parts of the system cannot reach each other. Then a system must choose between consistency and availability. If a shop instance cannot reach the database, it returns errors instead of old data, and Traefik stops sending it requests. So the shop chooses consistency (CP). Without a partition, there is nothing to choose.

**Where is the single point of failure?**
PostgreSQL, Traefik and, for releases only, `control`.

**Why is this an agent and not just a script?**
With a model, the AI chooses the next step from what it has seen: it notices unusual quantities, suspects large orders and picks test quantities. A fixed checklist only finds what its author thought of. Without a model configured, DeployPilot *is* just a checklist, and says so.

**What if the AI is wrong?**
If it wrongly says "promote", the fixed rules in `guard.py` block it when the numbers are bad. If it wrongly says "roll back", you lose a release, but no data. In both cases a human decides.

**What if the AI model is down?**
The agent tries once more, then recommends "hold" and says why. The buttons work without the agent.

## The twelve factors

| Factor | Here |
|---|---|
| I. Codebase | One Git repository for all services (strictly, one per app) |
| II. Dependencies | `requirements.txt` per service, direct dependencies pinned |
| III. Config | Environment variables in `compose.yaml`, secrets in `.env`, which is not in Git |
| IV. Backing services | PostgreSQL and NATS are reached through URLs from the environment |
| V. Build, release, run | The image is the build, image + environment the release, the container the run |
| VI. Processes | `shop`, `tools`, `agent` and `loadgen` keep no lasting state. `control` breaks this: it has a state file |
| VII. Port binding | The web services bring their own web server (uvicorn) |
| VIII. Concurrency | More shop instances with `--scale` |
| IX. Disposability | Quick start, and the check of a killed agent is delivered again (up to three attempts) |
| X. Dev/prod parity | PostgreSQL everywhere, no different test database |
| XI. Logs | Everything goes to standard output: `docker compose logs -f agent` |
| XII. Admin processes | Little needed. `db/init.sql` creates the table once |
