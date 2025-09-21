"""FastMCP server exposing the WLJS Notebook API."""
from __future__ import annotations

import inspect
import json
import os
import sys
from functools import wraps
from typing import Any, Annotated

from fastmcp import FastMCP
from fastmcp.exceptions import McpError
from fastmcp.tools.tool import ToolResult
from mcp.types import ErrorData, TextContent

if __package__ in {None, ""}:
    sys.path.append(os.path.dirname(os.path.dirname(__file__)))
    __package__ = "mathematica_mcp"

from .wolfram import WljsApiClient

mcp = FastMCP("WLJS MCP Server")
_client = WljsApiClient.from_settings()

ASCII_ONLY_HINT = "All tool parameters must be ASCII-only; Unicode input is rejected."

CELL_CONTENT_HINT = (
    "Since this is a WLJS notebook, prefix non-input cells with format markers like "
    "`.md\\n# Heading` for Markdown (or `.latex`, `.mermaid`). "
    "Unmarked cells are treated as Wolfram Language. "
    f"{ASCII_ONLY_HINT}"
)

ASYNC_EVAL_HINT = (
    "Cell evaluation is asynchronous; poll `list_cells` to observe generated UIDs and rendered content."
)


def _format_path(path: str) -> str:
    return f"'{path}'" if path else "'<root>'"


def _format_char_detail(char: str) -> str:
    codepoint = ord(char)
    hex_code = f"U+{codepoint:04X}"
    if char.isprintable():
        return f"'{char}' ({hex_code})"
    return f"{ascii(char)} ({hex_code})"


def _first_non_ascii_char(text: str) -> str | None:
    for char in text:
        if not char.isascii():
            return char
    return None


def _ensure_ascii_value(value: Any, path: str) -> None:
    if isinstance(value, str):
        offending = _first_non_ascii_char(value)
        if offending is not None:
            details = _format_char_detail(offending)
            raise McpError(
                ErrorData(
                    code=-32602,
                    message=(
                        f"Parameter {_format_path(path)} contains non-ASCII character {details}; "
                        "only ASCII input is supported."
                    ),
                ),
            )
    elif isinstance(value, bytes):
        if not value:
            return
        try:
            value.decode("ascii")
        except UnicodeDecodeError as exc:
            offending_byte = value[exc.start : exc.start + 1]
            byte_display = "0x" + offending_byte.hex().upper()
            raise McpError(
                ErrorData(
                    code=-32602,
                    message=(
                        f"Parameter {_format_path(path)} contains non-ASCII byte {byte_display} at index {exc.start}; "
                        "only ASCII input is supported."
                    ),
                ),
            ) from exc
    elif isinstance(value, dict):
        for key, item in value.items():
            key_path = f"{path}.{key}" if path else str(key)
            if isinstance(key, str) and not key.isascii():
                offending = _first_non_ascii_char(key)
                details = _format_char_detail(offending) if offending else "<unknown>"
                raise McpError(
                    ErrorData(
                        code=-32602,
                        message=(
                            f"Parameter {_format_path(path)} includes a non-ASCII key '{key}' containing character {details}; "
                            "only ASCII input is supported."
                        ),
                    ),
                )
            _ensure_ascii_value(item, key_path)
    elif isinstance(value, (list, tuple, set)):
        for index, item in enumerate(value):
            _ensure_ascii_value(item, f"{path}[{index}]")


def ascii_guard(func):
    signature = inspect.signature(func)

    async def _guard_async(*args: Any, **kwargs: Any) -> Any:
        bound = signature.bind_partial(*args, **kwargs)
        for name, value in bound.arguments.items():
            _ensure_ascii_value(value, name)
        return await func(*args, **kwargs)

    def _guard_sync(*args: Any, **kwargs: Any) -> Any:
        bound = signature.bind_partial(*args, **kwargs)
        for name, value in bound.arguments.items():
            _ensure_ascii_value(value, name)
        return func(*args, **kwargs)

    if inspect.iscoroutinefunction(func):
        wrapped = wraps(func)(_guard_async)
    else:
        wrapped = wraps(func)(_guard_sync)
    wrapped.__signature__ = signature  # type: ignore[attr-defined]
    return wrapped


