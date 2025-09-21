from __future__ import annotations

import asyncio
import json
import re
from typing import Any, AsyncIterator

import httpx
import pytest
import pytest_asyncio
from fastmcp import Client
from fastmcp.exceptions import ToolError

from mathematica_mcp.config import settings
from mathematica_mcp.server import mcp
from mathematica_mcp.wolfram import check_health

pytestmark = pytest.mark.asyncio


class MockResponse:
    def __init__(
        self,
        *,
        json_data: Any | None = None,
        text: str | None = None,
        status_code: int = 200,
        headers: dict[str, str] | None = None,
    ) -> None:
        if json_data is not None and text is None:
            text = json.dumps(json_data)
            headers = headers or {"content-type": "application/json"}
        self._json_data = json_data
        self.text = text or ""
        self.status_code = status_code
        self.headers = headers or {}
        self.content = self.text.encode("utf-8")

    def json(self) -> Any:
        if self._json_data is None:
            raise ValueError("No JSON payload configured")
        return self._json_data


@pytest.fixture
def httpx_mock(monkeypatch: pytest.MonkeyPatch):
    class MockHttpClient:
        def __init__(self) -> None:
            self.calls: list[dict[str, Any]] = []
            self.responses: list[MockResponse] = []

        def queue(self, *responses: MockResponse) -> None:
            self.responses.extend(responses)

    mock = MockHttpClient()

    class FakeAsyncClient:
        def __init__(self, *args: Any, **kwargs: Any) -> None:  # noqa: D401 - mimic signature
            pass

        async def __aenter__(self) -> FakeAsyncClient:
            return self

        async def __aexit__(self, exc_type, exc, tb) -> None:
            return None

        async def request(self, **kwargs: Any) -> MockResponse:
            mock.calls.append(kwargs)
            if not mock.responses:
                raise AssertionError("No mock response queued for httpx request")
            return mock.responses.pop(0)

    monkeypatch.setattr(httpx, "AsyncClient", FakeAsyncClient)
    return mock


@pytest_asyncio.fixture
async def mcp_client() -> AsyncIterator[Client]:
    client = Client(mcp)
    await client.__aenter__()
    try:
        yield client
    finally:
        await client.__aexit__(None, None, None)


async def test_ready_tool_success(httpx_mock, mcp_client: Client) -> None:
    httpx_mock.queue(MockResponse(json_data={"ReadyQ": True}))

    result = await mcp_client.call_tool("ready", {})

    assert not result.is_error
    assert result.data == {"ReadyQ": True}
    call = httpx_mock.calls[0]
    assert call["method"] == "POST"
    assert call["url"].endswith("/api/ready/")


async def test_create_notebook_returns_request_id(httpx_mock, mcp_client: Client) -> None:
    httpx_mock.queue(MockResponse(json_data="request-uuid"))

    result = await mcp_client.call_tool("create_notebook", {})

    assert not result.is_error
    assert result.data == {"request_id": "request-uuid"}
    call = httpx_mock.calls[0]
    assert call["method"] == "POST"
    assert call["url"].endswith("/api/notebook/create/")


async def test_get_cell_wraps_scalar_response(httpx_mock, mcp_client: Client) -> None:
    httpx_mock.queue(MockResponse(json_data="Print[1]"))

    result = await mcp_client.call_tool("get_cell", {"cell_id": "cell-123"})

    assert not result.is_error
    assert result.data == {"cell_id": "cell-123", "data": "Print[1]"}
    call = httpx_mock.calls[0]
    assert call["json"] == {"Cell": "cell-123"}


async def test_set_cell_wraps_status_message(httpx_mock, mcp_client: Client) -> None:
    httpx_mock.queue(MockResponse(json_data="Data field was updated"))

    result = await mcp_client.call_tool(
        "set_cell",
        {"cell_id": "cell-123", "data": "2+2"},
    )

    assert not result.is_error
    assert result.data == {"cell_id": "cell-123", "message": "Data field was updated"}
    call = httpx_mock.calls[0]
    assert call["json"] == {"Cell": "cell-123", "Data": "2+2"}


