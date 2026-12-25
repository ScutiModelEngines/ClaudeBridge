"""Server mode: the bridge in its Docker container, reached from other devices. The Dockerfile turns it on."""
import os

SERVER = os.environ.get("BRIDGE_SERVER") == "1"
CONTAINER = "claudebridge"


def sign_in_hint(command: str) -> str:
    return f"Sign in on the server, in a terminal: sudo docker exec -it {CONTAINER} {command}"
