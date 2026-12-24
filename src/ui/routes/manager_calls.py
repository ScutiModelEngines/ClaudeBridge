"""Session lookups and calls whose failures become HTTP errors."""
from __future__ import annotations

from collections.abc import Awaitable
from typing import TYPE_CHECKING, TypeVar

from starlette.requests import Request

from src.errors import BridgeError

if TYPE_CHECKING:
    from src.ui.sessions.session import Session
    from src.ui.sessions.session_manager import SessionManager

T = TypeVar("T")


def session_of(manager: SessionManager, request: Request) -> Session:
    session = manager.get(request.path_params["id"])
    if session is None:
        raise BridgeError(404, "Session not found.")
    return session


async def manager_call(operation: Awaitable[T], *, conflict: bool = False, show_message: bool = False) -> T:
    try:
        return await operation
    except KeyError:
        raise BridgeError(404, "Session or permission request not found.") from None
    except ValueError as error:
        if conflict:
            raise BridgeError(409, "Session is busy or unavailable.") from None
        raise BridgeError(400, str(error) if show_message else "Invalid session operation.") from None
    except OSError:
        raise BridgeError(503, "Unable to complete the session operation.") from None