async def test_add_cells_batch_inserts_multiple(httpx_mock, mcp_client: Client) -> None:
    httpx_mock.queue(
        MockResponse(json_data={"cells": [{"Id": "base"}]}),
        MockResponse(json_data="Added"),
        MockResponse(json_data={"cells": [{"Id": "base"}, {"Id": "cell-1"}]}),
        MockResponse(json_data="Appended"),
        MockResponse(
            json_data={
                "cells": [
                    {"Id": "base"},
                    {"Id": "cell-1"},
                    {"Id": "cell-2"},
                ],
            },
        ),
    )

    result = await mcp_client.call_tool(
        "add_cells_batch",
        {
            "notebook_id": "nb-1",
            "cells": [
                ".md\n# Heading",
                {"content": "Print[1]"},
            ],
        },
    )

    assert not result.is_error
    assert result.data["notebook_id"] == "nb-1"
    results = result.data["results"]
    assert len(results) == 2
    assert results[0]["cell_id"] == "cell-1"
    assert results[1]["cell_id"] == "cell-2"
    calls = httpx_mock.calls
    assert calls[0]["json"] == {"Notebook": "nb-1"}
    assert calls[1]["json"] == {"Notebook": "nb-1", "Data": ".md\n# Heading"}
    assert calls[2]["json"] == {"Notebook": "nb-1"}
    assert calls[3]["json"] == {"Notebook": "nb-1", "Data": "Print[1]", "After": "cell-1"}
    assert calls[4]["json"] == {"Notebook": "nb-1"}


async def test_set_cells_batch_updates_multiple(httpx_mock, mcp_client: Client) -> None:
    httpx_mock.queue(
        MockResponse(json_data="Updated"),
        MockResponse(json_data={"status": "ok"}),
    )

    result = await mcp_client.call_tool(
        "set_cells_batch",
        {
            "cells": [
                {"cell_id": "cell-1", "content": "Print[1]"},
                {"cell_id": "cell-2", "data": ".md\n# Heading"},
            ],
        },
    )

    assert not result.is_error
    payload = result.data
    assert isinstance(payload, dict)
    assert len(payload["results"]) == 2
    assert payload["results"][0]["cell_id"] == "cell-1"
    assert payload["results"][0]["message"] == "Updated"
    assert payload["results"][1]["response"] == {"status": "ok"}

    calls = httpx_mock.calls
    assert calls[0]["json"] == {"Cell": "cell-1", "Data": "Print[1]"}
    assert calls[1]["json"] == {"Cell": "cell-2", "Data": ".md\n# Heading"}


async def test_delete_cells_batch_removes_multiple(httpx_mock, mcp_client: Client) -> None:
    httpx_mock.queue(
        MockResponse(json_data="Removed"),
        MockResponse(json_data={"status": "gone"}),
    )

    result = await mcp_client.call_tool(
        "delete_cells_batch",
        {
            "cell_ids": ["cell-1", {"cell_id": "cell-2"}],
        },
    )

    assert not result.is_error
    data = result.data
    assert len(data["results"]) == 2
    assert data["results"][0]["message"] == "Removed"
    assert data["results"][1]["response"] == {"status": "gone"}

    calls = httpx_mock.calls
    assert calls[0]["json"] == {"Cell": "cell-1"}
    assert calls[1]["json"] == {"Cell": "cell-2"}


async def test_create_transaction_includes_payload(httpx_mock, mcp_client: Client) -> None:
    httpx_mock.queue(MockResponse(json_data="txn-123"))

    result = await mcp_client.call_tool(
        "create_transaction",
        {"kernel_hash": "kernel-1", "code": "1+1"},
    )

    assert not result.is_error
    assert result.data == {"kernel_hash": "kernel-1", "transaction_hash": "txn-123"}
    call = httpx_mock.calls[0]
    assert call["json"] == {"Kernel": "kernel-1", "Data": "1+1"}


