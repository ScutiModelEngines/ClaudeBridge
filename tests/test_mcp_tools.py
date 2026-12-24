"""The model tools (rerank, decision, embeddings, speech, image, video), their shared router calls and the media
they show in the web UI."""
import asyncio
import base64
import functools
import json
from pathlib import Path

import httpx
import pytest

from src.app import build_app
from src.mcp_servers import catalog, decision, embeddings, image, media, rerank, router_calls, stt, tts, video
from src.mcp_servers.router_settings import Router
from src.ui.events import MapState, map_line

ROUTER = Router("http://free", "k1")
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 16
MP4 = b"\x00\x00\x00\x18ftypisom" + b"0" * 16


def use(monkeypatch, module, handler):
    """Point one tool at a fake FreeRouter; returns what reached it as (path, body)."""
    seen = []

    def transport(request):
        body = request.content
        if request.headers.get("content-type") == "application/json":
            body = json.loads(body)
        seen.append((request.url.path, body))
        return handler(body)

    monkeypatch.setattr(module, "require_router", lambda: ROUTER)
    monkeypatch.setattr(module, "call", functools.partial(router_calls.call, transport=httpx.MockTransport(transport)))
    return seen


def text(result):
    return "\n".join(block.text for block in result)


def saved(result):
    return Path(text(result).split("Saved: ")[1].splitlines()[0])


def test_an_image_is_saved(monkeypatch):
    seen = use(monkeypatch, image, lambda body: httpx.Response(
        200, json={"data": [{"b64_json": base64.b64encode(PNG).decode()}]}))
    result = asyncio.run(image.generate_image("a cat", size="512x512"))
    assert seen == [("/v1/images/generations", {"prompt": "a cat", "size": "512x512"})]
    assert saved(result).suffix == ".png" and saved(result).read_bytes() == PNG


def test_a_call_ends_at_its_time_limit():
    async def handler(request):
        await asyncio.sleep(5)

    with pytest.raises(router_calls.RouterError, match="timeout"):
        asyncio.run(router_calls.call(ROUTER, "/v1/x", lambda response: "ok", timeout=0.1,
                                      transport=httpx.MockTransport(handler)))


def test_rerank_and_decide(monkeypatch):
    use(monkeypatch, rerank, lambda body: httpx.Response(
        200, json={"results": [{"index": 0, "relevance_score": 0.1}, {"index": 1, "relevance_score": 0.9}]}))
    ranked = text(asyncio.run(rerank.rerank("q", ["first", "second"])))
    assert ranked.index("second") < ranked.index("first")
    seen = use(monkeypatch, decision, lambda body: httpx.Response(200, json={"answers": {"a": True}}))
    question = {"a": {"type": "noul", "instructions": "is it?"}}
    assert '{"a": true}' in text(asyncio.run(decision.decide("state", question)))
    assert seen[0] == ("/v1/systemone", {"state": "state", "questions": question})


def test_embeddings_go_to_a_file_not_the_chat(monkeypatch):
    use(monkeypatch, embeddings, lambda body: httpx.Response(
        200, json={"model": "e1", "data": [{"embedding": [0.25, 0.5]}]}))
    result = asyncio.run(embeddings.embed_texts(["hi"]))
    assert "0.25" not in text(result) and json.loads(saved(result).read_text())["vectors"] == [[0.25, 0.5]]


def test_speech_both_ways(monkeypatch, tmp_path):
    seen = use(monkeypatch, tts, lambda body: httpx.Response(200, content=b"ID3", headers={"content-type": "audio/mpeg"}))
    assert saved(asyncio.run(tts.speak("hello"))).suffix == ".mp3"
    assert seen[0] == ("/v1/audio/speech", {"input": "hello"})

    clip = tmp_path / "clip.wav"
    clip.write_bytes(b"RIFF")
    seen = use(monkeypatch, stt,
               lambda body: httpx.Response(200, json={"text": "hi"}))
    assert "hi" in text(asyncio.run(stt.transcribe(str(clip))))
    assert b"RIFF" in seen[0][1] and b'name="response_format"' in seen[0][1]
    other = tmp_path / "secret.txt"
    other.write_text("x")
    with pytest.raises(Exception, match="not allowed"):
        asyncio.run(stt.transcribe(str(other)))


def test_video_bytes_are_saved_and_anything_else_is_refused(monkeypatch):
    in_json = {"data": [{"b64_json": base64.b64encode(MP4).decode()}]}
    use(monkeypatch, video, lambda body: httpx.Response(200, json=in_json))
    assert saved(asyncio.run(video.generate_video("a cat"))).suffix == ".mp4"
    use(monkeypatch, video, lambda body: httpx.Response(200, content=MP4))
    assert saved(asyncio.run(video.generate_video("a cat"))).suffix == ".mp4"
    use(monkeypatch, video, lambda body: httpx.Response(200, content=b"<html>", json=None))
    with pytest.raises(Exception, match="unusable|unreadable"):
        asyncio.run(video.generate_video("a cat"))


@pytest.mark.parametrize("server", catalog.SERVERS, ids=lambda server: server.id)
def test_every_cataloged_server_has_one_tool(server):
    module = __import__(server.module, fromlist=["server"])
    assert len(asyncio.run(module.server.list_tools())) == 1
    assert module.server.name == f"claudebridge-{server.id}"


def test_only_search_is_on_until_switched(bridge_home):
    assert [state["id"] for state in catalog.states() if state["enabled"]] == ["search"]


def test_a_media_result_becomes_a_media_event():
    state = MapState()
    state.tool_names = {"t1": "mcp__claudebridge-image__generate_image", "t2": "Read"}
    line = {"type": "user", "message": {"content": [
        {"type": "tool_result", "tool_use_id": tool, "content": [{"type": "text", "text": "x\nSaved: C:\\m\\a.png"}]}
        for tool in ("t1", "t2")]}}
    media = [event for event in map_line(line, state) if event["type"] == "media"]
    assert [(event["tool_use_id"], event["file"]) for event in media] == [("t1", "a.png")]


def test_media_is_served_only_from_the_media_folder(bridge_home, tmp_path):
    (media.media_dir() / "a.png").write_bytes(PNG)
    (bridge_home / "secret.png").write_bytes(b"secret")
    app = build_app(tmp_path, httpx.MockTransport(lambda request: httpx.Response(500)))

    async def run():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:29654") as client:
            good = await client.get("/web/api/media/a.png")
            part = await client.get("/web/api/media/a.png", headers={"Range": "bytes=0-3"})
            foreign = await client.get("/web/api/media/a.png", headers={"Origin": "http://evil.example"})
            bad = [(await client.get("/web/api/media/" + name)).status_code
                   for name in ("..%2Fsecret.png", "%2E%2E%5Csecret.png", "a.txt", "missing.png")]
        return good, part, foreign, bad

    good, part, foreign, bad = asyncio.run(run())
    assert good.content == PNG and good.headers["x-content-type-options"] == "nosniff"
    assert part.status_code == 206 and part.content == PNG[:4]
    assert foreign.status_code == 403 and bad == [404] * 4
