import asyncio
import os

import httpx

from src.app import build_app
from src.version import fingerprint


def test_health_reports_changed_code(tmp_path, monkeypatch):
    versions = iter(["old", "old", "new"])
    monkeypatch.setattr("src.app.fingerprint", lambda: next(versions))
    app = build_app(tmp_path)

    async def run():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:29654") as client:
            return [(await client.get("/health")).text for _ in range(2)]

    assert asyncio.run(run()) == [f'{{"status":"ok","pid":{os.getpid()},"stale":{stale},"login":false}}'
                                  for stale in ("false", "true")]


def test_fingerprint_follows_file_contents(tmp_path):
    (tmp_path / "a.py").write_text("1", encoding="utf-8")
    first = fingerprint(tmp_path)
    assert fingerprint(tmp_path) == first
    (tmp_path / "a.py").write_text("2", encoding="utf-8")
    assert fingerprint(tmp_path) != first


def test_fingerprint_covers_subpackages_and_the_provider_table(tmp_path):
    source = tmp_path / "src"
    (source / "ui").mkdir(parents=True)
    seen = {fingerprint(source)}
    (source / "ui" / "page.py").write_text("x = 1")
    seen.add(fingerprint(source))
    (tmp_path / "providers.json").write_text("{}")
    seen.add(fingerprint(source))
    assert len(seen) == 3