def _tool_result(
    payload: Any,
    *,
    scalar_key: str | None = None,
    list_key: str = "items",
) -> ToolResult:
    if isinstance(payload, dict):
        structured = payload
        text = json.dumps(payload, indent=2, ensure_ascii=False)
    elif isinstance(payload, list):
        structured = {list_key: payload}
        text = json.dumps(structured, indent=2, ensure_ascii=False)
    elif payload is None:
        if scalar_key:
            structured = {scalar_key: None}
            text = json.dumps(structured, indent=2, ensure_ascii=False)
        else:
            structured = None
            text = "null"
    elif scalar_key:
        structured = {scalar_key: payload}
        text = json.dumps(structured, indent=2, ensure_ascii=False)
    else:
        structured = {"value": payload}
        text = json.dumps(structured, indent=2, ensure_ascii=False)
    return ToolResult(content=[TextContent(type="text", text=text)], structured_content=structured)


@mcp.tool(name="list_api_routes", description="List WLJS API endpoint categories.")
@ascii_guard
async def list_api_routes() -> ToolResult:
    payload = await _client.list_api_routes()
    return _tool_result(payload, list_key="routes")


@mcp.tool(name="ready", description="Check WLJS API readiness state.")
@ascii_guard
async def ready() -> ToolResult:
    payload = await _client.ready()
    return _tool_result(payload)


@mcp.tool(name="list_notebook_routes", description="List notebook management endpoints.")
@ascii_guard
async def list_notebook_routes() -> ToolResult:
    payload = await _client.list_notebook_routes()
    return _tool_result(payload, list_key="routes")


@mcp.tool(name="list_notebooks", description="List all notebooks available to the WLJS API.")
@ascii_guard
async def list_notebooks() -> ToolResult:
    payload = await _client.list_notebooks()
    return _tool_result(payload, list_key="notebooks")


@mcp.tool(name="create_notebook", description="Initiate creation of a new notebook and return the request id.")
@ascii_guard
async def create_notebook() -> ToolResult:
    payload = await _client.create_notebook()
    if isinstance(payload, str):
        return _tool_result({"request_id": payload})
    return _tool_result(payload)


@mcp.tool(
    name="pull_created_notebook",
    description="Resolve a notebook request id to a notebook hash.",
)
@ascii_guard
async def pull_created_notebook(
    request_id: Annotated[str, "Notebook creation request UUID returned by create_notebook"],
) -> ToolResult:
    payload = await _client.pull_created_notebook(request_id)
    if isinstance(payload, str):
        return _tool_result({"request_id": request_id, "notebook_id": payload})
    return _tool_result(payload)


@mcp.tool(name="list_cell_routes", description="List cell management endpoints.")
@ascii_guard
async def list_cell_routes() -> ToolResult:
    payload = await _client.list_cell_routes()
    return _tool_result(payload, list_key="routes")


@mcp.tool(
    name="list_cells",
    description=(
        "List cells for a notebook hash. "
        f"{ASYNC_EVAL_HINT}"
    ),
)
@ascii_guard
async def list_cells(
    notebook_id: Annotated[str, "Notebook hash returned by pull_created_notebook"],
) -> ToolResult:
    payload = await _client.list_cells(notebook_id)
    return _tool_result(payload, list_key="cells")


@mcp.tool(
    name="get_cell",
    description=(
        "Fetch raw content for a cell hash. "
        f"{ASYNC_EVAL_HINT}"
    ),
)
@ascii_guard
async def get_cell(
    cell_id: Annotated[str, "Cell hash obtained from list_cells or related calls"],
) -> ToolResult:
    payload = await _client.get_cell(cell_id)
    if isinstance(payload, (dict, list)):
        return _tool_result(payload)
    return _tool_result({"cell_id": cell_id, "data": payload})


@mcp.tool(
    name="get_focused_cell",
    description=(
        "Return the focused cell metadata for a notebook hash. "
        f"{ASYNC_EVAL_HINT}"
    ),
)
@ascii_guard
async def get_focused_cell(
    notebook_id: Annotated[str, "Notebook hash to inspect for the focused cell"],
) -> ToolResult:
    payload = await _client.get_focused_cell(notebook_id)
    return _tool_result(payload)


@mcp.tool(
    name="set_cell",
    description=(
        "Update cell contents by hash. "
        f"{CELL_CONTENT_HINT}"
    ),
)
@ascii_guard
async def set_cell(
    cell_id: Annotated[str, "Cell hash to update"],
    data: Annotated[str, "New cell contents to store"],
) -> ToolResult:
    payload = await _client.set_cell(cell_id, data)
    if isinstance(payload, (dict, list)):
        structured = payload
    else:
        structured = {"cell_id": cell_id, "message": payload}
    return _tool_result(structured)


