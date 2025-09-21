"""HTTP client helpers for talking to the Wolfram web API."""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import Any, Literal

import httpx
from fastmcp.exceptions import McpError
from fastmcp.tools.tool import ToolResult
from mcp.types import ErrorData, ImageContent, TextContent

from .config import settings

logger = logging.getLogger(__name__)

FormatLiteral = Literal["text", "latex", "mathematica"]

FORMAT_TO_FORM = {
    "text": "OutputForm",
    "latex": "TeXForm",
    "mathematica": "InputForm",
}


@dataclass(slots=True)
class ParsedResult:
    """Normalized response payload from the Wolfram web API."""

    result_type: str
    value: Any
    mime_type: str | None
    raw_payload: dict[str, Any]


def build_expression(code: str, fmt: FormatLiteral) -> str:
    """Wrap user code with the requested Mathematica formatting."""
    formatter = FORMAT_TO_FORM[fmt]
    stripped = code.strip()
    if not stripped:
        raise McpError(
            ErrorData(code=-32602, message="The 'code' parameter must not be empty."),
        )

    # Use Block to avoid leaking definitions while standardizing the context path.
    return (
        "Block[{ $ContextPath = {\"System`\"} }, "
        f"ToString[Evaluate[({stripped})], {formatter}]]"
    )


async def execute(code: str, fmt: FormatLiteral) -> ToolResult:
    """Execute a Mathematica expression through the Wolfram web server."""
    expression = build_expression(code, fmt)
    try:
        async with httpx.AsyncClient(timeout=settings.request_timeout_seconds) as client:
            response = await client.get(str(settings.base_url), params={"exp": expression})
            logger.debug("Sent Mathematica request: %s", response.request.url)
    except httpx.TimeoutException as exc:
        raise McpError(
            ErrorData(code=-32002, message="Mathematica web server request timed out."),
        ) from exc
    except httpx.ConnectError as exc:
        raise McpError(
            ErrorData(code=-32012, message="Unable to connect to Mathematica web server at localhost:3000."),
        ) from exc
    except httpx.RequestError as exc:
        raise McpError(
            ErrorData(code=-32012, message=f"HTTP request to Mathematica web server failed: {exc}"),
        ) from exc

    if response.status_code == 404:
        raise McpError(
            ErrorData(code=-32012, message="Mathematica web server endpoint '/api' was not found (HTTP 404)."),
        )

    if response.status_code >= 500:
        raise McpError(
            ErrorData(
                code=-32008,
                message=(
                    "Mathematica evaluation failed with server error "
                    f"HTTP {response.status_code}: {response.text.strip()}"
                ),
            ),
        )

    try:
        parsed = _parse_response(response)
    except ValueError as exc:
        raise McpError(
            ErrorData(code=-32008, message=str(exc)),
        ) from exc

    try:
        return _to_tool_result(parsed, fmt)
    except ValueError as exc:
        raise McpError(
            ErrorData(code=-32008, message=str(exc)),
        ) from exc


def _parse_response(response: httpx.Response) -> ParsedResult:
    """Parse and normalize the Wolfram server response."""
    raw_text = response.text.strip()

    if not raw_text:
        raise ValueError("Mathematica web server returned an empty response.")

    payload = _load_payload(response, raw_text)

    if not isinstance(payload, dict):
        return ParsedResult(
            result_type="text",
            value=payload,
            mime_type=None,
            raw_payload={"result": payload, "success": True},
        )

    # Detect error flags in the payload before processing further.
    if isinstance(payload.get("success"), bool) and not payload["success"]:
        message = payload.get("error") or "Mathematica evaluation failed."
        raise ValueError(str(message))

    if payload.get("error") and not payload.get("result"):
        raise ValueError(str(payload["error"]))

    result_type = str(payload.get("type") or payload.get("format") or "text")
    mime_type = payload.get("mimeType")
    value: Any = payload.get("result")

    if value is None:
        # Some servers may return the processed value in "content" instead of "result".
        if "content" in payload:
            value = payload["content"]
        else:
            value = raw_text

    return ParsedResult(result_type=result_type, value=value, mime_type=mime_type, raw_payload=payload)


def _load_payload(response: httpx.Response, fallback_text: str) -> dict[str, Any]:
    """Attempt to decode the response body as JSON, falling back to text."""
    content_type = response.headers.get("content-type", "")
    if "application/json" in content_type:
        return response.json()

    try:
        return response.json()
    except (ValueError, json.JSONDecodeError):
        # Treat plain text as a JSON payload wrapper
        return {"type": "text", "result": fallback_text, "success": True}


def _to_tool_result(parsed: ParsedResult, fmt: FormatLiteral) -> ToolResult:
    """Convert a parsed response into a ToolResult."""
    structured: dict[str, Any] = {
        "type": parsed.result_type,
        "format": fmt,
    }

    if parsed.mime_type:
        structured["mimeType"] = parsed.mime_type

    if parsed.result_type == "image":
        base64_data = _normalize_image_value(parsed.value)
        structured["result"] = base64_data
        content = [
            ImageContent(type="image", data=base64_data, mimeType=parsed.mime_type or "image/png"),
        ]
        return ToolResult(content=content, structured_content=structured)

    text_value = _normalize_text_value(parsed.value)
    structured["result"] = text_value
    content = [TextContent(type="text", text=text_value)]
    return ToolResult(content=content, structured_content=structured)


def _normalize_image_value(value: Any) -> str:
    if isinstance(value, str):
        return value

    if isinstance(value, (bytes, bytearray)):
        import base64

        return base64.b64encode(value).decode("ascii")

    raise ValueError(f"Unexpected image payload type: {type(value).__name__}")


def _normalize_text_value(value: Any) -> str:
    if isinstance(value, str):
        return value

    try:
        return json.dumps(value, ensure_ascii=False)
    except (TypeError, ValueError):
        return str(value)


async def check_health(timeout: float | None = None) -> bool:
    """Perform a lightweight request to verify the web server is reachable."""
    probe_timeout = timeout or settings.health_timeout_seconds
    try:
        async with httpx.AsyncClient(timeout=probe_timeout) as client:
            response = await client.get(str(settings.base_url), params={"exp": "1"})
            logger.debug("Health check status: %s", response.status_code)
            return response.status_code == 200
    except httpx.RequestError as exc:
        logger.debug("Health check failed: %s", exc)
        return False
