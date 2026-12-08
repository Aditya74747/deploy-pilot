"""Fixed safety rules. They are plain code, so a wrong answer from the AI cannot get around them."""

MIN_REQUESTS = 30
MIN_ORDERS = 15
MIN_PROBES = 3


def check(findings: dict, stable: str, candidate: str) -> tuple[list[str], list[str]]:
    """Returns (missing, problems): what we do not know yet, and what is wrong with the candidate."""
    missing, problems = [], []

    metrics = findings.get("metrics")
    if not metrics or metrics[candidate]["requests"] < MIN_REQUESTS:
        missing.append(f"fewer than {MIN_REQUESTS} requests measured on {candidate}")
    else:
        old, new = metrics[stable], metrics[candidate]
        if (new["error_percent"] or 0) > (old["error_percent"] or 0) + 1:
            problems.append(f"{candidate} has {new['error_percent']}% errors, {stable} {old['error_percent']}%")
        if new["p95_ms"] is None or old["p95_ms"] is None:
            missing.append("no response times measured")
        elif new["p95_ms"] > 2 * old["p95_ms"] + 100:
            problems.append(f"{candidate} is slow: p95 {new['p95_ms']} ms, {stable} {old['p95_ms']} ms")

    orders = findings.get("orders")
    if not orders or min(orders[stable]["orders"], orders[candidate]["orders"]) < MIN_ORDERS:
        missing.append(f"fewer than {MIN_ORDERS} saved orders to compare")
    else:
        old, new = orders[stable]["average_quantity"], orders[candidate]["average_quantity"]
        if not 0.6 * old <= new <= 1.4 * old:
            problems.append(f"{candidate} saves unusual quantities: {new} on average, {stable} {old}")

    tested, wrong = findings.get("tested", set()), findings.get("wrong", [])
    if len(tested) < MIN_PROBES:
        missing.append(f"fewer than {MIN_PROBES} test orders placed")
    if wrong:
        first = wrong[0]
        detail = f"ordered {first['ordered']}, {'saved ' + str(first['saved']) if 'saved' in first else 'failed'}"
        problems.append(f"{len(wrong)} test orders on {candidate} went wrong (e.g. {detail})")

    return missing, problems


def apply(decision: str, reason: str, findings: dict, stable: str, candidate: str) -> tuple[str, str]:
    """'promote' is only allowed if everything was checked and nothing was found. Otherwise: 'hold'."""
    missing, problems = check(findings, stable, candidate)
    if decision == "promote" and (missing or problems):
        return "hold", f"The agent wanted to promote, but the safety rules say no: {'; '.join(problems + missing)}."
    return decision, reason
