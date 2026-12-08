"""One investigation: collects evidence with the tools and ends with a recommendation."""

import asyncio
import json
import os

import httpx

import guard

TOOLS_URL = os.environ.get("TOOLS_URL", "http://tools:8000")
LLM_BASE_URL = os.environ.get("LLM_BASE_URL", "").rstrip("/")
LLM_API_KEY = os.environ.get("LLM_API_KEY", "")
LLM_MODEL = os.environ.get("LLM_MODEL", "")
LLM_REASONING_EFFORT = os.environ.get("LLM_REASONING_EFFORT", "")
MAX_TURNS = 14

# With a model configured, an LLM decides what to check. Without one, a fixed checklist does.
USE_LLM = bool(LLM_BASE_URL and LLM_MODEL)
BRAIN = f"AI model {LLM_MODEL}" if USE_LLM else "fixed checklist, no AI model configured"


class Investigation:
    def __init__(self, release: dict, report):
        self.stable, self.candidate = release["stable"], release["candidate"]
        self.notes, self.since = release["notes"], release["started_at"]
        self.report = report  # async function that shows a step in the web UI
        self.findings = {"tested": set(), "wrong": []}

    async def run(self) -> tuple[str, str]:
        if USE_LLM:
            try:
                decision, reason = await self.think_with_llm()
            except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError) as error:
                return "hold", f"The AI model did not work ({error!r}). Please decide yourself."
        else:
            decision, reason = await self.checklist()
        return guard.apply(decision, reason, self.findings, self.stable, self.candidate)

    # --- Tools -----------------------------------------------------------------------------------

    async def use_tool(self, name: str, args: dict) -> dict:
        """Runs one tool. Errors become a result, so the agent can react to them."""
        try:
            result = await self._use_tool(name, args)
        except (httpx.HTTPError, KeyError, TypeError, ValueError) as error:
            result = {"error": repr(error)}
        await self.report({"type": "step", "tool": name, "args": args, "result": result})
        return result

    async def _use_tool(self, name: str, args: dict) -> dict:
        if name == "wait":
            seconds = min(30, max(1, int(args["seconds"])))
            await asyncio.sleep(seconds)
            return {"waited_seconds": seconds}

        params = {"stable": self.stable, "candidate": self.candidate}
        async with httpx.AsyncClient(base_url=TOOLS_URL, timeout=60) as client:
            if name == "compare_metrics":
                response = await client.get("/metrics", params={**params, "since": self.since})
            elif name == "compare_orders":
                response = await client.get("/orders", params={**params, "since": self.since})
            elif name == "place_test_orders":
                response = await client.post("/probe", params=params, json={"quantities": args["quantities"]})
            else:
                raise ValueError(f"unknown tool {name}")
        if response.status_code == 422:
            raise ValueError(f"invalid arguments: {response.text[:300]}")
        response.raise_for_status()
        result = response.json()

        if name == "compare_metrics":
            self.findings["metrics"] = result
        elif name == "compare_orders":
            self.findings["orders"] = result
        else:
            self.findings["tested"].update(result[self.candidate]["tested"])
            self.findings["wrong"] += result[self.candidate]["wrong"]
        return result

    # --- Without AI: always the same checks ------------------------------------------------------

    async def checklist(self) -> tuple[str, str]:
        for _ in range(8):
            await self.use_tool("wait", {"seconds": 15})
            await self.use_tool("compare_metrics", {})
            await self.use_tool("compare_orders", {})
            missing, _problems = guard.check(self.findings, self.stable, self.candidate)
            if len(missing) <= 1:  # only the test orders are left
                break
        await self.use_tool("place_test_orders", {"quantities": [1, 2, 5, 9, 10, 12, 24, 50]})

        missing, problems = guard.check(self.findings, self.stable, self.candidate)
        if problems:
            reason = f"{'; '.join(problems)}."
            if self.findings["wrong"]:  # a rollback does not repair data that is already saved
                saved = self.findings.get("orders", {}).get(self.candidate, {}).get("orders", 0)
                reason += f" {saved} orders already saved by {self.candidate} need a check."
            return "rollback", reason
        if missing:
            return "hold", f"Not enough data: {'; '.join(missing)}."
        return "promote", f"{self.candidate} behaves like {self.stable}: no more errors, not slower, correct orders."

    # --- With AI: the model chooses the next check -----------------------------------------------

    async def think_with_llm(self) -> tuple[str, str]:
        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": f"Stable version: {self.stable}. Candidate: {self.candidate}, gets a small share of traffic.\n"
                f"Release notes of the candidate: {self.notes}\nInvestigate and submit your verdict.",
            },
        ]
        headers = {"Authorization": f"Bearer {LLM_API_KEY}"} if LLM_API_KEY else {}
        async with httpx.AsyncClient(timeout=300, headers=headers) as client:
            for _ in range(MAX_TURNS):
                message = await self.ask_llm(client, messages)
                calls = message.get("tool_calls") or []
                answer = {"role": "assistant", "content": message.get("content") or ""}
                messages.append(answer | ({"tool_calls": calls} if calls else {}))
                if not calls:
                    messages.append({"role": "user", "content": "Use a tool, or finish with submit_verdict."})
                for call in calls:
                    name = call["function"]["name"]
                    try:
                        args = json.loads(call["function"]["arguments"] or "{}")
                        if not isinstance(args, dict):
                            raise ValueError("arguments must be an object")
                        if name == "submit_verdict":
                            if args.get("decision") not in ("promote", "rollback", "hold"):
                                raise ValueError("decision must be promote, rollback or hold")
                            missing, problems = guard.check(self.findings, self.stable, self.candidate)
                            if args["decision"] == "promote" and (missing or problems):
                                raise ValueError(f"promote is not allowed yet: {'; '.join(problems + missing)}")
                            return args["decision"], str(args.get("reason", ""))[:1000]
                        result = await self.use_tool(name, args)
                    except ValueError as error:
                        result = {"error": str(error)}
                    messages.append({"role": "tool", "tool_call_id": call["id"], "content": json.dumps(result)})
        return "hold", f"The AI model reached no verdict in {MAX_TURNS} turns. Please decide yourself."

    async def ask_llm(self, client: httpx.AsyncClient, messages: list) -> dict:
        body = {"model": LLM_MODEL, "messages": messages, "tools": TOOL_SCHEMAS}
        if LLM_REASONING_EFFORT:
            body["reasoning_effort"] = LLM_REASONING_EFFORT
        url = f"{LLM_BASE_URL}/chat/completions"
        response = await client.post(url, json=body)
        if response.status_code == 429 or response.status_code >= 500:  # busy, or the model is still loading
            await asyncio.sleep(10)
            response = await client.post(url, json=body)
        response.raise_for_status()
        return response.json()["choices"][0]["message"]


