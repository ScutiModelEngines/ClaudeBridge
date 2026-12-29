"""API marketplace: public-apis catalog parsing, cache and browse endpoints."""
import asyncio

import httpx

from src import api_marketplace
from src.app import build_app

CATALOG = """# Public APIs

### APILayer APIs
| API | Description | Call this API |
|:---|:---|:---|
| [IPstack](https://ipstack.com/) | Sponsored | [Run](https://example.test) |

## MCP Servers

| Name | Description | Auth | Transport | Install |
|:---|:---|:---|:---|:---|
| [IPstack MCP](https://ipstack.com/mcp) | Sponsored MCP | `apiKey` | `HTTP` | [Glama](https://example.test) |

## Index

* [Animals](#animals)

### Animals
API | Description | Auth | HTTPS | CORS
|:---|:---|:---|:---|:---|
| [Cat Facts](https://catfact.ninja/) | Random cat facts | No | Yes | Yes |
| [Cats](https://docs.thecatapi.com/) | Pictures of cats | `apiKey` | Yes | No |

### Weather
API | Description | Auth | HTTPS | CORS
|:---|:---|:---|:---|:---|
| [Open-Meteo](https://open-meteo.com/) | Free weather forecast | No | Yes | Unknown |

## License
MIT
"""


def _transport(calls: list[str]):
    def handle(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        if str(request.url) == api_marketplace.CATALOG_URL:
            return httpx.Response(200, text=CATALOG)
        return httpx.Response(404)
    return httpx.MockTransport(handle)


def test_parse_catalog_reads_categories_auth_and_skips_other_tables():
    apis = api_marketplace.parse_catalog(CATALOG)
    assert [each["name"] for each in apis] == ["Cat Facts", "Cats", "Open-Meteo"]
    first, second, third = apis
    assert first == {"name": "Cat Facts", "url": "https://catfact.ninja/", "description": "Random cat facts",
                     "auth": "No", "https": "Yes", "cors": "Yes", "category": "Animals"}
    assert second["auth"] == "apiKey" and second["category"] == "Animals"
    assert third["category"] == "Weather" and third["cors"] == "Unknown"


def test_browse_caches_the_catalog_and_filters_offline(monkeypatch, bridge_home):
    calls: list[str] = []
    monkeypatch.setattr(api_marketplace, "_client", lambda: httpx.AsyncClient(transport=_transport(calls)))

    async def run():
        first = await api_marketplace.browse("")
        second = await api_marketplace.browse("cats", "", "apiKey")
        third = await api_marketplace.browse("", "Weather", "")
        return first, second, third

    first, second, third = asyncio.run(run())
    assert first["total"] == 3 and first["categories"] == ["Animals", "Weather"]
    assert first["auths"] == ["No", "apiKey"] and first["fetched_at"]
    assert [each["name"] for each in second["apis"]] == ["Cats"]
    assert [each["name"] for each in third["apis"]] == ["Open-Meteo"]
    assert len(calls) == 1  # the later calls read the saved catalog
    assert (bridge_home / "api-catalog.json").is_file()


def test_api_routes_list_and_refresh(monkeypatch, tmp_path, bridge_home):
    calls: list[str] = []
    monkeypatch.setattr(api_marketplace, "_client", lambda: httpx.AsyncClient(transport=_transport(calls)))

    async def run():
        app = build_app(tmp_path, httpx.MockTransport(lambda request: httpx.Response(500)))
        headers = {"X-Bridge-UI": "1"}
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:29654", headers=headers) as client:
            listed = await client.get("/web/api/apis", params={"q": "weather"})
            refreshed = await client.post("/web/api/apis/refresh")
            return listed, refreshed

    listed, refreshed = asyncio.run(run())
    assert listed.status_code == 200 and [each["name"] for each in listed.json()["apis"]] == ["Open-Meteo"]
    assert refreshed.status_code == 200 and refreshed.json()["total"] == 3
    assert len(calls) == 2  # cache miss fetch, then the refresh
