"""The page, its access rules, its files and its settings."""
import asyncio
import json
import re
from pathlib import Path

import httpx

from src.app import build_app
from src.errors import BridgeError
from src.ui.sessions.session import Session
from tests.ui_fakes import (
    ui_request,
)


def test_ui_origin_and_header_rules(tmp_path):
    same = {"origin": "http://127.0.0.1:29654"}
    assert ui_request(tmp_path, "GET", "/web/api/providers", headers=same).status_code == 200
    assert ui_request(tmp_path, "GET", "/web/api/providers", headers={"origin": "http://evil.example"}).status_code == 403
    assert ui_request(tmp_path, "GET", "/health", headers=same).status_code == 403  # only /web takes an Origin
    assert ui_request(tmp_path, "POST", "/web/api/stop-all", headers=same).status_code == 403  # no X-Bridge-UI
    assert ui_request(tmp_path, "PUT", "/web/api/settings", json={"default_cwd": "Z:/missing-folder"},
                      headers={**same, "x-bridge-ui": "1"}).status_code == 400
    page = ui_request(tmp_path, "GET", "/web")
    assert page.status_code == 307 and page.headers["location"] == "/web/"


def test_web_page_is_served_and_the_former_address_redirects(tmp_path):
    web = tmp_path / "web"
    web.mkdir()
    (web / "index.html").write_text("page", encoding="utf-8")
    app = build_app(tmp_path, httpx.MockTransport(lambda request: httpx.Response(500)), web_dir=web)

    async def run():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:29654") as client:
            return [await client.get(path) for path in ("/web/", "/web/next", "/web/next/?fake=1", "/web/missing.js")], \
                await client.get("/web/", headers={"origin": "http://evil.example"})

    (page, bare, former, missing), foreign = asyncio.run(run())
    assert page.text == "page" and missing.status_code == 404 and foreign.status_code == 403
    assert (bare.status_code, bare.headers["location"]) == (307, "/web/")
    assert (former.status_code, former.headers["location"]) == (307, "/web/?fake=1")


def test_committed_web_build_is_complete():
    web = Path(__file__).resolve().parent.parent / "web"
    index = (web / "index.html").read_text(encoding="utf-8")
    assets = re.findall(r'(?:src|href)="\./([^"]+)"', index)
    assert any(name.endswith(".js") for name in assets) and any(name.endswith(".css") for name in assets)
    assert all((web / name).is_file() for name in [*assets, "loading.html", "logo.ico"])


def test_session_file_download(tmp_path):
    from types import SimpleNamespace

    from starlette.applications import Starlette
    from starlette.responses import JSONResponse

    from src.ui.api import UIApi, ui_routes

    cwd = tmp_path / "work"
    (cwd / "nested").mkdir(parents=True)
    (cwd / "output.docx").write_bytes(b"docx")
    (cwd / "chart.svg").write_bytes(b"<svg/>")
    (cwd / "nested" / "notes.txt").write_bytes(b"notes")
    (tmp_path / "secret.txt").write_bytes(b"secret")
    session = Session("s1", "t", str(cwd), "claude", "sonnet", "medium", "default", "idle", 0, 0, 0.0, None)
    manager = SimpleNamespace(get=lambda sid: session if sid == "s1" else None)
    app = Starlette(routes=ui_routes(UIApi(manager, None), tmp_path / "web"),
                    exception_handlers={BridgeError: lambda request, error: JSONResponse(error.body(), error.status)})

    async def run():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:29654") as client:
            base = "/web/api/sessions/s1/file?path="
            direct = await client.get(base + "nested%2Fnotes.txt")
            sandbox = await client.get(base + "sandbox%3A%2Fmnt%2Fdata%2Foutput.docx")
            drive = await client.get(base + "sandbox%3A%2FC%3A%2Felsewhere%2Foutput.docx")
            bad = [(await client.get(base + query)).status_code for query in
                   ("..%2Fsecret.txt", "missing.docx", "")]
            picture = await client.get(base + "chart.svg")
            assert picture.headers["content-type"].startswith("image/svg+xml")
            assert "attachment" in picture.headers["content-disposition"]  # opened as a page, its scripts would run as ours
            missing_session = await client.get("/web/api/sessions/nope/file?path=output.docx")
        return direct, sandbox, drive, bad, missing_session

    direct, sandbox, drive, bad, missing_session = asyncio.run(run())
    assert direct.status_code == 200 and direct.content == b"notes"
    assert sandbox.status_code == 200 and sandbox.content == b"docx"
    assert "attachment" in sandbox.headers["content-disposition"] and "output.docx" in sandbox.headers["content-disposition"]
    assert drive.status_code == 200 and drive.content == b"docx"
    assert bad == [404, 404, 404] and missing_session.status_code == 404


def test_default_folder_and_folder_dialog(tmp_path, monkeypatch):
    from src.ui.routes import settings_routes
    folder = tmp_path / "work"
    folder.mkdir()
    monkeypatch.setattr(settings_routes, "ROOT", tmp_path)
    (tmp_path / ".defaultfolder").write_text(str(folder), encoding="utf-8")
    assert ui_request(tmp_path, "GET", "/web/api/settings").json()["default_cwd"] == str(folder)

    async def fake_pick(start):
        return start + "/picked"
    monkeypatch.setattr(settings_routes, "pick_folder", fake_pick)
    same = {"origin": "http://127.0.0.1:29654", "x-bridge-ui": "1"}
    assert ui_request(tmp_path, "POST", "/web/api/folder", json={"start": "D:/a"}, headers=same).json() == {"path": "D:/a/picked"}