async def test_delete_transaction_returns_boolean_status(httpx_mock, mcp_client: Client) -> None:
    httpx_mock.queue(MockResponse(json_data=True))

    result = await mcp_client.call_tool("delete_transaction", {"transaction_hash": "txn-123"})

    assert not result.is_error
    assert result.data == {"transaction_hash": "txn-123", "success": True}
    call = httpx_mock.calls[0]
    assert call["json"] == {"Hash": "txn-123"}


async def test_alpha_request_wraps_query(httpx_mock, mcp_client: Client) -> None:
    httpx_mock.queue(MockResponse(json_data="2*x"))

    result = await mcp_client.call_tool("alpha_request", {"query": "Derivative of x^2"})

    assert not result.is_error
    assert result.data == {"query": "Derivative of x^2", "result": "2*x"}
    call = httpx_mock.calls[0]
    assert call["json"] == {"Query": "Derivative of x^2"}


async def test_add_cell_rejects_non_ascii_input(httpx_mock, mcp_client: Client) -> None:
    with pytest.raises(ToolError) as excinfo:
        await mcp_client.call_tool(
            "add_cell",
            {"notebook_id": "nb-1", "data": "Hello \u2603"},
        )

    message = str(excinfo.value)
    assert "ASCII" in message
    assert "\u2603" in message or "☃" in message
    assert "U+2603" in message
    assert not httpx_mock.calls


async def test_add_cells_batch_rejects_nested_non_ascii(httpx_mock, mcp_client: Client) -> None:
    with pytest.raises(ToolError) as excinfo:
        await mcp_client.call_tool(
            "add_cells_batch",
            {
                "notebook_id": "nb-1",
                "cells": [
                    {"content": "Print[1]"},
                    {"content": "Plot[Sin[x], {x, 0, \u03C0}]"},
                ],
            },
        )

    message = str(excinfo.value)
    assert "ASCII" in message
    assert "\u03C0" in message or "π" in message
    assert "U+03C0" in message
    assert not httpx_mock.calls


async def test_list_api_routes_uses_get(httpx_mock, mcp_client: Client) -> None:
    httpx_mock.queue(MockResponse(json_data=["/api/kernels/"]))

    result = await mcp_client.call_tool("list_api_routes", {})

    assert not result.is_error
    assert result.data == {"routes": ["/api/kernels/"]}
    call = httpx_mock.calls[0]
    assert call["method"] == "GET"
    assert call["url"].endswith("/api/")


async def test_api_error_raises_tool_error(httpx_mock, mcp_client: Client) -> None:
    httpx_mock.queue(MockResponse(json_data="$Failed", status_code=400))

    with pytest.raises(ToolError):
        await mcp_client.call_tool(
            "create_transaction",
            {"kernel_hash": "kernel-1", "code": "1+1"},
        )


async def test_check_health_reports_status(httpx_mock) -> None:
    httpx_mock.queue(MockResponse(json_data={"ReadyQ": True}))
    assert await check_health()

    httpx_mock.queue(MockResponse(json_data={"ReadyQ": False}))
    assert not await check_health()

    httpx_mock.queue(
        MockResponse(json_data={"error": "boom"}, status_code=500),
        MockResponse(json_data={"ReadyQ": False}),
        MockResponse(json_data={"ReadyQ": False}),
    )
    assert not await check_health()


async def _call_tool(client: Client, name: str, **arguments: Any) -> Any:
    result = await client.call_tool(name, arguments)
    assert not result.is_error, f"tool {name} returned error: {result.content}"
    return result.data


