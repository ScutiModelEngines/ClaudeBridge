"""FreeModels upstream gateway: opens router chat requests, records limits and route outcomes."""
from __future__ import annotations

import asyncio
import time
from typing import Any

import anyio
import httpx

from src import freemodels_registry as registry_module
from src.errors import BridgeError
from src.freemodels_cooldown import _cooldown_until, _error_code_strings, _is_exhaustion, _rate_error
from src.freemodels_wire import _base_url, _elapsed_ms, _find_router, _parse_json, _read_limited


class RouteGateway:
    """HTTP gateway over one Registry: opens chat requests and records route outcomes."""

    def __init__(self, registry, http: httpx.AsyncClient) -> None:
        self.registry = registry
        self._http = http

    async def open_chat(self, evidence: registry_module.RouteEvidence, payload: dict[str, Any],
                        timeout: float | None = None) -> httpx.Response:
        route = evidence.key
        label = route.router
        router = await asyncio.to_thread(_find_router, route.router)
        if router is None:
            raise BridgeError(503, f"The {label} connection is not saved.", final=True)
        if (registry_module.connection_fingerprint(router) != evidence.connection_fingerprint
                or evidence.free_verified_until <= time.time()):
            raise BridgeError(409, f"The {label} connection no longer has current free-route verification.", final=True)
        url = f"{_base_url(router.url)}/v1/chat/completions"
        headers = {"authorization": f"Bearer {router.key}", "accept": "text/event-stream",
                   "user-agent": "claude-bridge/0.1.0"}
        kwargs: dict[str, Any] = {"json": payload, "headers": headers}
        if timeout is not None:
            kwargs["timeout"] = httpx.Timeout(timeout)
        try:
            request = self._http.build_request("POST", url, **kwargs)
        except (ValueError, TypeError, RecursionError, httpx.InvalidURL):
            raise BridgeError(400, "The FreeModels request could not be encoded.", final=True) from None
        try:
            response = await self._http.send(request, stream=True)
        except httpx.HTTPError as error:
            raise BridgeError(502, f"The {label} connection did not answer ({type(error).__name__}).") from None
        if response.status_code == 200:
            return response
        try:
            if response.is_redirect or 300 <= response.status_code < 400:
                raise BridgeError(502, f"The {label} connection redirects. Set the final URL.", final=True)
            data = _parse_json(await _read_limited(response))
            if _is_exhaustion(response.status_code, data):
                raise _rate_error(route.router, _cooldown_until(response.headers, data, time.time()))
            if response.status_code in (401, 403):
                raise BridgeError(response.status_code, f"The {label} connection refused the request.", final=True)
            if 400 <= response.status_code < 500:
                if "context_length_exceeded" in _error_code_strings(data):
                    raise BridgeError(400, "prompt is too long: The selected FreeModels route rejected the context.",
                                      final=True)
                status = response.status_code if response.status_code in (400, 404, 413) else 400
                raise BridgeError(status, f"The {label} route rejected the request (HTTP {response.status_code}).",
                                  final=True)
            raise BridgeError(502, f"The {label} connection failed (HTTP {response.status_code}).")
        finally:
            with anyio.CancelScope(shield=True):
                await response.aclose()

    async def open_message(self, evidence: registry_module.RouteEvidence, payload: dict, started: float
                           ) -> httpx.Response:
        try:
            return await self.open_chat(evidence, payload)
        except BridgeError as error:
            await self.record_limit(evidence.key, error)
            if error.status in (401, 403, 429, 502):
                await self.safe_record_chat(evidence.key, False, None, _elapsed_ms(started))
            raise

    def stream_error(self, route: registry_module.RouteKey, error: BridgeError,
                     chunk: dict, headers: httpx.Headers) -> BridgeError:
        if _is_exhaustion(error.status, chunk):
            return _rate_error(route.router, _cooldown_until(headers, chunk, time.time()))
        return error

    async def record_limit(self, route: registry_module.RouteKey, error: BridgeError) -> None:
        until = getattr(error, "cooldown_until", None)
        if until is not None:
            await self.apply_cooldown(route, until)

    async def apply_cooldown(self, route: registry_module.RouteKey, until: float) -> None:
        try:
            await self.registry.cooldown(route, until=until)
        except (OSError, ValueError):
            pass
        finally:
            self.registry.invalidate_discovery()

    async def safe_record_chat(self, route: registry_module.RouteKey, passed: bool,
                               first_ms: float | None, total_ms: float | None) -> None:
        try:
            await self.registry.record_chat(route, passed=passed, first_ms=first_ms, total_ms=total_ms)
        except Exception:
            pass
        finally:
            self.registry.invalidate_discovery()
