"""The shop: a small order API with a web page. It keeps no state, all orders are in PostgreSQL.

All versions run from one image. SHOP_VERSION and SHOP_BUG make them behave differently.
In a real project every version would be an image of its own.
"""

import os
import random
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool
from pydantic import BaseModel, Field

VERSION = os.environ["SHOP_VERSION"]
BUG = os.environ.get("SHOP_BUG", "")

pool = ConnectionPool(
    os.environ["DATABASE_URL"],
    min_size=1,
    max_size=5,
    open=False,
    kwargs={"row_factory": dict_row},
    check=ConnectionPool.check_connection,  # replaces dead connections after a database restart
)


@asynccontextmanager
async def lifespan(_: FastAPI):
    pool.open()
    yield
    pool.close()


app = FastAPI(title=f"Shop {VERSION}", lifespan=lifespan)


class Order(BaseModel):
    item: str = Field(min_length=1, max_length=50)
    quantity: int = Field(ge=1, le=1000)


def quantity_to_save(quantity: int) -> int:
    if BUG == "cartons" and quantity >= 10:
        return quantity // 10  # the bug: saves the number of cartons instead of the number of items
    return quantity


def maybe_slow() -> None:
    if BUG == "slow" and random.random() < 0.3:
        time.sleep(0.8)


@app.get("/")
def page():
    return FileResponse("index.html")


@app.get("/health")
def health():
    """Ready only if the database answers. Traefik sends no traffic to instances that are not ready."""
    with pool.connection(timeout=1) as db:
        db.execute("SELECT 1")
    return {"status": "ok", "version": VERSION}


@app.post("/orders", status_code=201)
def create_order(order: Order):
    with pool.connection() as db:
        row = db.execute(
            "INSERT INTO orders (item, quantity, written_by) VALUES (%s, %s, %s) RETURNING id",
            (order.item, quantity_to_save(order.quantity), VERSION),
        ).fetchone()
    # The answer repeats what the customer asked for, so a wrong saved quantity is not visible here.
    return {"id": row["id"], "item": order.item, "quantity": order.quantity, "version": VERSION}


@app.get("/orders")
def list_orders():
    maybe_slow()
    with pool.connection() as db:
        return db.execute(
            "SELECT id, item, quantity, written_by FROM orders ORDER BY id DESC LIMIT 10"
        ).fetchall()


@app.get("/orders/{order_id}")
def get_order(order_id: int):
    with pool.connection() as db:
        row = db.execute(
            "SELECT id, item, quantity, written_by FROM orders WHERE id = %s", (order_id,)
        ).fetchone()
    if row is None:
        raise HTTPException(404, "Order not found")
    return row


@app.delete("/orders/{order_id}", status_code=204)
def delete_order(order_id: int):
    with pool.connection() as db:
        db.execute("DELETE FROM orders WHERE id = %s", (order_id,))


@app.get("/stats")
def stats(since: float):
    """Saved orders per shop version since a point in time (Unix seconds), without test orders."""
    with pool.connection() as db:
        rows = db.execute(
            """SELECT written_by, count(*) AS orders, round(avg(quantity), 1)::float AS average_quantity,
                      max(quantity) AS largest_quantity
               FROM orders WHERE created_at >= to_timestamp(%s) AND item <> 'probe'
               GROUP BY written_by""",
            (since,),
        ).fetchall()
    return {row.pop("written_by"): row for row in rows}