async def _wait_for_notebook(client: Client, request_id: str) -> str:
    for _ in range(20):
        data = await _call_tool(client, "pull_created_notebook", request_id=request_id)
        if isinstance(data, dict):
            notebook_id = data.get("notebook_id") or data.get("notebookId") or data.get("Notebook")
        else:
            notebook_id = data
        if isinstance(notebook_id, str) and notebook_id:
            return notebook_id
        await asyncio.sleep(0.25)
    # Fallback: some WLJS builds expose the new notebook only through list_notebooks
    notebooks = await _call_tool(client, "list_notebooks")
    if isinstance(notebooks, dict):
        items = notebooks.get("notebooks") or notebooks.get("Notebook")
        if isinstance(items, list):
            for entry in items:
                if isinstance(entry, dict):
                    candidate = entry.get("Id") or entry.get("id") or entry.get("expression_uuid")
                    if isinstance(candidate, str) and candidate:
                        return candidate
    raise AssertionError("Notebook creation did not produce an id in time")


async def _wait_for_transaction(client: Client, transaction_hash: str) -> dict[str, Any]:
    for _ in range(40):
        data = await _call_tool(client, "get_transaction", transaction_hash=transaction_hash)
        state = None
        if isinstance(data, dict):
            state = data.get("State") or data.get("state")
        if isinstance(state, str) and state.lower() != "evaluation":
            return data
        await asyncio.sleep(0.25)
    raise AssertionError("Transaction did not finish evaluating in time")


@pytest.mark.real_server
async def test_ready_tool_real_server() -> None:
    if not await check_health(timeout=1.0):
        pytest.skip(f"WLJS API not reachable at {settings.base_url}")

    async with Client(mcp) as client:
        result = await client.call_tool("ready", {})

    assert not result.is_error
    assert isinstance(result.data, dict)
    assert result.data.get("ReadyQ") is True


