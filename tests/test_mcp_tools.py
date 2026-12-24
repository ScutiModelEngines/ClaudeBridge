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

ROUTERS = [Router("omniroute", "http://omni", "k1"), Router("freellmapi", "http://free", "k2")]
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 16
MP4 = b"\x00\x00\x00\x18ftypisom" + b"0" * 16
MODELS = {"data": [{"id": "chat"}, {"id": "e1", "type": "embedding"}, {"id": "a/i1", "type": "image"},
                   {"id": "a/skipped", "type": "image"}, {"id": "b/i2", "type": "image"}, {"id": "say", "type": "audio", "subtype": "speech"},
                   {"id": "hear", "type": "audio", "subtype": "transcription"}]}


def use(monkeypatch, module, handler):
    """Point one tool at two fake routers; returns what reached them as (host, path, body)."""
    seen = []

    def transport(request):
        if request.url.path == "/v1/models":
            return httpx.Response(200, json=MODELS)
        body = request.content
        if request.headers.get("content-type") == "application/json":
            body = json.loads(body)
        seen.append((request.url.host, request.url.path, body))
        return handler(request.url.host, body)

    monkeypatch.setattr(module, "require_routers", lambda: ROUTERS)
    monkeypatch.setattr(module, "call", functools.partial(router_calls.call, transport=httpx.MockTransport(transport)))
    return seen


def text(result):
    return "\n".join(block.text for block in result)


def saved(result):
    return Path(text(result).split("Saved: ")[1].splitlines()[0])


def test_omniroute_tries_its_models_of_that_kind_then_freellmapi_chooses(monkeypatch):
    def handler(host, body):
        if host == "omni":
            return httpx.Response(500)
        return httpx.Response(200, json={"data": [{"b64_json": base64.b64encode(PNG).decode()}]})

    seen = use(monkeypatch, image, handler)
    result = asyncio.run(image.generate_image("a cat"))
    assert [(host, body.get("model")) for host, _, body in seen] == [("omni", "a/i1"), ("omni", "b/i2"), ("free", None)]
    assert seen[-1][2]["response_format"] == "b64_json"
    assert saved(result).suffix == ".png" and saved(result).read_bytes() == PNG


@pytest.mark.parametrize("retry, expected", [(False, "ok"), (True, "failed")])
def test_a_call_that_may_not_be_retried_gets_the_whole_time_limit(retry, expected):
    async def handler(request):
        await asyncio.sleep(0.3)
        return httpx.Response(200)

    async def run():
        return await router_calls.call(ROUTERS, lambda router, model: {"method": "POST", "path": "/v1/x"},
                                 lambda router, response: "ok", timeout=0.5, retry_after_timeout=retry,
                                 transport=httpx.MockTransport(handler))

    if expected == "ok":
        assert asyncio.run(run())[1] == "ok"
    else:  # split in two, neither router's share is long enough
        with pytest.raises(router_calls.RouterError):
            asyncio.run(run())


def test_rerank_and_decide(monkeypatch):
    use(monkeypatch, rerank, lambda host, body: httpx.Response(
        200, json={"results": [{"index": 0, "relevance_score": 0.1}, {"index": 1, "relevance_score": 0.9}]}))
    ranked = text(asyncio.run(rerank.rerank("q", ["first", "second"], model="m")))
    assert ranked.index("second") < ranked.index("first")
    seen = use(monkeypatch, decision, lambda host, body: httpx.Response(200, json={"answers": {"a": True}}))
    question = {"a": {"type": "noul", "instructions": "is it?"}}
    assert '{"a": true}' in text(asyncio.run(decision.decide("state", question)))
    assert seen[0][1] == "/v1/systemone" and seen[0][2] == {"state": "state", "questions": question}


def test_embeddings_go_to_a_file_not_the_chat(monkeypatch):
    use(monkeypatch, embeddings, lambda host, body: httpx.Response(
        200, json={"model": "e1", "data": [{"embedding": [0.25, 0.5]}]}))
    result = asyncio.run(embeddings.embed_texts(["hi"]))
    assert "0.25" not in text(result) and json.loads(saved(result).read_text())["vectors"] == [[0.25, 0.5]]


def test_speech_both_ways(monkeypatch, tmp_path):
    seen = use(monkeypatch, tts, lambda host, body: httpx.Response(200, content=b"ID3", headers={"content-type": "audio/mpeg"}))
    assert saved(asyncio.run(tts.speak("hello"))).suffix == ".mp3"
    assert seen[0][2] == {"input": "hello", "model": "say"}

    clip = tmp_path / "clip.wav"
    clip.write_bytes(b"RIFF")
    seen = use(monkeypatch, stt,
               lambda host, body: httpx.Response(500) if host == "omni" else httpx.Response(200, json={"text": "hi"}))
    assert "hi" in text(asyncio.run(stt.transcribe(str(clip))))
    assert b'name="model"\r\n\r\nhear' in seen[0][2] and b'name="model"\r\n\r\nauto' in seen[-1][2]
    other = tmp_path / "secret.txt"
    other.write_text("x")
    with pytest.raises(Exception, match="not allowed"):
        asyncio.run(stt.transcribe(str(other)))


def test_video_bytes_are_saved_and_anything_else_is_refused(monkeypatch):
    use(monkeypatch, video, lambda host, body: httpx.Response(500) if host == "omni" else httpx.Response(200, content=MP4))
    assert saved(asyncio.run(video.generate_video("a cat"))).suffix == ".mp4"
    use(monkeypatch, video, lambda host, body: httpx.Response(200, content=b"<html>", json=None))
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
