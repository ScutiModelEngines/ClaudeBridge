"""Start the bridge: `uv run python -m src.run`."""
import copy
import logging
import os
from pathlib import Path

import uvicorn
from starlette.middleware import Middleware
from uvicorn.config import LOGGING_CONFIG

from src.app import build_app
from src.mcp_servers.router_settings import bridge_dir
from src.server.mode import SERVER

HOST = "127.0.0.1"  # hard-coded: the bridge spends the owner's plan quota
DEFAULT_PORT = 29654


def log_config(folder: Path) -> dict:
    """uvicorn's console logging plus a rotating file, so an error outlives the bridge window.
    Without a writable file, the console logging alone."""
    config = copy.deepcopy(LOGGING_CONFIG)
    path = folder / "bridge.log"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        path.open("a").close()
    except OSError:
        return config
    config["formatters"]["file"] = {"format": "%(asctime)s %(levelname)s %(name)s %(message)s"}
    config["handlers"]["file"] = {"class": "logging.handlers.RotatingFileHandler", "formatter": "file",
                                  "filename": str(path), "maxBytes": 1_000_000, "backupCount": 2,
                                  "encoding": "utf-8"}
    # Our own modules' warnings reached the console by Python's fallback, which a handler switches off.
    config["handlers"]["warnings"] = {"class": "logging.StreamHandler", "level": "WARNING"}
    config["loggers"]["uvicorn"]["handlers"] = ["default", "file"]  # uvicorn.error passes up to it
    config["loggers"]["src"] = {"handlers": ["warnings", "file"], "level": "INFO", "propagate": False}
    return config


if __name__ == "__main__":
    port = int(os.environ.get("BRIDGE_PORT") or DEFAULT_PORT)
    access = None
    if SERVER:
        from src.server.access import ServerAccess
        from src.server.accounts import Accounts

        accounts = Accounts(bridge_dir())
        access = Middleware(ServerAccess, accounts=accounts)
        logging.basicConfig(level=logging.WARNING)
        accounts.announce()
    app = build_app(bridge_dir(), tray_port=port if os.name == "nt" else None, access=access)
    # In the container every address is inside Docker, and ServerAccess asks other machines to sign in.
    uvicorn.run(app, host="0.0.0.0" if SERVER else HOST, port=port, proxy_headers=not SERVER, log_config=log_config(bridge_dir() / "log"))
