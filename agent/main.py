"""The agent worker: takes release checks from the NATS queue, one at a time."""

import asyncio
import json
import os

import nats
from nats.errors import TimeoutError as NoMessage
from nats.js.api import ConsumerConfig

from investigate import BRAIN, Investigation


async def keep_alive(message) -> None:
    """Tells NATS we are still working. If this stops, NATS delivers the check again."""
    while True:
        await message.in_progress()
        await asyncio.sleep(5)


finished: set[str] = set()  # releases the human has already decided
running: dict[str, asyncio.Task] = {}


async def release_finished(message) -> None:
    release_id = json.loads(message.data)["id"]
    finished.add(release_id)
    if release_id in running:
        running[release_id].cancel()


async def handle(js, message) -> None:
    release = json.loads(message.data)
    if release["id"] in finished:
        await message.ack()
        return

    async def report(event: dict) -> None:
        event |= {"release_id": release["id"], "run": release["run"]}
        print(json.dumps(event), flush=True)
        await js.publish("release.event", json.dumps(event).encode())

    heartbeat = asyncio.create_task(keep_alive(message))
    try:
        await report({"type": "started", "brain": BRAIN, "attempt": message.metadata.num_delivered})
        task = running[release["id"]] = asyncio.create_task(Investigation(release, report).run())
        decision, reason = await task
        await report({"type": "verdict", "decision": decision, "reason": reason})
        await message.ack()  # only now: if we crash before this line, the check is not lost
    except asyncio.CancelledError:
        print(f"{release['id']} is already decided, check stopped", flush=True)
        await message.ack()
    finally:
        running.pop(release["id"], None)
        heartbeat.cancel()


async def main() -> None:
    connection = await nats.connect(os.environ["NATS_URL"], max_reconnect_attempts=-1)
    js = connection.jetstream()
    await js.add_stream(name="RELEASES", subjects=["release.>"], max_age=24 * 3600)
    queue = await js.pull_subscribe(
        "release.requested", durable="agent", config=ConsumerConfig(ack_wait=15, max_deliver=3, max_ack_pending=1)
    )
    await js.subscribe("release.finished", ordered_consumer=True, cb=release_finished)
    print(f"agent ready ({BRAIN})", flush=True)
    while True:
        try:
            [message] = await queue.fetch(1, timeout=20)
        except NoMessage:
            continue
        await handle(js, message)


asyncio.run(main())
