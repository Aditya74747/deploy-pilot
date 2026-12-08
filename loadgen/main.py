"""Simulated customers: places and lists orders through the proxy, all the time."""

import asyncio
import os
import random

import httpx

SHOP_URL = os.environ["SHOP_URL"]
REQUESTS_PER_SECOND = float(os.environ.get("REQUESTS_PER_SECOND", "20"))
CUSTOMERS = 8
ITEMS = ["apples", "bananas", "bread", "cheese", "coffee", "milk", "pasta", "tea"]


async def customer(client: httpx.AsyncClient) -> None:
    while True:
        try:
            if random.random() < 0.5:
                order = {"item": random.choice(ITEMS), "quantity": random.randint(1, 24)}
                await client.post("/orders", json=order)
            else:
                await client.get("/orders")
        except httpx.HTTPError as error:
            # The network is not reliable: report it, wait a moment, go on
            print(f"request failed: {error!r}", flush=True)
            await asyncio.sleep(1)
        await asyncio.sleep(random.uniform(0.5, 1.5) * CUSTOMERS / REQUESTS_PER_SECOND)


async def main() -> None:
    async with httpx.AsyncClient(base_url=SHOP_URL, timeout=5) as client:
        await asyncio.gather(*(customer(client) for _ in range(CUSTOMERS)))


asyncio.run(main())
