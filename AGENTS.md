# Repository Guidelines

## Project Structure & Module Organization
The runtime lives in `src/mathematica_mcp/`, with `server.py` exposing the FastMCP entry point, `wolfram.py` encapsulating HTTP tooling, and `config.py` holding pydantic-based settings. Tests reside in `tests/`, mixing mocked interactions and optional live calls in `test_mathematica_mcp.py`. Reference `mathematica-mcp-spec.md` for expected tool contracts and `TODO.md` for in-progress enhancements.

## Build, Test, and Development Commands
Use uv for environment management. Run `uv sync --extra dev` after dependency changes. Local stdio runs go through `uv run python -m mathematica_mcp`; the FastMCP CLI variant `uv run fastmcp run src/mathematica_mcp/server.py:mcp` mirrors production wiring. Exercise the HTTP transport with `uv run fastmcp run ... --transport http --port 8000`. Execute the full test suite via `uv run --extra dev pytest`, and target real Mathematica servers only with `uv run --extra dev pytest -k real_server`.

## Coding Style & Naming Conventions
The code base targets Python 3.11 with four-space indentation, type hints, and descriptive docstrings. Keep modules and functions `snake_case`, classes `PascalCase`, and exported constants uppercase. Avoid adding new global state; prefer dataclasses or Pydantic models for configuration. When expanding tools, follow the existing pattern of explicit literals (`FormatLiteral`) and structured `ToolResult` payloads.

## Testing Guidelines
Place new tests in `tests/` using `test_*.py` naming. Mock outbound HTTP with `httpx.AsyncClient` patches unless explicitly validating against a live bridge. Mark async tests with `pytest.mark.asyncio`. Integration scenarios should either reuse the `real_server` keyword or add a skip that detects unavailable endpoints. Extend coverage for both success and error paths, especially for new MCP error codes.

## Commit & Pull Request Guidelines
Commit messages should be imperative and scoped (e.g., `Add latex format guard`), with wrapped bodies explaining rationale and testing. Link issues or TODO items when applicable. Pull requests should describe behavior changes, highlight impacted environments or env vars, and include before/after traces or screenshots for UI-facing changes. Confirm tests with `uv run --extra dev pytest`; call out any skipped integration coverage.

## Configuration & Environment
Settings load from environment variables prefixed `MATHEMATICA_MCP_`, notably `MATHEMATICA_MCP_BASE_URL`, `MATHEMATICA_MCP_REQUEST_TIMEOUT_SECONDS`, and `MATHEMATICA_MCP_HEALTH_TIMEOUT_SECONDS`. Document adjustments to defaults in `README.md` and prefer raising informative `McpError`s when validation fails.
