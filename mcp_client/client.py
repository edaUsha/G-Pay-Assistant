
import asyncio
import sys
from pathlib import Path

from fastmcp import Client
from fastmcp.client.transports import StdioTransport


async def main():

    project_root = Path(__file__).resolve().parent.parent

    transport = StdioTransport(
        command=sys.executable,
        args=["-m", "mcp_server.server"],
        cwd=str(project_root)
    )

    async with Client(transport) as client:

        # 1. Discover available tools
        tools = await client.list_tools()

        print("\nAvailable MCP Tools:")
        for tool in tools:
                    print(tool.name)
 
if __name__ == "__main__":
    asyncio.run(main())