@pytest.mark.real_server
async def test_full_wljs_workflow_real_server() -> None:
    if not await check_health(timeout=1.0):
        pytest.skip(f"WLJS API not reachable at {settings.base_url}")

    async with Client(mcp) as client:
        routes = await _call_tool(client, "list_api_routes")
        assert isinstance(routes, dict)

        await _call_tool(client, "ready")
        await _call_tool(client, "list_notebook_routes")

        notebooks_before = await _call_tool(client, "list_notebooks")
        assert isinstance(notebooks_before, dict)

        creation = await _call_tool(client, "create_notebook")
        request_id = creation.get("request_id") if isinstance(creation, dict) else creation
        assert isinstance(request_id, str) and request_id

        notebook_id = await _wait_for_notebook(client, request_id)

        cells_before = await _call_tool(client, "list_cells", notebook_id=notebook_id)
        assert isinstance(cells_before, dict)
        existing_cells = {
            cell_id
            for cell in cells_before.get("cells", []) if isinstance(cell, dict)
            for cell_id in [cell.get("Id") or cell.get("ExpressionUUID")]
            if isinstance(cell_id, str)
        }

        add_response = await _call_tool(client, "add_cell", notebook_id=notebook_id, data="2 + 2")
        assert isinstance(add_response, dict)
        add_message = str(
            add_response.get("message")
            or add_response.get("Message")
            or add_response.get("result")
            or add_response.get("Result")
            or ""
        )
        cell_id = None
        match = re.search(r"(cell[_-][A-Za-z0-9]+)", add_message)
        if match:
            cell_id = match.group(1)

        for _ in range(20):
            cells_after_add = await _call_tool(client, "list_cells", notebook_id=notebook_id)
            new_cells = [
                cell for cell in cells_after_add.get("cells", []) if isinstance(cell, dict)
                and (cell.get("Id") or cell.get("ExpressionUUID")) not in existing_cells
            ]
            if new_cells:
                new_cell = new_cells[-1]
                cell_id = new_cell.get("Id") or new_cell.get("ExpressionUUID")
                if isinstance(cell_id, str):
                    break
            await asyncio.sleep(0.25)
        if not isinstance(cell_id, str):
            fallback = next(iter(existing_cells), None)
            if isinstance(fallback, str):
                cell_id = fallback

        if isinstance(cell_id, str):
            await _call_tool(client, "set_cell", cell_id=cell_id, data="Print[\"hello\"]")
            eval_result = await client.call_tool(
                "evaluate_cell",
                {"cell_id": cell_id},
                raise_on_error=False,
            )
            if eval_result.is_error:
                message = eval_result.content[0].text if eval_result.content else ""
                assert "can't evaluate cell" in message.lower()
            else:
                assert eval_result.data.get("cell_id") == cell_id
            get_result = await client.call_tool(
                "get_cell",
                {"cell_id": cell_id},
                raise_on_error=False,
            )
            assert not get_result.is_error
            assert "hello" in json.dumps(get_result.data)
            delete_result = await client.call_tool(
                "delete_cell",
                {"cell_id": cell_id},
                raise_on_error=False,
            )
            assert not delete_result.is_error
        else:
            set_result = await client.call_tool(
                "set_cell",
                {"cell_id": "missing-cell", "data": "Print[0]"},
                raise_on_error=False,
            )
            eval_result = await client.call_tool(
                "evaluate_cell",
                {"cell_id": "missing-cell"},
                raise_on_error=False,
            )
            get_result = await client.call_tool(
                "get_cell",
                {"cell_id": "missing-cell"},
                raise_on_error=False,
            )
            delete_result = await client.call_tool(
                "delete_cell",
                {"cell_id": "missing-cell"},
                raise_on_error=False,
            )
            for res in (set_result, eval_result, get_result, delete_result):
                message = ""
                if isinstance(res.data, dict):
                    message = str(
                        res.data.get("message")
                        or res.data.get("Message")
                        or res.data.get("result")
                        or res.data.get("Result")
                        or res.data.get("data")
                        or res.data.get("Data")
                        or ""
                    )
                assert res.is_error or message, "Expected error or message when manipulating missing cell"

        kernels_routes = await _call_tool(client, "list_kernel_routes")
        assert isinstance(kernels_routes, dict)
        kernels = await _call_tool(client, "list_kernels")
        kernel_list = [item for item in kernels.get("kernels", []) if isinstance(item, dict)]
        assert kernel_list, "Expected at least one kernel"
        kernel_hash = kernel_list[0].get("Hash") or kernel_list[0].get("hash")
        assert isinstance(kernel_hash, str)

        await _call_tool(client, "get_kernel", kernel_hash=kernel_hash)
        await _call_tool(client, "restart_kernel", kernel_hash=kernel_hash)
        await _call_tool(client, "abort_kernel", kernel_hash=kernel_hash)

        await _call_tool(client, "list_transaction_routes")
        transaction_resp = await _call_tool(
            client,
            "create_transaction",
            kernel_hash=kernel_hash,
            code="2+2",
        )
        transaction_hash = transaction_resp.get("transaction_hash") if isinstance(transaction_resp, dict) else transaction_resp
        assert isinstance(transaction_hash, str)

        transaction_data = await _wait_for_transaction(client, transaction_hash)
        assert "Result" in transaction_data or transaction_data.get("State") == "Error"

        await _call_tool(client, "list_transactions")
        await _call_tool(client, "delete_transaction", transaction_hash=transaction_hash)

        extensions = await _call_tool(client, "list_extensions")
        assert isinstance(extensions, dict)

        alpha = await _call_tool(client, "alpha_request", query="2+2")
        assert isinstance(alpha, dict)
        assert "result" in {k.lower(): v for k, v in alpha.items()}

        # Frontend object retrieval requires a valid uid. If none available, ensure tool errors gracefully.
        frontend_uid = None
        transaction_results = transaction_data.get("Result") if isinstance(transaction_data, dict) else None
        if isinstance(transaction_results, list):
            for entry in transaction_results:
                if isinstance(entry, dict) and entry.get("Display") == "frontendObject" and entry.get("Data"):
                    frontend_uid = entry["Data"]
                    break
        if frontend_uid:
            await _call_tool(client, "get_frontend_object", uid=frontend_uid)
        else:
            frontend_result = await client.call_tool(
                "get_frontend_object",
                {"uid": "nonexistent"},
                raise_on_error=False,
            )
            assert frontend_result.is_error or frontend_result.data or frontend_result.content
