import asyncio
import json

from agentic_ops.mcp_client import (
    discover_operational_tools,
    retrieve_service_logs,
)


# run_demo:
# Exercise tool discovery and operational log retrieval
# independently of the incident investigation graph.
async def run_demo() -> None:

    print("AVAILABLE MCP TOOLS")

    tools = await discover_operational_tools()

    print(
        json.dumps(
            tools,
            indent=2,
        )
    )

    print()
    print("CHECKOUT SERVICE LOGS")

    logs = await retrieve_service_logs(
        "checkout"
    )

    print(
        json.dumps(
            logs,
            indent=2,
        )
    )


if __name__ == "__main__":
    asyncio.run(run_demo())