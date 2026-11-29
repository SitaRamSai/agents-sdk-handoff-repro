"""Static header vs per-request auth on ONE shared MCP server object, sequential runs.

Each run: triage calls the tool, hands off, specialist calls the tool.
  static : Authorization set once in the server's headers
  shared : an httpx2.Auth reads a ContextVar that tool_meta_resolver sets to the active agent

    python sequential.py --port 9312 --log runs/shared-server.jsonl --runs 5
"""
import argparse, asyncio, collections, contextvars, json, os

import httpx2
from agents import Agent, RunConfig, Runner
from agents.mcp import MCPServerStreamableHttp
from agents.testing import ModelStep, ScriptedModel, assistant_message, function_call

CUR = contextvars.ContextVar("current_agent", default="none")
TOKENS = {"triage": "tok-triage", "specialist": "tok-specialist"}  # stand-ins


class PerAgentAuth(httpx2.Auth):
    def auth_flow(self, request):
        request.headers["Authorization"] = f"Bearer {TOKENS.get(CUR.get(), 'tok-none')}"
        yield request


def resolver(ctx):
    # Undocumented: at runtime ctx.run_context is a ToolContext that carries .agent
    name = getattr(getattr(ctx.run_context, "agent", None), "name", "unknown")
    CUR.set(name)
    return {"agent": name}


def call_tool(arg, cid):
    return ModelStep.respond(lambda call: [function_call(
        next(t.name for t in call.tools if t.name.endswith("read_canary")), {"run_id": arg}, call_id=cid)])


async def run(url, mode, rid):
    if mode == "shared":
        srv = MCPServerStreamableHttp(params={"url": url, "auth": PerAgentAuth()}, name="echo",
                                      tool_meta_resolver=resolver)
    else:
        srv = MCPServerStreamableHttp(params={"url": url, "headers": {"Authorization": "Bearer tok-static"}},
                                      name="echo")
    spec = Agent(name="specialist", instructions="x", mcp_servers=[srv],
                 model=ScriptedModel([call_tool(f"{rid}-s", "s1"), [assistant_message("done")]]))
    tri = Agent(name="triage", instructions="x", handoffs=[spec], mcp_servers=[srv],
                model=ScriptedModel([call_tool(f"{rid}-t", "t1"),
                                     ModelStep.respond(lambda c: [function_call(c.handoffs[0].tool_name, {}, call_id="h1")])]))
    async with srv:  # one server object, shared by both agents
        await Runner.run(tri, "fetch my canary", run_config=RunConfig(tracing_disabled=True))


async def main(a):
    url = f"http://127.0.0.1:{a.port}/mcp"
    for mode in ("static", "shared"):
        for i in range(a.runs):
            await run(url, mode, f"seq-{mode}-{i}")
    counts = collections.Counter()
    for row in map(json.loads, open(a.log)):
        if row["run_id"].startswith("seq-"):
            _, mode, _, who = row["run_id"].split("-")
            counts[(mode, "triage" if who == "t" else "specialist", row["auth"])] += 1
    for k, v in sorted(counts.items()):
        print(f"{k[0]:7} {k[1]:11} {k[2]:22} x{v}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=9312)
    ap.add_argument("--log", default="runs/shared-server.jsonl")
    ap.add_argument("--runs", type=int, default=5)
    asyncio.run(main(ap.parse_args()))
