import asyncio
import sys
from typing import Any

from mcp import Client, StdioServerParameters


# operational_server_parameters:
# Define the subprocess boundary for the operational
# tools server using the active Python environment.
#
# out: MCP server connection parameters.
def operational_server_parameters() -> StdioServerParameters:

    return StdioServerParameters(
        command=sys.executable,
        args=[
            "-m",
            "agentic_ops.mcp_server",
        ],
    )


# discover_operational_tools:
# Retrieve tool definitions exposed by the operational
# MCP server.
#
# out: available tool names, descriptions, and input schemas.
async def discover_operational_tools() -> list[dict[str, Any]]:

    parameters = operational_server_parameters()

    async with Client(parameters) as client:

        result = await client.list_tools()

        return [
            {
                "name": item.name,
                "description": item.description,
                "input_schema": item.input_schema,
            }
            for item in result.tools
        ]


# retrieve_service_logs:
# Request operational logs through the MCP protocol boundary.
#
# in:  service identifier.
# out: structured service log information.
async def retrieve_service_logs(
    service: str,
) -> dict[str, Any]:

    parameters = operational_server_parameters()

    async with Client(parameters) as client:

        result = await client.call_tool(
            "read_service_logs",
            {
                "service": service,
            },
        )

        if result.is_error:
            raise RuntimeError(
                f"MCP log retrieval failed for '{service}': "
                f"{result.content}"
            )

        if result.structured_content is None:
            raise RuntimeError(
                "MCP log response did not contain structured data."
            )

        return result.structured_content


# retrieve_service_logs_sync:
# Provide a synchronous MCP adapter for the existing
# synchronous incident investigation workflow.
#
# in:  service identifier.
# out: structured service log information.
def retrieve_service_logs_sync(
    service: str,
) -> dict[str, Any]:

    return asyncio.run(
        retrieve_service_logs(service)
    )