"""The agent's tools. None of them can change the traffic: they only observe and test."""

import math
import os
import time
from typing import Annotated

import httpx
from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

PROMETHEUS_URL = os.environ["PROMETHEUS_URL"]
VERSIONS = os.environ["VERSIONS"].split(",")

app = FastAPI(title="DeployPilot tools")


@app.exception_handler(httpx.HTTPError)
async def downstream_failed(_, error: httpx.HTTPError):
    return JSONResponse({"detail": f"A service did not answer: {error!r}"}, status_code=502)


def check_version(version: str) -> str:
    """Only known versions, so nobody can make this service call other addresses."""
    if version not in VERSIONS:
        raise HTTPException(422, f"Unknown version, choose one of {VERSIONS}")
    return version


def shop_url(version: str) -> str:
    return f"http://shop-{version.replace('.', '-')}:8000"  # v2.0 -> Compose service shop-v2-0


def versions(stable: str, candidate: str) -> tuple[str, str]:
    return check_version(stable), check_version(candidate)


Versions = Annotated[tuple[str, str], Depends(versions)]


@app.get("/health")
async def health():
    return {"status": "ok"}


async def prometheus(client: httpx.AsyncClient, query: str) -> float | None:
    response = await client.get(f"{PROMETHEUS_URL}/api/v1/query", params={"query": query})
    response.raise_for_status()
    result = response.json()["data"]["result"]
    value = float(result[0]["value"][1]) if result else math.nan
    return None if math.isnan(value) else value


@app.get("/metrics")
async def metrics(pair: Versions, since: float):
    """Requests, errors and response time of both versions, as measured by Traefik."""
    seconds = max(20, int(time.time() - since))
    result = {}
    async with httpx.AsyncClient(timeout=5) as client:
        for version in pair:
            service = f'service="{version.replace(".", "-")}@http"'
            total = await prometheus(client, f"sum(increase(traefik_service_requests_total{{{service}}}[{seconds}s]))")
            errors = await prometheus(
                client, f'sum(increase(traefik_service_requests_total{{{service},code=~"5.."}}[{seconds}s]))'
            )
            p95 = await prometheus(
                client,
                "histogram_quantile(0.95, sum by (le) "
                f"(increase(traefik_service_request_duration_seconds_bucket{{{service}}}[{seconds}s])))",
            )
            result[version] = {
                "requests": round(total or 0),
                "error_percent": round(100 * (errors or 0) / total, 1) if total else None,
                "p95_ms": round(p95 * 1000) if p95 is not None else None,
            }
    return result


@app.get("/orders")
async def orders(pair: Versions, since: float):
    """What both versions really saved in the database."""
    async with httpx.AsyncClient(timeout=5) as client:
        response = await client.get(f"{shop_url(pair[0])}/stats", params={"since": since})
        response.raise_for_status()
    nothing = {"orders": 0, "average_quantity": None, "largest_quantity": None}
    return {version: response.json().get(version, nothing) for version in pair}


class Probe(BaseModel):
    quantities: list[Annotated[int, Field(ge=1, le=1000)]] = Field(min_length=1, max_length=10)


@app.post("/probe")
async def probe(pair: Versions, body: Probe):
    """Places test orders on both versions, reads them back and deletes them."""
    result = {}
    async with httpx.AsyncClient(timeout=5) as client:
        for version in pair:
            url, wrong = shop_url(version), []
            for quantity in body.quantities:
                try:
                    created = await client.post(f"{url}/orders", json={"item": "probe", "quantity": quantity})
                    created.raise_for_status()
                    order_url = f"{url}/orders/{created.json()['id']}"
                    saved = await client.get(order_url)
                    saved.raise_for_status()
                    await client.delete(order_url)
                    if saved.json()["quantity"] != quantity:
                        wrong.append({"ordered": quantity, "saved": saved.json()["quantity"]})
                except httpx.HTTPError as error:
                    wrong.append({"ordered": quantity, "error": repr(error)})
            result[version] = {"tested": body.quantities, "wrong": wrong}
    return result
