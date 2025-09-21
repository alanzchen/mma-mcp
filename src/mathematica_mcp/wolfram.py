"""HTTP client helpers for the WLJS Notebook API."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any
import asyncio
from urllib.parse import urljoin

import httpx
from fastmcp.exceptions import McpError
from mcp.types import ErrorData

from .config import settings


@dataclass(slots=True)
class WljsApiClient:
    """Thin async client for the WLJS API defined in ``openapi.yaml``."""

    base_url: str
    timeout: float

    def __post_init__(self) -> None:
        if not self.base_url.endswith("/"):
            self.base_url += "/"

    @classmethod
    def from_settings(cls) -> "WljsApiClient":
        return cls(base_url=str(settings.base_url), timeout=settings.request_timeout_seconds)

    def _url(self, path: str) -> str:
        return urljoin(self.base_url, path)

    async def _request(
        self,
        method: str,
        path: str,
        *,
        json_payload: dict[str, Any] | None = None,
        max_attempts: int = 10,
        backoff_base: float = 0.2,
    ) -> Any:
        url = self._url(path)
        request_kwargs: dict[str, Any] = {"method": method.upper(), "url": url}
        if json_payload is not None:
            request_kwargs["json"] = json_payload

        attempts = max(1, max_attempts)
        for attempt in range(attempts):
            try:
                async with httpx.AsyncClient(timeout=self.timeout) as client:
                    response = await client.request(**request_kwargs)
            except httpx.TimeoutException as exc:
                if attempt + 1 < attempts:
                    await asyncio.sleep(backoff_base * (2**attempt))
                    continue
                raise McpError(ErrorData(code=-32002, message="WLJS API request timed out.")) from exc
            except httpx.ConnectError as exc:
                if attempt + 1 < attempts:
                    await asyncio.sleep(backoff_base * (2**attempt))
                    continue
                raise McpError(
                    ErrorData(code=-32012, message=f"Unable to connect to WLJS API at {url}."),
                ) from exc
            except httpx.RequestError as exc:
                if attempt + 1 < attempts:
                    await asyncio.sleep(backoff_base * (2**attempt))
                    continue
                raise McpError(
                    ErrorData(code=-32012, message=f"HTTP request to WLJS API failed: {exc}"),
                ) from exc

            status = response.status_code
            if status == 404:
                raise McpError(
                    ErrorData(
                        code=-32012,
                        message=f"WLJS API endpoint '{path}' was not found (HTTP 404).",
                    ),
                )
            if 400 <= status < 500:
                message = _extract_error_message(response, f"WLJS API returned HTTP {status}.")
                raise McpError(ErrorData(code=-32602, message=message))
            if status >= 500:
                if attempt + 1 < attempts:
                    await asyncio.sleep(backoff_base * (2**attempt))
                    continue
                message = _extract_error_message(response, f"WLJS API returned HTTP {status}.")
                raise McpError(ErrorData(code=-32008, message=message))
            return _parse_body(response)

    async def list_api_routes(self) -> list[str]:
        return await self._request("GET", "/api/")

    async def ready(self) -> dict[str, Any]:
        result = await self._request("POST", "/api/ready/")
        if not isinstance(result, dict):
            raise McpError(ErrorData(code=-32008, message="WLJS API returned an invalid readiness payload."))
        return result

    async def list_notebook_routes(self) -> list[str]:
        return await self._request("POST", "/api/notebook/")

    async def list_notebooks(self) -> list[Any]:
        return await self._request("POST", "/api/notebook/list/")

    async def create_notebook(self) -> Any:
        return await self._request("POST", "/api/notebook/create/")

    async def pull_created_notebook(self, request_id: str) -> Any:
        payload = {"Id": request_id}
        return await self._request("POST", "/api/notebook/create/pull/", json_payload=payload)

    async def list_cell_routes(self) -> list[str]:
        return await self._request("POST", "/api/notebook/cells/")

    async def list_cells(self, notebook_id: str) -> list[Any]:
        payload = {"Notebook": notebook_id}
        return await self._request("POST", "/api/notebook/cells/list/", json_payload=payload)

    async def get_cell(self, cell_id: str) -> Any:
        payload = {"Cell": cell_id}
        return await self._request("POST", "/api/notebook/cells/get/", json_payload=payload)

    async def get_focused_cell(self, notebook_id: str) -> Any:
        payload = {"Notebook": notebook_id}
        return await self._request("POST", "/api/notebook/cells/focused/", json_payload=payload)

    async def set_cell(self, cell_id: str, data: str) -> Any:
        payload = {"Cell": cell_id, "Data": data}
        return await self._request("POST", "/api/notebook/cells/set/", json_payload=payload)

    async def add_cell(self, notebook_id: str, data: str, *, after: str | None = None) -> Any:
        payload: dict[str, Any] = {"Notebook": notebook_id, "Data": data}
        if after:
            payload["After"] = after
        return await self._request("POST", "/api/notebook/cells/add/", json_payload=payload)

    async def evaluate_cell(self, cell_id: str) -> Any:
        payload = {"Cell": cell_id}
        return await self._request("POST", "/api/notebook/cells/evaluate/", json_payload=payload)

    async def delete_cell(self, cell_id: str) -> Any:
        payload = {"Cell": cell_id}
        return await self._request("POST", "/api/notebook/cells/delete/", json_payload=payload)

    async def list_kernel_routes(self) -> list[str]:
        return await self._request("POST", "/api/kernels/")

    async def list_kernels(self) -> list[Any]:
        return await self._request("POST", "/api/kernels/list/")

    async def get_kernel(self, kernel_hash: str) -> Any:
        payload = {"Hash": kernel_hash}
        return await self._request("POST", "/api/kernels/get/", json_payload=payload)

    async def restart_kernel(self, kernel_hash: str) -> Any:
        payload = {"Hash": kernel_hash}
        return await self._request("POST", "/api/kernels/restart/", json_payload=payload)

    async def abort_kernel(self, kernel_hash: str) -> Any:
        payload = {"Hash": kernel_hash}
        return await self._request("POST", "/api/kernels/abort/", json_payload=payload)

    async def list_transaction_routes(self) -> list[str]:
        return await self._request("POST", "/api/transactions/")

    async def create_transaction(self, kernel_hash: str, code: str) -> Any:
        payload = {"Kernel": kernel_hash, "Data": code}
        return await self._request("POST", "/api/transactions/create/", json_payload=payload)

    async def get_transaction(self, transaction_hash: str) -> Any:
        payload = {"Hash": transaction_hash}
        return await self._request("POST", "/api/transactions/get/", json_payload=payload)

    async def list_transactions(self) -> list[Any]:
        return await self._request("POST", "/api/transactions/list/")

    async def delete_transaction(self, transaction_hash: str) -> Any:
        payload = {"Hash": transaction_hash}
        return await self._request("POST", "/api/transactions/delete/", json_payload=payload)

    async def get_frontend_object(self, uid: str, *, kernel: str | None = None) -> Any:
        payload: dict[str, Any] = {"UId": uid}
        if kernel:
            payload["Kernel"] = kernel
        return await self._request("POST", "/api/frontendobjects/get/", json_payload=payload)

    async def list_extensions(self) -> list[Any]:
        return await self._request("POST", "/api/extensions/list/")

    async def alpha_request(self, query: str) -> Any:
        payload = {"Query": query}
        return await self._request("POST", "/api/alphaRequest/", json_payload=payload)


def _extract_error_message(response: httpx.Response, default: str) -> str:
    try:
        data = response.json()
    except ValueError:
        text = response.text.strip()
        return text or default

    if isinstance(data, str):
        return data or default
    if isinstance(data, dict):
        for key in ("message", "Message", "error", "Error", "detail", "Detail"):
            value = data.get(key)
            if isinstance(value, str) and value:
                return value
    if data is None:
        return default
    return str(data)


def _parse_body(response: httpx.Response) -> Any:
    if not response.content:
        return None
    content_type = response.headers.get("content-type", "")
    if "application/json" in content_type:
        return response.json()
    try:
        return response.json()
    except ValueError:
        return response.text


async def check_health(timeout: float | None = None) -> bool:
    probe_timeout = timeout or settings.health_timeout_seconds
    client = WljsApiClient(base_url=str(settings.base_url), timeout=probe_timeout)
    try:
        payload = await client.ready()
    except McpError:
        return False
    ready_flag = payload.get("ReadyQ") if isinstance(payload, dict) else None
    return bool(ready_flag)


__all__ = ["WljsApiClient", "check_health"]
