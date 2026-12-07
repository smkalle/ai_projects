#!/usr/bin/env python3
"""
Minimal MCP client for the ana-booking server.

Speaks JSON-RPC over stdio via the `mcp` SDK: initialise, list tools, call one.

    pip install mcp
    python3 mcp_client.py DEL NRT 2026-12-25

This is the shortest way to prove a client can see and use the server.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

HERE = os.path.dirname(os.path.abspath(__file__))
SERVER = os.path.join(HERE, "..", "mcp", "server.py")
PYTHON = os.environ.get("ANA_PYTHON", sys.executable)


async def main(origin: str, destination: str, date: str) -> None:
    params = StdioServerParameters(command=PYTHON, args=[SERVER],
                                   env=os.environ.copy())

    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            init = await session.initialize()
            print(f"connected to {init.server_info.name} "
                  f"(protocol {init.protocol_version})")

            tools = await session.list_tools()
            print("tools:", ", ".join(t.name for t in tools.tools))

            result = await session.call_tool("ana_search_fares", {
                "origin": origin,
                "destination": destination,
                "departure_date": date,
                "max_options": 2,
            })

            text = result.content[0].text if result.content else "{}"
            data = json.loads(text)
            print(json.dumps({
                "trip": data["query"]["trip"],
                "results": data.get("total_results"),
                "itineraries": [
                    {
                        "flights": [leg["flight"] for leg in row["itinerary"]["legs"]],
                        "duration": row["itinerary"]["duration"],
                        "stops": row["itinerary"]["stops"],
                        "fares": [f"{f['fare_code']} {f['total']['amount']} JPY"
                                  for f in row["fares"]],
                    }
                    for row in data.get("itineraries", [])
                ],
            }, indent=2))


if __name__ == "__main__":
    args = sys.argv[1:] or ["DEL", "NRT", "2026-12-25"]
    asyncio.run(main(*args))
