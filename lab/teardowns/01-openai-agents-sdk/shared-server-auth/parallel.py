"""Per-request auth on ONE shared MCP server connection, many runs at once.

Each run: triage calls the tool, hands off, then the specialist makes two tool calls
in the same turn. Runs go out --concurrency at a time, --rounds times, all through one
connected server object. The resolver sets a ContextVar to "<agent>|<run_id arg>"; the
auth object sends it as the bearer, so the server log shows whether every call carried
its own agent's and run's value.

    python parallel.py --port 9312 --log runs/shared-server.jsonl --concurrency 20 --rounds 5
"""
import argparse, asyncio, contextvars, json, random

import httpx2
from agents import Agent, RunConfig, Runner
from agents.mcp import MCPServerStreamableHttp
from agents.testing import ModelStep, ScriptedModel, assistant_message, function_call

CUR = contextvars.ContextVar("current", default="none")


class PerAgentAuth(httpx2.Auth):
    def auth_flow(self, request):
        request.headers["Authorization"] = f"Bearer {CUR.get()}"  # stand-in value
        yield request


def resolver(ctx):
    agent = getattr(getattr(ctx.run_context, "agent", None), "name", "unknown")
    CUR.set(f"{agent}|{ctx.arguments.get('run_id')}")
    return {"agent": agent}


def tool_step(args):
    def f(call):
        name = next(t.name for t in call.tools if t.name.endswith("read_canary"))
        return [function_call(name, {"run_id": a}, call_id=f"c-{a}") for a in args]
    return ModelStep.respond(f)


async def one_run(srv, rid):
    await asyncio.sleep(random.random() * 0.02)
    spec = Agent(name="specialist", instructions="x", mcp_servers=[srv],
                 model=ScriptedModel([tool_step([f"{rid}-s1", f"{rid}-s2"]), [assistant_message("done")]]))
    tri = Agent(name="triage", instructions="x", handoffs=[spec], mcp_servers=[srv],
                model=ScriptedModel([tool_step([f"{rid}-t"]),
                                     ModelStep.respond(lambda c: [function_call(c.handoffs[0].tool_name, {}, call_id="h1")])]))
    await Runner.run(tri, "fetch my canary", run_config=RunConfig(tracing_disabled=True))


async def main(a):
    srv = MCPServerStreamableHttp(params={"url": f"http://127.0.0.1:{a.port}/mcp", "auth": PerAgentAuth()},
                                  name="echo", tool_meta_resolver=resolver)
    async with srv:  # one connection shared by every run
        for r in range(a.rounds):
            await asyncio.gather(*(one_run(srv, f"par{r}x{i}") for i in range(a.concurrency)))
    calls = bad = 0
    for row in map(json.loads, open(a.log)):
        rid = row["run_id"]
        if not rid.startswith("par"):
            continue
        calls += 1
        agent = "triage" if rid.endswith("-t") else "specialist"
        if row["auth"] != f"Bearer {agent}|{rid}":
            bad += 1
            print("MISMATCH", row)
    print(f"calls={calls} mismatches={bad}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=9312)
    ap.add_argument("--log", default="runs/shared-server.jsonl")
    ap.add_argument("--concurrency", type=int, default=20)
    ap.add_argument("--rounds", type=int, default=5)
    asyncio.run(main(ap.parse_args()))
