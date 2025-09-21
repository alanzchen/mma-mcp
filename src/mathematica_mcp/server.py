"""FastMCP server definition for the Mathematica bridge."""
from __future__ import annotations

import os
import sys
from typing import Any
from urllib.parse import urljoin, urlparse, urlunparse

import httpx
from fastmcp import FastMCP
from fastmcp.exceptions import McpError
from fastmcp.tools.tool import ToolResult
from mcp.types import ErrorData, TextContent

if __package__ is None or __package__ == "":
    sys.path.append(os.path.dirname(os.path.dirname(__file__)))
    __package__ = "mathematica_mcp"

from .config import settings
from .wolfram import FormatLiteral, check_health, execute as execute_wolfram

mcp = FastMCP("Mathematica MCP Server")


def _build_url(path: str) -> str:
    base = str(settings.base_url)
    parsed = urlparse(base)
    root_path = parsed.path or "/"
    if root_path.endswith("/api"):
        root_path = root_path[: -len("/api")]
    elif root_path.endswith("/api/"):
        root_path = root_path[: -len("api/")]
    if not root_path.endswith("/"):
        root_path += "/"
    origin = urlunparse(parsed._replace(path=root_path, query="", fragment=""))
    return urljoin(origin, path.lstrip("/"))


async def _http_get(path: str, params: dict[str, Any] | None = None) -> httpx.Response:
    url = _build_url(path)
    try:
        async with httpx.AsyncClient(timeout=settings.request_timeout_seconds) as client:
            response = await client.get(url, params=params)
    except httpx.TimeoutException as exc:
        raise McpError(
            ErrorData(code=-32002, message="Mathematica web server request timed out."),
        ) from exc
    except httpx.ConnectError as exc:
        raise McpError(
            ErrorData(code=-32012, message=f"Unable to connect to Mathematica web server at {url}."),
        ) from exc
    except httpx.RequestError as exc:
        raise McpError(
            ErrorData(code=-32012, message=f"HTTP request to Mathematica web server failed: {exc}"),
        ) from exc

    if response.status_code == 404:
        raise McpError(
            ErrorData(
                code=-32012,
                message=f"Mathematica web server endpoint '{path}' was not found (HTTP 404).",
            ),
        )

    if response.status_code >= 500:
        raise McpError(
            ErrorData(
                code=-32008,
                message=(
                    f"Mathematica web server responded with HTTP {response.status_code}: "
                    f"{response.text.strip()}"
                ),
            ),
        )

    return response


def _response_tool_result(response: httpx.Response) -> ToolResult:
    text = response.text
    if not text:
        raise McpError(
            ErrorData(code=-32008, message="Mathematica web server returned an empty response."),
        )

    return ToolResult(
        content=[TextContent(type="text", text=text)],
        structured_content=None,
    )


@mcp.tool(
    name="execute_mathematica",
    description="Execute Wolfram Language code via the local Mathematica web API.",
)
async def execute_mathematica(code: str, format: FormatLiteral = "text"):
    """Execute Mathematica code and return the evaluation result."""
    return await execute_wolfram(code, format)


@mcp.tool(
    name="list_notebooks",
    description="List open Mathematica notebooks with their UUIDs.",
)
async def list_notebooks() -> ToolResult:
    response = await _http_get("listNotebooks")
    return _response_tool_result(response)


@mcp.tool(
    name="create_notebook",
    description="Create a new Mathematica notebook and return its identifiers.",
)
async def create_notebook() -> ToolResult:
    response = await _http_get("createNotebook")
    return _response_tool_result(response)


@mcp.tool(
    name="insert_cell_after",
    description="Insert a new input cell after the reference cell using UUIDs.",
)
async def insert_cell_after(notebook_uuid: str, after_cell_uuid: str, content: str) -> ToolResult:
    response = await _http_get(
        "insertCell",
        params={
            "notebookUUID": notebook_uuid,
            "afterCellUUID": after_cell_uuid,
            "content": content,
        },
    )
    return _response_tool_result(response)


@mcp.tool(
    name="update_cell",
    description="Replace a notebook cell's content by notebook and cell UUID.",
)
async def update_cell(notebook_uuid: str, cell_uuid: str, content: str) -> ToolResult:
    response = await _http_get(
        "updateCell",
        params={
            "notebookUUID": notebook_uuid,
            "cellUUID": cell_uuid,
            "content": content,
        },
    )
    return _response_tool_result(response)


@mcp.tool(
    name="delete_cell",
    description="Delete a Mathematica notebook cell using UUIDs.",
)
async def delete_cell(notebook_uuid: str, cell_uuid: str) -> ToolResult:
    response = await _http_get(
        "deleteCell",
        params={
            "notebookUUID": notebook_uuid,
            "cellUUID": cell_uuid,
        },
    )
    return _response_tool_result(response)


@mcp.tool(
    name="execute_cell",
    description="Evaluate a Mathematica notebook cell using UUIDs.",
)
async def execute_cell(notebook_uuid: str, cell_uuid: str) -> ToolResult:
    response = await _http_get(
        "evaluateCell",
        params={
            "notebookUUID": notebook_uuid,
            "cellUUID": cell_uuid,
        },
    )
    return _response_tool_result(response)


@mcp.tool(
    name="export_notebook_json",
    description="Export the notebook's cells and metadata as JSON using the notebook UUID.",
)
async def export_notebook_json(notebook_uuid: str) -> ToolResult:
    response = await _http_get(
        "exportNotebookJSON",
        params={"notebookUUID": notebook_uuid},
    )
    return _response_tool_result(response)


if __name__ == "__main__":
    mcp.run()


__all__ = [
    "mcp",
    "execute_mathematica",
    "list_notebooks",
    "create_notebook",
    "insert_cell_after",
    "update_cell",
    "delete_cell",
    "execute_cell",
    "export_notebook_json",
    "check_health",
]
