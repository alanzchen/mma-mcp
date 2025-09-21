# WLJS MCP Server Specification

## Overview

The MCP server mirrors the WLJS Notebook API documented in [`openapi.yaml`](openapi.yaml). The Python layer is responsible for:

- Translating MCP tool calls into HTTP requests against the WLJS API
- Normalising structured responses for downstream agents
- Converting transport errors into deterministic MCP error codes

The runtime is designed for local usage: STDIO transport by default with an optional FastMCP HTTP transport. All HTTP calls go through a thin `WljsApiClient` wrapper located in `src/mathematica_mcp/wolfram.py`.

---

## 1) HTTP Integration

### 1.1 Base URL

- `MATHEMATICA_MCP_BASE_URL` points at the WLJS API root (default `http://127.0.0.1:20560`).
- Paths from `openapi.yaml` are appended verbatim using `urljoin`, so either `http://host:port` or `http://host:port/api` works.

### 1.2 Request Handling

- All requests are executed via `httpx.AsyncClient` with the timeout configured by `settings.request_timeout_seconds`.
- Scalar request arguments are converted into the camel-cased JSON body expected by the WLJS service (e.g. `cell_id` → `{ "Cell": "..." }`).
- Responses are parsed as JSON whenever possible; empty bodies resolve to `None`.
- Lists and scalar responses are wrapped into dictionaries before returning to FastMCP so that `ToolResult.structured_content` remains a mapping.

### 1.3 Error Mapping

| HTTP Failure | MCP Code | Description |
| --- | --- | --- |
| Timeout | `-32002` | WLJS API did not respond within the configured timeout |
| Connection / DNS / transport error | `-32012` | WLJS API host unreachable |
| 404 Not Found | `-32012` | Endpoint missing (path drift, server misconfiguration) |
| 4xx (except 404) | `-32602` | Input validation / bad request; body propagated when present |
| ≥ 500 | `-32008` | Server-side failure; body propagated when present |

---

## 2) MCP Tool Surface

All tools live in `src/mathematica_mcp/server.py`. Each tool delegates to `WljsApiClient` and uses `_tool_result` to create structured responses. Lists are wrapped with domain-specific keys (`routes`, `notebooks`, `cells`, `kernels`, `transactions`, `extensions`). Scalar responses are wrapped with descriptive keys (`request_id`, `notebook_id`, `transaction_hash`, `message`, `success`).

| Tool | WLJS Endpoint | Payload shape | Structured response |
| --- | --- | --- | --- |
| `ready` | `POST /api/ready/` | none | `{ "ReadyQ": bool }`
| `list_api_routes` | `GET /api/` | none | `{ "routes": [...] }`
| `list_notebook_routes` | `POST /api/notebook/` | none | `{ "routes": [...] }`
| `list_notebooks` | `POST /api/notebook/list/` | none | `{ "notebooks": [...] }`
| `create_notebook` | `POST /api/notebook/create/` | none | `{ "request_id": str }`
| `pull_created_notebook` | `POST /api/notebook/create/pull/` | `{ "Id": str }` | `{ "request_id": str, "notebook_id": str }`
| `list_cell_routes` | `POST /api/notebook/cells/` | none | `{ "routes": [...] }`
| `list_cells` | `POST /api/notebook/cells/list/` | `{ "Notebook": str }` | `{ "cells": [...] }`
| `get_cell` | `POST /api/notebook/cells/get/` | `{ "Cell": str }` | Scalar → `{ "cell_id": str, "data": str }`
| `get_focused_cell` | `POST /api/notebook/cells/focused/` | `{ "Notebook": str }` | WLJS payload |
| `set_cell` | `POST /api/notebook/cells/set/` | `{ "Cell": str, "Data": str }` | Scalar → `{ "cell_id": str, "message": str }`
| `add_cell` | `POST /api/notebook/cells/add/` | `{ "Notebook": str, "Data": str, "After"?: str }` | Scalar → `{ "notebook_id": str, "after_cell_id": str | None, "message": str }`
| `evaluate_cell` | `POST /api/notebook/cells/evaluate/` | `{ "Cell": str }` | Scalar → `{ "cell_id": str, "message": str }`
| `delete_cell` | `POST /api/notebook/cells/delete/` | `{ "Cell": str }` | Scalar → `{ "cell_id": str, "message": str }`
| `list_kernel_routes` | `POST /api/kernels/` | none | `{ "routes": [...] }`
| `list_kernels` | `POST /api/kernels/list/` | none | `{ "kernels": [...] }`
| `get_kernel` | `POST /api/kernels/get/` | `{ "Hash": str }` | WLJS payload |
| `restart_kernel` | `POST /api/kernels/restart/` | `{ "Hash": str }` | Scalar → `{ "kernel_hash": str, "success": bool }`
| `abort_kernel` | `POST /api/kernels/abort/` | `{ "Hash": str }` | Scalar → `{ "kernel_hash": str, "success": bool }`
| `list_transaction_routes` | `POST /api/transactions/` | none | `{ "routes": [...] }`
| `create_transaction` | `POST /api/transactions/create/` | `{ "Kernel": str, "Data": str }` | Scalar → `{ "kernel_hash": str, "transaction_hash": str }`
| `get_transaction` | `POST /api/transactions/get/` | `{ "Hash": str }` | WLJS payload |
| `list_transactions` | `POST /api/transactions/list/` | none | `{ "transactions": [...] }`
| `delete_transaction` | `POST /api/transactions/delete/` | `{ "Hash": str }` | Scalar → `{ "transaction_hash": str, "success": bool }`
| `get_frontend_object` | `POST /api/frontendobjects/get/` | `{ "UId": str, "Kernel"?: str }` | WLJS payload |
| `list_extensions` | `POST /api/extensions/list/` | none | `{ "extensions": [...] }`
| `alpha_request` | `POST /api/alphaRequest/` | `{ "Query": str }` | Scalar → `{ "query": str, "result": str }`

---

## 3) Convenience Helpers

`wolfram.py` exports `check_health`, which reuses `ready()` and returns `True` only when `ReadyQ` evaluates truthy. No other cross-endpoint orchestration is performed; higher-level flows (e.g. picking a kernel and polling transactions) are left to downstream agents.

---

## 4) Testing Strategy

- Tests live in `tests/test_mathematica_mcp.py` and patch `httpx.AsyncClient` to provide deterministic responses.
- Every tool exercised in the suite verifies both the JSON payload sent to the WLJS API and the wrapped `ToolResult` structure.
- Error handling is validated by returning mocked 4xx/5xx responses and asserting the resulting `ToolError` or `check_health` fallback.

---

## 5) Future Enhancements

- Provide a helper tool that combines kernel discovery, transaction submission, and result polling to emulate the classic REPL.
- Surface WLJS schema metadata (e.g. cell display types) in structured outputs for richer client rendering.
- Add live integration tests gated behind an opt-in marker once a public WLJS bridge is available.
