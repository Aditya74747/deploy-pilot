"""The control service: web UI, release state, and the routing configuration for Traefik.

Only this service can change the traffic, and only when a human clicks a button.
"""

import asyncio
import json
import os
import socket
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

import nats
from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import FileResponse
from nats.errors import Error as NatsError
from nats.errors import TimeoutError as NoMessage
from pydantic import BaseModel

STATE_FILE = Path(os.environ.get("STATE_FILE", "/data/state.json"))
CANARY_PERCENT = int(os.environ.get("CANARY_PERCENT", "10"))
FIRST_VERSION = "v1.0"
# The release notes. The agent sees them too, like a tester would. They do not mention the bugs.
CANDIDATES = {
    "v2.0": "Carton packing: large orders are now packed in cartons of ten.",
    "v2.1": "Personal recommendations in the order list.",
    "v2.2": "New wording on the order page.",
}

state = {"stable": FIRST_VERSION, "release": None, "history": []}
queue = None  # NATS JetStream, set at startup


def save() -> None:
    temporary = STATE_FILE.with_suffix(".tmp")
    temporary.write_text(json.dumps(state))
    temporary.replace(STATE_FILE)  # atomic: a crash never leaves half a file


async def receive_events() -> None:
    """Takes the agent's reports from NATS. They only change what the UI shows, never the traffic."""
    events = await queue.pull_subscribe("release.event", durable="control")
    while True:
        try:
            messages = await events.fetch(10, timeout=20)
        except NoMessage:
            continue
        except NatsError as error:
            print(f"NATS: {error!r}", flush=True)
            await asyncio.sleep(2)
            continue
        for message in messages:
            event = json.loads(message.data)
            release = state["release"]
            # Ignore reports about a release that is already finished
            if release and (event["release_id"], event["run"]) == (release["id"], release["run"]):
                if event["type"] == "started":
                    release["events"], release["verdict"] = [], None
                if event["type"] == "verdict":
                    release["verdict"] = {"decision": event["decision"], "reason": event["reason"]}
                release["events"].append(event)
                save()
            await message.ack()


@asynccontextmanager
async def lifespan(_: FastAPI):
    global queue
    if STATE_FILE.exists():
        state.update(json.loads(STATE_FILE.read_text()))
    connection = await nats.connect(os.environ["NATS_URL"], max_reconnect_attempts=-1)
    queue = connection.jetstream()
    await queue.add_stream(name="RELEASES", subjects=["release.>"], max_age=24 * 3600)
    task = asyncio.create_task(receive_events())
    yield
    task.cancel()
    await connection.close()


app = FastAPI(title="DeployPilot control", lifespan=lifespan)


# --- Routing: Traefik asks for this every two seconds --------------------------------------------


async def traefik_service(version: str) -> dict:
    """One Traefik server per container. Docker's DNS is our service registry."""
    host = f"shop-{version.replace('.', '-')}"
    try:
        found = await asyncio.get_running_loop().getaddrinfo(host, 8000, family=socket.AF_INET, type=socket.SOCK_STREAM)
        addresses = sorted({address[4][0] for address in found})
    except socket.gaierror:
        addresses = [host]  # not running: the health check keeps it out
    return {
        "loadBalancer": {
            "servers": [{"url": f"http://{address}:8000"} for address in addresses],
            "healthCheck": {"path": "/health", "interval": "2s", "timeout": "1s"},
        }
    }


@app.get("/traefik")
async def traefik_config():
    weights = {state["stable"]: 100}
    if state["release"]:
        weights = {state["stable"]: 100 - CANARY_PERCENT, state["release"]["candidate"]: CANARY_PERCENT}
    services = {version.replace(".", "-"): await traefik_service(version) for version in weights}
    services["shop"] = {
        "weighted": {
            "services": [{"name": v.replace(".", "-"), "weight": weight} for v, weight in weights.items()],
            "healthCheck": {},  # if all instances of one version are down, the other one gets everything
        }
    }
    router = {"rule": "PathPrefix(`/`)", "entryPoints": ["web"], "service": "shop"}
    return {"http": {"routers": {"shop": router}, "services": services}}


# --- Web UI and API ------------------------------------------------------------------------------


@app.get("/")
def page():
    return FileResponse("index.html")


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/api/state")
async def get_state():
    return state | {"candidates": CANDIDATES, "canary_percent": CANARY_PERCENT}


async def from_our_page(x_deploypilot: str = Header()):
    """Other websites cannot send this header, so they cannot click our buttons (CSRF)."""


class NewRelease(BaseModel):
    candidate: str


class Decision(BaseModel):
    action: Literal["promote", "rollback", "check_again"]


async def request_check(release: dict) -> None:
    job = {key: release[key] for key in ("id", "run", "stable", "candidate", "notes", "started_at")}
    try:
        await queue.publish("release.requested", json.dumps(job).encode())
    except NatsError as error:
        raise HTTPException(503, "The message queue does not answer, try again") from error


async def tell_agent_finished(release: dict | None) -> None:
    """Lets the agent stop a check nobody needs any more. The decision counts even if this fails."""
    if release:
        try:
            await queue.publish("release.finished", json.dumps({"id": release["id"]}).encode())
        except NatsError as error:
            print(f"NATS: {error!r}", flush=True)


@app.post("/api/releases", dependencies=[Depends(from_our_page)])
async def start_release(new: NewRelease):
    if state["release"]:
        raise HTTPException(409, "Another release is running")
    if new.candidate not in CANDIDATES or new.candidate == state["stable"]:
        raise HTTPException(422, "Not a possible candidate")
    release = {
        "id": f"{new.candidate}-{int(time.time())}",
        "run": 1,
        "stable": state["stable"],
        "candidate": new.candidate,
        "notes": CANDIDATES[new.candidate],
        "started_at": time.time(),
        "events": [],
        "verdict": None,
    }
    state["release"] = release
    try:
        await request_check(release)
    except HTTPException:
        state["release"] = None
        raise
    save()
    return release


@app.post("/api/releases/{release_id}/decision", dependencies=[Depends(from_our_page)])
async def decide(release_id: str, decision: Decision):
    release = state["release"]
    if not release or release["id"] != release_id:
        raise HTTPException(409, "This release is not running any more")

    if decision.action == "check_again":
        release.update(run=release["run"] + 1, events=[], verdict=None)
        await request_check(release)
    else:
        advice = release["verdict"]["decision"] if release["verdict"] else "none yet"
        if decision.action == "promote":
            state["stable"] = release["candidate"]
        entry = {"time": time.time(), "candidate": release["candidate"], "action": decision.action, "advice": advice}
        state["history"].insert(0, entry)
        del state["history"][20:]
        state["release"] = None
        save()
        await tell_agent_finished(release)
    save()
    return await get_state()


@app.post("/api/reset", dependencies=[Depends(from_our_page)])
async def reset():
    """Back to the start of the demo."""
    release = state["release"]
    state.update(stable=FIRST_VERSION, release=None, history=[])
    save()
    await tell_agent_finished(release)
    return await get_state()