@mcp.tool(
    name="add_cell",
    description=(
        "Insert a new cell in a notebook, optionally after a reference cell. "
        f"{CELL_CONTENT_HINT}"
    ),
)
@ascii_guard
async def add_cell(
    notebook_id: Annotated[str, "Notebook hash to receive the new cell"],
    data: Annotated[str, "Initial contents for the new cell"],
    after_cell_id: Annotated[str | None, "Cell hash to insert after; append when omitted"] = None,
) -> ToolResult:
    payload = await _client.add_cell(notebook_id, data, after=after_cell_id)
    if isinstance(payload, (dict, list)):
        structured = payload
    else:
        structured = {
            "notebook_id": notebook_id,
            "after_cell_id": after_cell_id,
            "message": payload,
        }
    return _tool_result(structured)


def _cell_entries(payload: Any) -> list[dict[str, Any]]:
    if isinstance(payload, dict):
        candidates = (
            payload.get("cells")
            or payload.get("Cells")
            or payload.get("result")
            or payload.get("Result")
            or []
        )
    elif isinstance(payload, list):
        candidates = payload
    else:
        return []
    return [entry for entry in candidates if isinstance(entry, dict)]


def _cell_identifier(entry: dict[str, Any]) -> str | None:
    for key in ("Id", "id", "ExpressionUUID", "expression_uuid"):
        value = entry.get(key)
        if isinstance(value, str) and value:
            return value
    return None


@mcp.tool(
    name="add_cells_batch",
    description=(
        "Insert multiple cells sequentially. "
        f"{CELL_CONTENT_HINT} {ASYNC_EVAL_HINT}"
    ),
)
@ascii_guard
async def add_cells_batch(
    notebook_id: Annotated[str, "Notebook hash to receive the new cells"],
    cells: Annotated[
        list[Any],
        "List of cell specs: string content or dict with 'content' and optional 'after_cell_id'.",
    ],
) -> ToolResult:
    if not isinstance(cells, list) or not cells:
        raise McpError(
            ErrorData(code=-32602, message="The 'cells' parameter must be a non-empty list."),
        )

    initial_cells = await _client.list_cells(notebook_id)
    existing_entries = _cell_entries(initial_cells)
    known_ids = {cid for entry in existing_entries if (cid := _cell_identifier(entry))}

    results: list[dict[str, Any]] = []
    anchor: str | None = None

    for index, spec in enumerate(cells):
        if isinstance(spec, str):
            content = spec
            after_override = None
        elif isinstance(spec, dict):
            content = spec.get("content") or spec.get("data")
            after_override = spec.get("after_cell_id") or spec.get("after")
        else:
            raise McpError(
                ErrorData(code=-32602, message="Each cell specification must be a string or a mapping."),
            )

        if not isinstance(content, str) or not content.strip():
            raise McpError(
                ErrorData(code=-32602, message="Each cell specification must include non-empty content."),
            )

        after_cell_id = after_override if after_override else anchor
        add_payload = await _client.add_cell(notebook_id, content, after=after_cell_id)

        cells_payload = await _client.list_cells(notebook_id)
        new_entries = _cell_entries(cells_payload)
        new_id: str | None = None
        for entry in new_entries:
            candidate = _cell_identifier(entry)
            if candidate and candidate not in known_ids:
                known_ids.add(candidate)
                new_id = candidate
        if new_id is None and isinstance(after_override, str):
            new_id = after_override

        anchor = new_id or after_cell_id

        entry_result: dict[str, Any] = {
            "index": index,
            "content": content,
            "after_cell_id": after_cell_id,
            "cell_id": new_id,
        }
        if isinstance(add_payload, str):
            entry_result["message"] = add_payload
        else:
            entry_result["response"] = add_payload

        results.append(entry_result)

    structured = {
        "notebook_id": notebook_id,
        "results": results,
    }
    return _tool_result(structured)


