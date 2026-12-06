"""Minimal MCP client for the HAI control plane (streamable HTTP).

The gate asks the *running* control plane, not a copy of its files: when the
control plane is down the write has to be blocked. Every transport problem is
raised as ControlPlaneError so the caller can fail closed.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
from typing import Any


class ControlPlaneError(RuntimeError):
    """The control plane could not be reached or did not answer."""


def call_tool(
    url: str,
    name: str,
    arguments: dict[str, Any],
    *,
    token: str | None = None,
    timeout: float = 10.0,
) -> dict[str, Any]:
    """Call one tool on the control plane and return its parsed JSON payload.

    Raises ControlPlaneError when the control plane is unreachable, answers too
    late, or returns something that is not a JSON object.
    """
    try:
        raw = asyncio.run(_call(url, name, arguments, token=token, timeout=timeout))
    except ControlPlaneError:
        raise
    except Exception as exc:  # noqa: BLE001 - every transport error must fail closed
        raise ControlPlaneError(_describe(exc)) from exc

    try:
        payload = json.loads(raw)
    except (TypeError, ValueError) as exc:
        raise ControlPlaneError(f"control plane returned a non-JSON payload: {exc}") from exc
    if not isinstance(payload, dict):
        raise ControlPlaneError("control plane returned a non-object payload")
    return payload


def _describe(exc: BaseException) -> str:
    """One readable line per cause (exception groups are flattened)."""
    if isinstance(exc, BaseExceptionGroup):
        return "; ".join(_describe(inner) for inner in exc.exceptions)
    return f"{type(exc).__name__}: {exc}"


async def _call(
    url: str,
    name: str,
    arguments: dict[str, Any],
    *,
    token: str | None,
    timeout: float,
) -> str:
    from mcp import ClientSession

    headers = {"Authorization": f"Bearer {token}"} if token else None
    async with _streamable_client(url, headers, timeout) as (read, write, _):
        async with ClientSession(read, write) as session:
            await session.initialize()
            result = await asyncio.wait_for(
                session.call_tool(name, arguments),
                timeout=timeout + 2,
            )
            texts = [block.text for block in result.content if getattr(block, "type", "") == "text"]
            if not texts:
                raise ControlPlaneError("control plane returned no text content")
            return texts[0]


def _streamable_client(url: str, headers: dict[str, str] | None, timeout: float):
    """Streamable-HTTP transport, across the supported mcp versions."""
    try:
        from mcp.client.streamable_http import streamable_http_client
    except ImportError:  # mcp < 1.28: only the older name exists
        from mcp.client.streamable_http import streamablehttp_client

        @contextlib.asynccontextmanager
        async def _legacy():
            async with streamablehttp_client(url, headers=headers, timeout=timeout) as streams:
                yield streams

        return _legacy()

    import httpx

    @contextlib.asynccontextmanager
    async def _current():
        async with httpx.AsyncClient(
            headers=headers,
            timeout=httpx.Timeout(timeout, read=timeout),
        ) as client:
            async with streamable_http_client(url, http_client=client) as streams:
                yield streams

    return _current()
