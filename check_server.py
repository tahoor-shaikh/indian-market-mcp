import asyncio
import sys

from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client


async def main(url):
    async with streamablehttp_client(url) as (read, write, _):
        async with ClientSession(read, write) as session:
            info = await session.initialize()
            print("Connected:", info.serverInfo.name)
            tools = (await session.list_tools()).tools
            print("Tools:", len(tools))
            names = {t.name for t in tools}
            print("Trading tools present:", bool(names & {"place_order", "modify_order", "cancel_order"}))
            calls = [
                ("get_stock_history", {"symbol": "TRENT"}),
                ("get_stock_quote", {"symbol": "TRENT"}),
                ("get_market_status", {}),
            ]
            for name, args in calls:
                result = await session.call_tool(name, args)
                text = result.content[0].text if result.content else "(empty)"
                print("FAIL" if result.isError else "OK  ", name, "->", text[:200].replace("\n", " "))


asyncio.run(main(sys.argv[1]))