@mcp.tool(
    name="set_cells_batch",
    description=(
        "Update multiple cells in place. "
        f"{CELL_CONTENT_HINT}"
    ),
)
@ascii_guard
async def set_cells_batch(
    cells: Annotated[
        list[Any],
        "List of cell specs: each requires 'cell_id' and new 'content' (or 'data').",
    ],
) -> ToolResult:
    if not isinstance(cells, list) or not cells:
        raise McpError(
            ErrorData(code=-32602, message="The 'cells' parameter must be a non-empty list."),
        )

    results: list[dict[str, Any]] = []
    for index, spec in enumerate(cells):
        if not isinstance(spec, dict):
            raise McpError(
                ErrorData(code=-32602, message="Each cell specification must be a mapping."),
            )
        cell_id = spec.get("cell_id") or spec.get("Cell")
        content = spec.get("content") or spec.get("data") or spec.get("Data")
        if not isinstance(cell_id, str) or not cell_id:
            raise McpError(ErrorData(code=-32602, message="Missing 'cell_id' for batch update."))
        if not isinstance(content, str) or not content.strip():
            raise McpError(ErrorData(code=-32602, message="Each cell update must include non-empty content."))

        payload = await _client.set_cell(cell_id, content)
        entry: dict[str, Any] = {
            "index": index,
            "cell_id": cell_id,
            "content": content,
        }
        if isinstance(payload, (dict, list)):
            entry["response"] = payload
        else:
            entry["message"] = payload
        results.append(entry)

    return _tool_result({"results": results})


@mcp.tool(name="delete_cells_batch", description="Delete multiple cells by their hashes.")
@ascii_guard
async def delete_cells_batch(
    cell_ids: Annotated[
        list[Any],
        "List of cell identifiers or mappings with a 'cell_id' key to remove.",
    ],
) -> ToolResult:
    if not isinstance(cell_ids, list) or not cell_ids:
        raise McpError(
            ErrorData(code=-32602, message="The 'cell_ids' parameter must be a non-empty list."),
        )

    results: list[dict[str, Any]] = []
    for index, spec in enumerate(cell_ids):
        if isinstance(spec, str):
            cell_id = spec
        elif isinstance(spec, dict):
            cell_id = spec.get("cell_id") or spec.get("Cell")
        else:
            raise McpError(
                ErrorData(code=-32602, message="Each delete entry must be a string or mapping."),
            )

        if not isinstance(cell_id, str) or not cell_id:
            raise McpError(ErrorData(code=-32602, message="Missing 'cell_id' for batch delete."))

        payload = await _client.delete_cell(cell_id)
        entry: dict[str, Any] = {
            "index": index,
            "cell_id": cell_id,
        }
        if isinstance(payload, (dict, list)):
            entry["response"] = payload
        else:
            entry["message"] = payload
        results.append(entry)

    return _tool_result({"results": results})


@mcp.tool(
    name="evaluate_cell",
    description=(
        "Trigger evaluation of a cell by hash. "
        f"{ASYNC_EVAL_HINT}"
    ),
)
@ascii_guard
async def evaluate_cell(
    cell_id: Annotated[str, "Cell hash to evaluate"],
) -> ToolResult:
    payload = await _client.evaluate_cell(cell_id)
    if isinstance(payload, (dict, list)):
        structured = payload
    else:
        structured = {"cell_id": cell_id, "message": payload}
    return _tool_result(structured)


@mcp.tool(
    name="delete_cell",
    description=(
        "Delete a cell by hash. "
        f"{ASYNC_EVAL_HINT}"
    ),
)
@ascii_guard
async def delete_cell(
    cell_id: Annotated[str, "Cell hash to delete"],
) -> ToolResult:
    payload = await _client.delete_cell(cell_id)
    if isinstance(payload, (dict, list)):
        structured = payload
    else:
        structured = {"cell_id": cell_id, "message": payload}
    return _tool_result(structured)


@mcp.tool(name="list_kernel_routes", description="List kernel management endpoints.")
@ascii_guard
async def list_kernel_routes() -> ToolResult:
    payload = await _client.list_kernel_routes()
    return _tool_result(payload, list_key="routes")


@mcp.tool(name="list_kernels", description="List kernels exposed by the WLJS runtime.")
@ascii_guard
async def list_kernels() -> ToolResult:
    payload = await _client.list_kernels()
    return _tool_result(payload, list_key="kernels")


@mcp.tool(name="get_kernel", description="Fetch kernel metadata by hash.")
@ascii_guard
async def get_kernel(
    kernel_hash: Annotated[str, "Kernel hash returned by list_kernels"],
) -> ToolResult:
    payload = await _client.get_kernel(kernel_hash)
    return _tool_result(payload)


