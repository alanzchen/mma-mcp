# Mathematica MCP Server

This project implements a [Model Context Protocol](https://modelcontextprotocol.io/) server that proxies Wolfram Language evaluations through a local Mathematica web API. A companion Wolfram Language script (`server.m`) hosts the HTTP endpoints; the Python server focuses on MCP transport, tool surface, and error handling. The code is built with [FastMCP](https://gofastmcp.com/) and managed by [uv](https://docs.astral.sh/uv/) for reproducible Python tooling.

## Features

- `execute_mathematica` proxies arbitrary Wolfram Language code to the `/api` endpoint with flexible output formatting (text, LaTeX, InputForm)
- Notebook tooling (`list_notebooks`, `create_notebook`, `insert_cell_after`, `update_cell`, `delete_cell`, `execute_cell`, `export_notebook_json`) delegates to the HTTP helpers exposed by `server.m`
- All tools surface rich MCP content blocks with structured JSON metadata for downstream agents
- Connectivity, timeout, and evaluation failures map to deterministic JSON-RPC error codes for fast diagnosis
- Reusable `check_health` helper verifies the Mathematica bridge before expensive work begins

## Prerequisites

- Python managed via uv (see `pyproject.toml` for the pinned toolchain)
- A local Mathematica kernel running `server.m` (or equivalent) which exposes:
  - `GET /api?exp=<expression>` for raw evaluation
  - Helper endpoints such as `/listNotebooks`, `/createNotebook`, `/updateCell`, etc.
  - Default URL base `http://localhost:3000` with evaluation endpoint at `http://localhost:3000/api`

## Setup

```bash
uv sync --extra dev
```

## Running the Server

The server defaults to the stdio transport which works well for local MCP clients:

```bash
uv run python -m mathematica_mcp
```

Following the FastMCP quickstart pattern you can also run via the CLI:

```bash
uv run fastmcp run src/mathematica_mcp/server.py:mcp
```

To expose the HTTP transport instead of stdio:

```bash
uv run fastmcp run src/mathematica_mcp/server.py:mcp --transport http --port 8000
```

## Claude Desktop Integration

Claude Desktop can load this server over the STDIO transport. Follow the [FastMCP Claude Desktop guide](https://gofastmcp.com/integrations/claude-desktop) and adapt the commands below to point at your local checkout.

1. Make sure the FastMCP CLI is available (`pip install fastmcp` or `uv tool install fastmcp`).
2. From the project root, install the server into Claude Desktop:

   ```bash
   fastmcp install claude-desktop src/mathematica_mcp/server.py:mcp \
     --with fastmcp \
     --with httpx \
     --with pydantic-settings
   ```

   The `--with` flags ensure Claude Desktop creates an isolated environment with the packages the server needs. Add more dependencies if you extend the project.
3. Restart Claude Desktop completely. A hammer icon (🔨) in the composer indicates the MCP tools loaded successfully.
4. Open a chat with Claude and run a test call, e.g. `execute_mathematica` with `2 + 2`, to verify the connection.

> Tip: you can instead maintain a `fastmcp.json` file alongside this project and pass it to `fastmcp install claude-desktop fastmcp.json` for declarative dependency and environment management.

If the Mathematica HTTP bridge is not listening on the default `http://localhost:3000/api`, set the `MATHEMATICA_MCP_BASE_URL` environment variable in Claude Desktop's MCP configuration. The server derives the sibling notebook endpoints from this base URL automatically.


## Configuration

Environment variables prefixed with `MATHEMATICA_MCP_` allow for runtime customization:

| Variable | Default | Description |
| --- | --- | --- |
| `MATHEMATICA_MCP_BASE_URL` | `http://localhost:3000/api` | Full URL to the Mathematica evaluation endpoint (`/api`) |
| `MATHEMATICA_MCP_REQUEST_TIMEOUT_SECONDS` | `10.0` | Request timeout when calling the web server |
| `MATHEMATICA_MCP_HEALTH_TIMEOUT_SECONDS` | `3.0` | Timeout used for lightweight health checks |

## Development Notes

- See `mathematica-mcp-spec.md` for the implementation specification.
- `TODO.md` tracks outstanding work items and planned enhancements.
- `AGENT.md` documents the Codex agent context for this repository.

## Testing

We ship both mocked and live FastMCP client tests. The mocked tests use an in-memory client alongside patched `httpx.AsyncClient` to guarantee deterministic results, while the live test talks to a Mathematica web server on `localhost:3000` when available.

```bash
# run the full suite
uv run --extra dev pytest

# run only integration tests against a running Mathematica server
uv run --extra dev pytest -k real_server
```

If the Mathematica web server is unreachable, the integration test is automatically skipped.
