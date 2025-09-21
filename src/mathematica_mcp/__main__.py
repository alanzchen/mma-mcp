"""CLI entrypoint for running the Mathematica MCP server."""
from __future__ import annotations

from .server import mcp


def main() -> None:
    """Run the FastMCP server using the default transport."""
    mcp.run()


if __name__ == "__main__":  # pragma: no cover - CLI bridge
    main()