@mcp.tool(name="restart_kernel", description="Restart a kernel by hash.")
@ascii_guard
async def restart_kernel(
    kernel_hash: Annotated[str, "Kernel hash to restart"],
) -> ToolResult:
    payload = await _client.restart_kernel(kernel_hash)
    if isinstance(payload, (dict, list)):
        structured = payload
    else:
        structured = {"kernel_hash": kernel_hash, "success": bool(payload)}
    return _tool_result(structured)


@mcp.tool(name="abort_kernel", description="Abort the current evaluation on a kernel.")
@ascii_guard
async def abort_kernel(
    kernel_hash: Annotated[str, "Kernel hash whose evaluation should be aborted"],
) -> ToolResult:
    payload = await _client.abort_kernel(kernel_hash)
    if isinstance(payload, (dict, list)):
        structured = payload
    else:
        structured = {"kernel_hash": kernel_hash, "success": bool(payload)}
    return _tool_result(structured)


@mcp.tool(
    name="list_transaction_routes",
    description="List transaction management endpoints.",
)
@ascii_guard
async def list_transaction_routes() -> ToolResult:
    payload = await _client.list_transaction_routes()
    return _tool_result(payload, list_key="routes")


@mcp.tool(
    name="create_transaction",
    description="Create a new WLJS transaction for kernel execution.",
)
@ascii_guard
async def create_transaction(
    kernel_hash: Annotated[str, "Kernel hash that will execute the code"],
    code: Annotated[str, "Wolfram Language source to evaluate"],
) -> ToolResult:
    payload = await _client.create_transaction(kernel_hash, code)
    if isinstance(payload, (dict, list)):
        structured = payload
    else:
        structured = {"kernel_hash": kernel_hash, "transaction_hash": str(payload)}
    return _tool_result(structured)


@mcp.tool(name="get_transaction", description="Fetch transaction status and results.")
@ascii_guard
async def get_transaction(
    transaction_hash: Annotated[str, "Transaction hash returned by create_transaction"],
) -> ToolResult:
    payload = await _client.get_transaction(transaction_hash)
    return _tool_result(payload)


@mcp.tool(name="list_transactions", description="List all transactions.")
@ascii_guard
async def list_transactions() -> ToolResult:
    payload = await _client.list_transactions()
    return _tool_result(payload, list_key="transactions")


@mcp.tool(name="delete_transaction", description="Delete a transaction by hash.")
@ascii_guard
async def delete_transaction(
    transaction_hash: Annotated[str, "Transaction hash to delete"],
) -> ToolResult:
    payload = await _client.delete_transaction(transaction_hash)
    if isinstance(payload, (dict, list)):
        structured = payload
    else:
        structured = {"transaction_hash": transaction_hash, "success": bool(payload)}
    return _tool_result(structured)


@mcp.tool(name="get_frontend_object", description="Fetch a frontend object by uid.")
@ascii_guard
async def get_frontend_object(
    uid: Annotated[str, "Frontend object UID to fetch"],
    kernel_hash: Annotated[str | None, "Kernel hash providing context for the object"] = None,
) -> ToolResult:
    payload = await _client.get_frontend_object(uid, kernel=kernel_hash)
    return _tool_result(payload)


@mcp.tool(name="list_extensions", description="List WLJS extensions and their versions.")
@ascii_guard
async def list_extensions() -> ToolResult:
    payload = await _client.list_extensions()
    return _tool_result(payload, list_key="extensions")


@mcp.tool(name="alpha_request", description="Proxy a query to Wolfram Alpha via WLJS.")
@ascii_guard
async def alpha_request(
    query: Annotated[str, "Natural language query for Wolfram Alpha"],
) -> ToolResult:
    payload = await _client.alpha_request(query)
    if isinstance(payload, (dict, list)):
        structured = payload
    else:
        structured = {"query": query, "result": payload}
    return _tool_result(structured)


if __name__ == "__main__":
    mcp.run()


__all__ = [
    "mcp",
    "list_api_routes",
    "ready",
    "list_notebook_routes",
    "list_notebooks",
    "create_notebook",
    "pull_created_notebook",
    "list_cell_routes",
    "list_cells",
    "get_cell",
    "get_focused_cell",
    "set_cell",
    "add_cell",
    "add_cells_batch",
    "evaluate_cell",
    "delete_cell",
    "list_kernel_routes",
    "list_kernels",
    "get_kernel",
    "restart_kernel",
    "abort_kernel",
    "list_transaction_routes",
    "create_transaction",
    "get_transaction",
    "list_transactions",
    "delete_transaction",
    "get_frontend_object",
    "list_extensions",
    "alpha_request",
]
