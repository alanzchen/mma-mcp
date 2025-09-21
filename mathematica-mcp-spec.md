# Mathematica MCP Server Specification (server.m Integration)

## Overview

The Mathematica MCP server bridges MCP JSON-RPC transport with a Wolfram Language web service powered by the `server.m` script. The Python layer focuses on protocol handling, tool definitions, and error translation while the Wolfram Language runtime owns all notebook‑mutation logic. The default deployment runs entirely on `localhost` and communicates over HTTP.

- **Transport:** JSON-RPC over STDIO (default) or HTTP via FastMCP.
- **Components:**
  - FastMCP server (`src/mathematica_mcp/server.py`) implemented in Python.
  - Wolfram Language HTTP server (`server.m`) which exposes evaluation and notebook helpers.
- **Security model:** Local-only by default; the bridge executes arbitrary Wolfram Language code.

---

## 1) HTTP Integration Surface

### 1.1 Base URL Handling

- `MATHEMATICA_MCP_BASE_URL` points at the evaluation endpoint (defaults to `http://localhost:3000/api`).
- Notebook helper endpoints are derived from the same origin (`http://localhost:3000`) by replacing the trailing path segment.
- All requests are issued with configurable timeouts (see `settings.request_timeout_seconds`).

### 1.2 Endpoint Summary (provided by `server.m`)

| Path | Method | Query Parameters | Description |
| ---- | ------ | ---------------- | ----------- |
| `/api` | GET | `exp` | Evaluate arbitrary Wolfram Language expression, returning text/image payloads. |
| `/listNotebooks` | GET | – | Return an array of `<NotebookObject, NotebookUUID>` pairs for open notebooks. |
| `/createNotebook` | GET | – | Create a new notebook and return its handle/UUID. |
| `/insertCell` | GET | `notebookUUID`, `afterCellUUID`, `content` | Insert an input cell after a reference cell. |
| `/updateCell` | GET | `notebookUUID`, `cellUUID`, `content` | Replace the contents of an existing cell. |
| `/deleteCell` | GET | `notebookUUID`, `cellUUID` | Remove a cell from the notebook. |
| `/evaluateCell` | GET | `notebookUUID`, `cellUUID` | Ask the front end to evaluate the targeted cell. |
| `/exportNotebookJSON` | GET | `notebookUUID` | Export notebook cells (metadata + plaintext) as JSON. |

All endpoints respond with HTTP `200 OK` on success. Mutation endpoints return a simple status string (e.g. `"Inserted"`, `"Updated"`); failures surface a descriptive string such as `"Notebook not found"` which is propagated as a tool error by the MCP layer.

---

## 2) MCP Tool Surface

Each MCP tool wraps one of the HTTP endpoints. Structured JSON is returned to the client alongside human-readable content blocks.

### 2.1 `execute_mathematica`

- **Params:** `{ "code": string, "format": "text" | "latex" | "mathematica" }`
- **Description:** Sends `code` to `/api?exp=...` after applying the desired output formatting.
- **Result:**
  ```json
  {
    "type": "text",
    "format": "text",
    "result": "4"
  }
  ```
  (or image content when the response type is `"image"`).
- **Errors:**
  - `-32002` when the HTTP request times out.
  - `-32012` when the endpoint is unreachable or missing.
  - `-32008` when the payload indicates an evaluation failure.

### 2.2 `list_notebooks`

- **Params:** none
- **Result:**
  ```json
  {
    "success": true,
    "notebooks": [
      {"notebook_object": "NotebookObject[123]", "notebook_uuid": "uuid-123"}
    ]
  }
  ```

### 2.3 `create_notebook`

- **Params:** none
- **Result:**
  ```json
  {
    "success": true,
    "notebook": {
      "notebook_object": "NotebookObject[abc]",
      "notebook_uuid": "uuid-abc"
    }
  }
  ```

### 2.4 `insert_cell_after`

- **Params:** `{ "notebook_uuid": string, "after_cell_uuid": string, "content": string }`
- **Result:** `{ "success": true, "status": "Inserted", ... }`
- **Errors:** `-32008` with the response text if the notebook or reference cell cannot be resolved.

### 2.5 `update_cell`

- **Params:** `{ "notebook_uuid": string, "cell_uuid": string, "content": string }`
- **Result:** `{ "success": true, "status": "Updated", ... }`
- **Errors:** same as above; the Wolfram response text is promoted to the MCP error message.

### 2.6 `delete_cell`

- **Params:** `{ "notebook_uuid": string, "cell_uuid": string }`
- **Result:** `{ "success": true, "status": "Deleted", ... }`

### 2.7 `execute_cell`

- **Params:** `{ "notebook_uuid": string, "cell_uuid": string }`
- **Result:** `{ "success": true, "status": "Evaluated", ... }`

### 2.8 `export_notebook_json`

- **Params:** `{ "notebook_uuid": string }`
- **Result:**
  ```json
  {
    "success": true,
    "notebook_uuid": "uuid-123",
    "cells": [
      {"ExpressionUUID": "cell-1", "Content": "1+1", ...}
    ]
  }
  ```

---

## 3) Error Model

| Code | Label | Notes |
| ---- | ------ | ----- |
| `-32602` | `InvalidParams` | Input validation (e.g. empty code) handled by Python layer. |
| `-32002` | `Timeout` | HTTP request exceeded `request_timeout_seconds`. |
| `-32008` | `EvaluationFailed` | Wolfram server returned a failure string or an unexpected payload. |
| `-32012` | `WebServerUnavailable` | Connection errors or missing endpoints. |

Textual failures from the Wolfram server (e.g. `"Notebook not found"`) are wrapped in a `-32008` error to surface the message directly to the caller.

---

## 4) Transport Notes

- **STDIO:** Default FastMCP transport; ideal for embedding inside local tooling. One request is processed at a time.
- **HTTP:** Optional FastMCP HTTP transport (`fastmcp run ... --transport http`). Keep the listener bound to `127.0.0.1` unless additional security (auth/TLS) is added.

---

## 5) Implementation Highlights

- `_http_get` centralises timeout handling and error translation for all helper endpoints.
- `_parse_json_payload` guards against empty or malformed responses from the server.
- `_expect_message` understands the simple string responses produced by mutation endpoints and raises `McpError` when an unexpected message is returned.
- Notebook identifiers are normalised to snake_case keys before being surfaced to MCP clients.

---

## 6) Testing Strategy

- Mocked tests patch `httpx.AsyncClient` to provide deterministic responses for all tools.
- Integration tests retain the existing `execute_mathematica` real-server probe; notebook helper endpoints can be exercised manually when `server.m` is running.
- New tests cover success and error cases for notebook mutations to ensure textual failures propagate correctly.