SYSTEM_PROMPT = f"""You check new versions of an online shop before a release. A candidate gets a small share of
the traffic, the stable version gets the rest. Find out if the candidate is safe.

- Successful requests do not prove that the saved data is right. Check the saved orders too.
- If you see a difference, form a theory and test it with test orders. Find out exactly when it goes wrong.
- You need at least {guard.MIN_REQUESTS} requests and {guard.MIN_ORDERS} saved orders on the candidate. If there are
  fewer, wait and look again.
- Place at least {guard.MIN_PROBES} test orders with different quantities, small and large.
- Finish with submit_verdict: "rollback" if something is wrong, "promote" if you checked everything and it is fine,
  "hold" if you cannot tell. Give the numbers you saw as the reason, in two or three plain sentences.
- You only recommend. A human decides."""


def _tool(name: str, description: str, properties: dict) -> dict:
    parameters = {"type": "object", "properties": properties, "required": list(properties)}
    return {"type": "function", "function": {"name": name, "description": description, "parameters": parameters}}


TOOL_SCHEMAS = [
    _tool("compare_metrics", "Requests, error rate and response time (p95) of both versions.", {}),
    _tool("compare_orders", "Statistics about the orders both versions really saved in the database.", {}),
    _tool(
        "place_test_orders",
        "Places test orders on both versions, reads them back and reports wrong ones. Cleans up after itself.",
        {"quantities": {"type": "array", "items": {"type": "integer"}, "description": "1 to 10 numbers, each 1-1000"}},
    ),
    _tool("wait", "Waits for more traffic.", {"seconds": {"type": "integer", "description": "1 to 30"}}),
    _tool(
        "submit_verdict",
        "Ends the investigation.",
        {"decision": {"type": "string", "enum": ["promote", "rollback", "hold"]}, "reason": {"type": "string"}},
    ),
]
