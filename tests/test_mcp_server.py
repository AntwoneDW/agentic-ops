import asyncio
from dataclasses import asdict

from mcp import Client

from agentic_ops.mcp_server import mcp
from agentic_ops.tools import get_service_logs


# Operational capabilities must remain discoverable
# with the expected model-facing argument contract.
def test_operational_tool_discovery():

    async def execute():

        async with Client(mcp) as client:

            result = await client.list_tools()

            tools = {
                item.name: item
                for item in result.tools
            }

            assert "read_service_logs" in tools

            schema = tools[
                "read_service_logs"
            ].input_schema

            assert "service" in schema["properties"]
            assert "service" in schema["required"]

    asyncio.run(execute())


# MCP transport must preserve the operational data
# returned by the underlying service implementation.
def test_operational_log_retrieval():

    async def execute():

        async with Client(mcp) as client:

            result = await client.call_tool(
                "read_service_logs",
                {
                    "service": "checkout",
                },
            )

            assert not result.is_error

            assert result.structured_content is not None

            expected = asdict(
                get_service_logs("checkout")
            )

            assert result.structured_content == expected

    asyncio.run(execute())


# The operational server must not expose privileged
# remediation capabilities through its tool registry.
def test_operational_server_is_read_only():

    async def execute():

        async with Client(mcp) as client:

            result = await client.list_tools()

            names = {
                item.name
                for item in result.tools
            }

            assert names == {
                "read_service_logs"
            }

    asyncio.run(execute())


def test_unknown_mcp_tool_is_rejected():

    async def execute():

        async with Client(mcp) as client:

            result = await client.call_tool(
                "restart_service",
                {
                    "service": "checkout",
                },
            )

            assert result.is_error

    asyncio.run(execute())