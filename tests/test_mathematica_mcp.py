from __future__ import annotations

import json
from typing import Any, AsyncIterator

import httpx
import pytest
import pytest_asyncio
from fastmcp import Client
from fastmcp.exceptions import ToolError

from mathematica_mcp.config import settings
from mathematica_mcp.server import mcp

pytestmark = pytest.mark.asyncio


def _decode_api_string(text: str) -> Any:
    stripped = text.strip()
    if not stripped:
        return stripped
    try:
        value = json.loads(stripped)
    except json.JSONDecodeError:
        return stripped
    if isinstance(value, str):
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            return value
    return value


async def _ensure_server_alive() -> None:
    try:
        async with httpx.AsyncClient(timeout=3.0) as client:
            response = await client.get(str(settings.base_url), params={"exp": "1"})
    except httpx.RequestError as exc:  # pragma: no cover - skipped when offline
        pytest.skip(f"Mathematica web server not reachable at {settings.base_url}: {exc}")

    if response.status_code != 200:
        pytest.skip(
            f"Mathematica web server at {settings.base_url} returned status {response.status_code}",
        )


@pytest_asyncio.fixture(scope="module")
async def mcp_client() -> AsyncIterator[Client]:
    await _ensure_server_alive()
    client = Client(mcp)
    await client.__aenter__()
    try:
        yield client
    finally:
        await client.__aexit__(None, None, None)


@pytest_asyncio.fixture
async def notebook(mcp_client: Client) -> AsyncIterator[dict[str, Any]]:
    result = await mcp_client.call_tool("create_notebook", {})
    assert not result.is_error
    notebook_data = _decode_api_string(result.content[0].text)
    assert isinstance(notebook_data, dict)
    yield notebook_data

    notebook_object = notebook_data.get("NotebookObject") or notebook_data.get("notebook_object")
    if not notebook_object:
        return
    close_code = f"NotebookClose[{notebook_object}]"
    try:
        await mcp_client.call_tool(
            "execute_mathematica",
            {"code": close_code, "format": "mathematica"},
        )
    except ToolError:  # pragma: no cover - best effort cleanup
        pass


async def test_execute_mathematica_returns_text(mcp_client: Client) -> None:
    result = await mcp_client.call_tool(
        "execute_mathematica",
        {"code": "2 + 2", "format": "text"},
    )

    assert not result.is_error
    assert result.data == {"type": "text", "format": "text", "result": "4"}
    assert result.content[0].type == "text"
    assert result.content[0].text.strip() == "4"


async def test_list_notebooks_roundtrip(mcp_client: Client) -> None:
    result = await mcp_client.call_tool("list_notebooks", {})
    assert not result.is_error

    payload = _decode_api_string(result.content[0].text)
    assert isinstance(payload, list)
    assert all(isinstance(item, dict) for item in payload)


async def test_notebook_cell_workflow(mcp_client: Client, notebook: dict[str, Any]) -> None:
    notebook_uuid = (
        notebook.get("ExpressionUUID")
        or notebook.get("expression_uuid")
        or notebook.get("notebook_uuid")
    )
    assert notebook_uuid
    notebook_object = notebook.get("NotebookObject") or notebook.get("notebook_object")

    notebooks_result = await mcp_client.call_tool("list_notebooks", {})
    notebooks_payload = _decode_api_string(notebooks_result.content[0].text)
    assert isinstance(notebooks_payload, list)
    listed_ids = {
        item.get("ExpressionUUID")
        for item in notebooks_payload
        if isinstance(item, dict)
    }
    assert notebook_uuid in listed_ids

    export_before = await mcp_client.call_tool(
        "export_notebook_json",
        {"notebook_uuid": notebook_uuid},
    )
    initial_cells = _decode_api_string(export_before.content[0].text)
    assert isinstance(initial_cells, list)

    if not initial_cells and notebook_object:
        seed_code = f"NotebookWrite[{notebook_object}, Cell[\"Seed from MCP\", \"Input\"]];"
        seed_result = await mcp_client.call_tool(
            "execute_mathematica",
            {"code": seed_code, "format": "mathematica"},
        )
        assert not seed_result.is_error
        export_before = await mcp_client.call_tool(
            "export_notebook_json",
            {"notebook_uuid": notebook_uuid},
        )
        initial_cells = _decode_api_string(export_before.content[0].text)
        assert isinstance(initial_cells, list)

    initial_ids = {
        cell.get("ExpressionUUID")
        for cell in initial_cells
        if isinstance(cell, dict)
    }
    initial_ids.discard(None)
    anchor_uuid = initial_cells[-1].get("ExpressionUUID") if initial_cells else ""

    insert_result = await mcp_client.call_tool(
        "insert_cell_after",
        {
            "notebook_uuid": notebook_uuid,
            "after_cell_uuid": anchor_uuid,
            "content": "Print[\"Hello from MCP\"]",
        },
    )
    assert not insert_result.is_error
    assert insert_result.content[0].text.strip().strip('"') == "Inserted"

    export_after_insert = await mcp_client.call_tool(
        "export_notebook_json",
        {"notebook_uuid": notebook_uuid},
    )
    after_cells = _decode_api_string(export_after_insert.content[0].text)
    assert isinstance(after_cells, list)
    new_cells = {
        cell.get("ExpressionUUID"): cell
        for cell in after_cells
        if isinstance(cell, dict) and cell.get("ExpressionUUID") not in initial_ids
    }
    new_cells.pop(None, None)
    assert len(new_cells) == 1
    inserted_uuid, inserted_cell = next(iter(new_cells.items()))
    assert "Hello from MCP" in inserted_cell.get("Content", "")

    update_result = await mcp_client.call_tool(
        "update_cell",
        {
            "notebook_uuid": notebook_uuid,
            "cell_uuid": inserted_uuid,
            "content": "2 + 2",
        },
    )
    assert not update_result.is_error
    assert update_result.content[0].text.strip().strip('"') == "Updated"

    export_after_update = await mcp_client.call_tool(
        "export_notebook_json",
        {"notebook_uuid": notebook_uuid},
    )
    updated_cells_payload = _decode_api_string(export_after_update.content[0].text)
    assert isinstance(updated_cells_payload, list)
    updated_cells = {
        cell.get("ExpressionUUID"): cell
        for cell in updated_cells_payload
        if isinstance(cell, dict)
    }
    assert updated_cells[inserted_uuid]["Content"].strip().startswith("2 + 2")

    delete_result = await mcp_client.call_tool(
        "delete_cell",
        {"notebook_uuid": notebook_uuid, "cell_uuid": inserted_uuid},
    )
    assert not delete_result.is_error
    assert delete_result.content[0].text.strip().strip('"') == "Deleted"

    export_after_delete = await mcp_client.call_tool(
        "export_notebook_json",
        {"notebook_uuid": notebook_uuid},
    )
    final_cells_payload = _decode_api_string(export_after_delete.content[0].text)
    assert isinstance(final_cells_payload, list)
    final_cell_ids = {
        cell.get("ExpressionUUID")
        for cell in final_cells_payload
        if isinstance(cell, dict)
    }
    assert inserted_uuid not in final_cell_ids
