"""End-to-end test against the running system. Takes about three minutes and resets the demo.

Start the system without an AI model (no .env), then run: python scripts/e2e.py
"""

import json
import time
import urllib.request
from collections import Counter

CONTROL, SHOP = "http://localhost:3000", "http://localhost:8000"


def call(url, body=None):
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(url, data, {"Content-Type": "application/json", "X-DeployPilot": "1"})
    with urllib.request.urlopen(request, timeout=10) as response:
        return json.load(response)


def traffic(orders=40):
    """Places orders through the proxy and counts which version answered."""
    return Counter(call(f"{SHOP}/orders", {"item": "e2e", "quantity": 1})["version"] for _ in range(orders))


def check(condition, text):
    print(("ok    " if condition else "FAIL  ") + text, flush=True)
    if not condition:
        raise SystemExit(1)


def release(candidate, expected):
    call(f"{CONTROL}/api/releases", {"candidate": candidate})
    time.sleep(6)
    split = traffic()
    check(1 <= split[candidate] <= 10, f"{candidate} gets a small share of the traffic: {dict(split)}")

    deadline = time.time() + 150
    while not (verdict := call(f"{CONTROL}/api/state")["release"]["verdict"]):
        if time.time() > deadline:
            check(False, f"{candidate}: no verdict in time")
        time.sleep(2)
    check(verdict["decision"] == expected, f"{candidate}: {verdict['decision']}, {verdict['reason']}")
    check(traffic()["v1.0"] > 25, "the agent alone has not changed the traffic")

    release_id = call(f"{CONTROL}/api/state")["release"]["id"]
    call(f"{CONTROL}/api/releases/{release_id}/decision", {"action": expected})
    time.sleep(6)
    winner = candidate if expected == "promote" else "v1.0"
    check(set(traffic()) == {winner}, f"after the approval, {winner} gets all the traffic")


call(f"{CONTROL}/api/reset", {})
time.sleep(6)
check(set(traffic()) == {"v1.0"}, "v1.0 gets all the traffic at the start")
release("v2.0", "rollback")
release("v2.1", "rollback")
release("v2.2", "promote")
call(f"{CONTROL}/api/reset", {})
print("All checks passed")
