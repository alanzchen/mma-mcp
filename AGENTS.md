# Repository Guidelines

## Project Structure & Module Organization
The runtime lives in `src/mathematica_mcp/`, with `server.py` exposing the FastMCP entry point, `wolfram.py` encapsulating HTTP tooling, and `config.py` holding pydantic-based settings. Tests reside in `tests/`, mixing mocked interactions and optional live calls in `test_mathematica_mcp.py`. Reference `mathematica-mcp-spec.md` for expected tool contracts and `TODO.md` for in-progress enhancements. A WLJS API reference checkout lives under `external/wljs-api` (Git submodule tracking the `base` branch) and should be kept in sync via `git submodule update --remote` when upstream changes land.

## Build, Test, and Development Commands
Use uv for environment management. Run `uv sync --extra dev` after dependency changes. Local stdio runs go through `uv run python -m mathematica_mcp`; the FastMCP CLI variant `uv run fastmcp run src/mathematica_mcp/server.py:mcp` mirrors production wiring. Exercise the HTTP transport with `uv run fastmcp run ... --transport http --port 8000`. Execute the full test suite via `uv run --extra dev pytest`, and run real WLJS integration coverage with `uv run --extra dev pytest -m real_server` once a live bridge is available.

## Coding Style & Naming Conventions
The code base targets Python 3.11 with four-space indentation, type hints, and descriptive docstrings. Keep modules and functions `snake_case`, classes `PascalCase`, and exported constants uppercase. Avoid adding new global state; prefer dataclasses or Pydantic models for configuration. When expanding tools, follow the existing pattern of structured `ToolResult` payloads and provide descriptive annotations for every MCP parameter. Cell-oriented tools should include the WLJS content hint (`.md`, `.latex`, `.mermaid` prefixes) and note that evaluation is asynchronous.

## Testing Guidelines
Place new tests in `tests/` using `test_*.py` naming. Mock outbound HTTP with `httpx.AsyncClient` patches unless explicitly validating against a live bridge. Mark async tests with `pytest.mark.asyncio`. Integration scenarios should either reuse the `real_server` keyword or add a skip that detects unavailable endpoints. Extend coverage for both success and error paths, especially for new MCP error codes and features such as `add_cells_batch` (exercise both happy-path insertion and identifier discovery).

## Commit & Pull Request Guidelines
Commit messages should be imperative and scoped (e.g., `Add latex format guard`), with wrapped bodies explaining rationale and testing. Link issues or TODO items when applicable. Pull requests should describe behavior changes, highlight impacted environments or env vars, and include before/after traces or screenshots for UI-facing changes. Confirm tests with `uv run --extra dev pytest`; call out any skipped integration coverage.

## Configuration & Environment
Settings load from environment variables prefixed `MATHEMATICA_MCP_`, notably `MATHEMATICA_MCP_BASE_URL`, `MATHEMATICA_MCP_REQUEST_TIMEOUT_SECONDS`, and `MATHEMATICA_MCP_HEALTH_TIMEOUT_SECONDS`. Document adjustments to defaults in `README.md` and prefer raising informative `McpError`s when validation fails. Cell helpers should poll `list_cells` after mutations to surface WLJS-assigned IDs; reuse `_cell_entries` / `_cell_identifier` helpers when adding new batching or reconciliation flows.
