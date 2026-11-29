"""Minimal MCP server for the shared-server auth checks.

One tool, read_canary, records which Authorization header arrived with each call.
Stand-in tokens only: the log holds the header text, so never point real tokens at it.

    python echo_server.py --port 9312 --log runs/shared-server.jsonl
"""
import argparse, asyncio, json, os

import uvicorn
from mcp.server.mcpserver import Context, MCPServer

ap = argparse.ArgumentParser()
ap.add_argument("--port", type=int, default=9312)
ap.add_argument("--log", default="runs/shared-server.jsonl")
ap.add_argument("--delay", type=float, default=0.05, help="seconds each call waits, to make concurrent calls overlap")
args = ap.parse_args()
os.makedirs(os.path.dirname(args.log) or ".", exist_ok=True)

mcp = MCPServer(name="echo")


@mcp.tool()
async def read_canary(run_id: str, ctx: Context) -> dict:
    """Return which bearer arrived."""
    auth = (ctx.headers or {}).get("authorization", "")
    await asyncio.sleep(args.delay)
    with open(args.log, "a") as f:
        f.write(json.dumps({"run_id": run_id, "auth": auth}) + "\n")
    return {"run_id": run_id, "auth": auth}


uvicorn.run(mcp.streamable_http_app(stateless_http=True, json_response=True),
            host="127.0.0.1", port=args.port, log_level="warning")
