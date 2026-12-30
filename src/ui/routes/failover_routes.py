"""The provider failover list: read it, replace it, and report what an approved order would do. Blocking work
runs in a thread. The list holds provider and model ids only, so the answer carries no key and no body."""
from __future__ import annotations

import asyncio

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import BaseRoute, Route

from src.errors import BridgeError
from src.ui.providers.failover_settings import load, save
from src.ui.providers.provider_ids import PROVIDERS, PROVIDER_LABELS
from src.ui.request_fields import json_body
from src.ui.sessions.failover import Destination, error_class


async def _call(work, *arguments):
    try:
        return await asyncio.to_thread(work, *arguments)
    except ValueError as error:
        raise BridgeError(400, str(error)) from None
    except OSError:
        raise BridgeError(503, "Unable to read or save the failover list.") from None


def _check_destination(item: object) -> Destination:
    """One row of the body: a known provider that is not FreeRouter, and a model id."""
    if not isinstance(item, dict) or set(item) - {"provider", "model"}:
        raise BridgeError(400, "Each destination needs a provider and a model.")
    provider, model = item.get("provider"), item.get("model")
    if provider not in ("codex", "openai"):
        # FreeRouter keeps its own routing, so it is never an approved destination.
        raise BridgeError(400, "Unsupported failover provider.")
    if not isinstance(model, str) or not model.strip() or len(model) > 200:
        raise BridgeError(400, "Each destination needs a model.")
    destination = Destination.of({"provider": provider, "model": model.strip()})
    if destination is None:
        raise BridgeError(400, "Invalid failover destination.")
    return destination


def _check_body(body: dict) -> tuple[bool, list[Destination]]:
    enabled = body.get("enabled")
    if not isinstance(enabled, bool):
        raise BridgeError(400, "enabled must be true or false.")
    rows = body.get("destinations")
    if not isinstance(rows, list) or len(rows) > 20:
        raise BridgeError(400, "destinations must be a list of at most 20 pairs.")
    return enabled, [_check_destination(item) for item in rows]


async def list_failover(request: Request) -> Response:
    saved = await _call(load)
    saved["providers"] = [{"id": provider_id, "label": PROVIDER_LABELS.get(provider_id, provider_id)}
                          for provider_id in PROVIDERS if provider_id in ("codex", "openai")]
    return JSONResponse(saved)


async def save_failover(request: Request) -> Response:
    body = await json_body(request, {"enabled", "destinations"})
    enabled, destinations = _check_body(body)
    saved = await _call(save, enabled, [row.__dict__ for row in destinations])
    saved["providers"] = [{"id": provider_id, "label": PROVIDER_LABELS.get(provider_id, provider_id)}
                          for provider_id in PROVIDERS if provider_id in ("codex", "openai")]
    return JSONResponse(saved)


async def classify(request: Request) -> Response:
    """What class a failure falls in, from its status and code. A hint for the form; it changes nothing."""
    body = await json_body(request, {"status", "code", "message"})
    status = body.get("status")
    if status is not None and (not isinstance(status, int) or isinstance(status, bool) or not 100 <= status <= 599):
        raise BridgeError(400, "status must be an HTTP status code.")
    code = body.get("code")
    if code is not None and not isinstance(code, str):
        raise BridgeError(400, "code must be a string.")
    message = body.get("message", "")
    if not isinstance(message, str):
        raise BridgeError(400, "message must be a string.")
    kind = error_class(status, code, message)
    return JSONResponse({"class": kind, "eligible": kind in {"transient", "quota"}})


def failover_routes() -> list[BaseRoute]:
    return [
        Route("/failover", list_failover),
        Route("/failover", save_failover, methods=["PUT"]),
        Route("/failover/classify", classify, methods=["POST"]),
    ]
