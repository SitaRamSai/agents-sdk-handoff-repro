# Shared-server auth: per-agent tokens on one MCP server object

A follow-up to teardown 1, prompted by a community reply on
[openai/openai-agents-python#6215](https://github.com/openai/openai-agents-python/issues/6215).
The question: instead of a separate MCP server object per agent (variant C), can **one shared
`MCPServerStreamableHttp`** send a different credential for each agent, including when many
runs share one connection at the same time?

## Setup

- `MCPServerStreamableHttpParams` takes an `auth` object (`httpx2.Auth`), and its `auth_flow` runs on every request.
- `tool_meta_resolver` runs before each tool call. It sets a `ContextVar` to the active agent.
- The auth object reads that variable and sets `Authorization` accordingly.
- A minimal MCP server (`echo_server.py`) logs the `Authorization` header of every call.
- Agents run on the SDK's `ScriptedModel`, so there's no API key and no model choice involved.
- **Tokens are stand-in strings** (`tok-triage`, `tok-specialist`, `triage|<run id>`). There is no Keycloak and no real exchange here.

## Run it

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install "openai-agents==0.26.0" "mcp==2.3.0" uvicorn   # also tested with openai-agents==0.24.0
cd lab/teardowns/01-openai-agents-sdk/shared-server-auth
python echo_server.py --port 9312 --log runs/shared-server.jsonl &
python sequential.py --port 9312 --log runs/shared-server.jsonl --runs 5
python parallel.py   --port 9312 --log runs/shared-server.jsonl --concurrency 20 --rounds 5
```

`runs/` is git-ignored.

## What each script measures

| Script | Runs | Checks |
| --- | --- | --- |
| `sequential.py` | 5 runs with a static header, then 5 with the shared auth object. Each run: triage calls the tool, hands off, specialist calls it. | Which bearer the server saw for triage and for specialist |
| `parallel.py` | 100 runs (20 at a time, 5 rounds) on **one connected server object**. Each run: one triage call, a handoff, then two specialist calls in the same turn. 300 calls. | That every call's bearer matches its own agent and run |

## Results (Nov 29, 2026)

Same results on `openai-agents` **0.24.0** and **0.26.0**, both with MCP Python SDK 2.3.0:

| | Static header | Shared auth object |
| --- | --- | --- |
| Sequential, triage calls | `tok-static` 5/5 | `tok-triage` 5/5 |
| Sequential, specialist calls | `tok-static` 5/5 | `tok-specialist` 5/5 |
| Parallel, 300 calls | not run | **0 mismatches** |

The server log interleaves calls from different runs, so the parallel calls did overlap.

## Why it works, and why that's fragile

It depends on two behaviours that the docs don't promise:

1. **The resolver sees the active agent.** `MCPToolMetaContext` declares `run_context`, `server_name`, `tool_name` and `arguments`. At runtime, `run_context` is a `ToolContext` that carries `.agent`.
2. **The ContextVar reaches `auth_flow`.** The MCP Python SDK 2.x sends each message in a copy of the sender's context, so a variable set in the resolver is visible when the request is built.

If either changes, the shared route silently falls back to whatever the variable's default is. Variant C (a separate server object per agent) uses only documented parts.

## Not tested

- A real token exchange inside an async auth flow, or its cost per call
- A call cancelled midway
- Several processes or workers sharing a server
- A live model
