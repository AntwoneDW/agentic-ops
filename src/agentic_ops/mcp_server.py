from dataclasses import asdict
from typing import Any

from mcp.server import MCPServer

from agentic_ops.tools import get_service_logs


mcp = MCPServer("AgenticOps Operational Tools")


# read_service_logs:
# Expose service log retrieval through the operational
# MCP interface without granting mutation capabilities.
#
# in:  service identifier.
# out: structured service log information.
@mcp.tool()
def read_service_logs(
    service: str,
) -> dict[str, Any]:
    """Retrieve recent operational logs for the specified service."""

    return asdict(
        get_service_logs(service)
    )


# main:
# Start the operational tools server using local
# process-based transport.
def main() -> None:

    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()