def test_recent_folders_keep_the_last_ten_chosen(tmp_path, monkeypatch):
    monkeypatch.setattr("src.ui.recent_folders.recent_conversations", lambda known: [{"cwd": str(tmp_path / "chat")}])
    same = {"origin": "http://127.0.0.1:29654", "x-bridge-ui": "1"}

    def remember(folder):
        return ui_request(tmp_path, "POST", "/web/api/recent-folders", json={"cwd": str(folder)}, headers=same)
    folders = [tmp_path / name for name in ("chat", *(f"f{number}" for number in range(11)))]
    for folder in folders:
        folder.mkdir()
    # Before the first choice they come from the saved conversations.
    assert ui_request(tmp_path, "GET", "/web/api/settings").json()["recent_folders"] == [str(folders[0])]
    for folder in folders[1:]:
        assert remember(folder).status_code == 200
    assert remember(f"{folders[5]}/").status_code == 200  # the same folder, written another way
    assert remember("forge://projects/workspace").status_code == 200
    assert remember(tmp_path / "missing").status_code == 400
    folders[11].rmdir()
    found = ui_request(tmp_path, "GET", "/web/api/settings").json()["recent_folders"]
    assert found[:2] == ["forge://projects/workspace", f"{folders[5]}/"]
    assert found[2:] == [str(folders[number]) for number in (10, 9, 8, 7, 6, 4, 3)]


def test_web_ui_skill_discovery(tmp_path, monkeypatch):
    from src.ui.skills import discover_skills
    config = tmp_path / "config"
    def skill(root, folder, name, description, extra=""):
        path = root / folder / "SKILL.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"---\nname: {name}\ndescription: {description}\n{extra}---\n\n# Body\n", encoding="utf-8")
    skill(config / "skills", "alpha", "alpha", "Alpha skill")
    skill(config / "skills", "off-skill", "off-skill", "Off skill")
    skill(config / "skills", "hidden", "hidden", "Hidden skill", "user-invocable: false\n")
    project = tmp_path / "project"
    skill(project / ".claude" / "skills", "project-skill", "project-skill", "Project skill")
    (project / "sub").mkdir()
    (config / "settings.json").write_text(json.dumps({"skillOverrides": {"off-skill": "off"}}), encoding="utf-8")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(config))
    assert discover_skills(str(project / "sub")) == [
        {"name": "alpha", "description": "Alpha skill"},
        {"name": "project-skill", "description": "Project skill"},
    ]


def test_session_title_rename_limit():
    from src.ui.request_fields import title_field
    assert title_field("  A chat title  ") == "A chat title"
    assert title_field("x" * 100) == "x" * 100
    for bad in ("", "   ", "x" * 101, 5):
        try:
            title_field(bad)
        except BridgeError as error:
            assert error.status == 400
        else:
            raise AssertionError(bad)


def test_web_ui_has_its_flicker_guards():
    front = Path(__file__).resolve().parent.parent / "frontend"
    index, view, menu, base_style, menu_style, loading = ((front / name).read_text(encoding="utf-8") for name in (
        "index.html", "src/app/first-view.ts", "src/ui/useMenuPosition.ts", "src/styles/base.css", "src/styles/menu.css",
        "public/loading.html"))
    assert "classList.add('hydrating', 'sessions-loading')" in index and "html.hydrating .app" in index
    assert 'classList.remove("hydrating", "sessions-loading")' in view
    assert "dataset.placed" in menu and ".menu:popover-open:not([data-placed])" in menu_style
    # The app draws every dialog and menu itself: a static copy would double its id.
    assert "<dialog" not in index and 'class="menu"' not in index
    # the loading page (a file: page) and the web UI fade into each other, so their backgrounds must be the same colour
    colours = {re.search(r"--bg:\s*([^;]+);", base_style).group(1), re.search(r"--bg:\s*([^;]+);", loading).group(1),
               re.search(r"html \{ background: ([^;]+);", index).group(1)}
    assert len(colours) == 1


def test_attachments_become_content_blocks():
    import base64

    from src.errors import BridgeError
    from src.ui.request_fields import attachment_blocks
    picture = base64.b64encode(b"png").decode()
    blocks = attachment_blocks([{"name": "a.png", "type": "image/png", "data": picture}, {"name": "n.md", "text": "hi"}])
    assert blocks[0]["block"]["source"]["media_type"] == "image/png"
    assert blocks[1]["block"]["text"] == "File n.md:\n```\nhi\n```"
    for bad in ([{"name": "x", "type": "image/svg+xml", "data": picture}], [{"name": "x", "text": "t", "evil": 1}], [{"name": "x", "text": "t"}] * 6):
        try:
            attachment_blocks(bad)
        except BridgeError as error:
            assert error.status == 400
        else:
            raise AssertionError(bad)
