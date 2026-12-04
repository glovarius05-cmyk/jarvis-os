from __future__ import annotations

import json
from urllib.parse import quote

import httpx
import pytest

from app.brain.vault import VaultManager
from app.hub.gateway import MCPHubGateway
from app.hub.marketplaces import MARKETPLACES, search_marketplace
from app.security.secrets import SecretStore


@pytest.mark.parametrize(
    ("key", "host", "path"),
    [
        ("onliner", "catalog.onliner.by", "/product-example"),
        ("kufar", "www.kufar.by", "/item/123"),
        ("avito", "www.avito.ru", "/moskva/telefony/example_123"),
        ("allegro", "allegro.pl", "/oferta/example-123"),
    ],
)
async def test_marketplace_tool_is_readonly_through_hub(tmp_path, project_root, key, host, path):
    url = f"https://{host}{path}"
    redirected = quote(f"{url}?utm_source=index", safe="")

    def handle(request):
        assert request.method == "GET"
        assert request.url.host == "html.duckduckgo.com"
        assert request.url.params["q"] == f"site:{MARKETPLACES[key].site} iPhone 15"
        assert "authorization" not in request.headers and "cookie" not in request.headers
        return httpx.Response(200, text=f'''
            <a class="result__a" href="https://{host}.example/evil">Foreign</a>
            <a class="result__a" href="https://{host}@example.com/evil">Misleading</a>
            <a class="result__a" href="https://{host}:1234/evil">Unusual port</a>
            <a class="result__a" href="/l/?uddg={redirected}&amp;rut=test">iPhone <b>15</b> &amp; case</a>
            <a class="result__a" href="{url}#duplicate">Duplicate</a>
        ''')

    hub = MCPHubGateway(
        code_dir=project_root,
        state_dir=tmp_path / "state",
        port=7777,
        vaults=VaultManager(tmp_path / "vault"),
        secrets_store=SecretStore(tmp_path / "state"),
        http_transport=httpx.MockTransport(handle),
    )
    tools = await hub.discover_schemas(brain="Brain Default", run_mode="suggest")
    assert {tool["name"] for tool in tools} >= {"onliner_search", "kufar_search", "avito_search", "allegro_search"}
    output = json.loads(await hub.call_tool(
        name=f"{key}_search", args={"query": "iPhone 15"}, brain="Brain Default", run_mode="suggest",
    ))
    assert output["status"] == "ok"
    assert output["source"] == "public_web_index"
    assert output["results"] == [{"title": "iPhone 15 & case", "url": url}]


@pytest.mark.parametrize(
    ("code", "page", "expected"),
    [
        (200, '<div class="no-results">No results</div>', "no_indexed_matches"),
        (200, '<form id="challenge-form"></form>', "search_unavailable"),
        (200, "unrecognized page", "search_unavailable"),
        (202, "captcha", "search_unavailable"),
        (302, "", "search_unavailable"),
        (429, "blocked", "search_unavailable"),
        (200, "x" * (512 * 1024 + 1), "search_unavailable"),
    ],
)
async def test_search_returns_clear_fallback_and_does_not_follow_redirects(code, page, expected):
    requests = []

    def handle(request):
        requests.append(request)
        return httpx.Response(code, text=page, headers={"location": "https://example.com/"})

    result = json.loads(await search_marketplace(
        MARKETPLACES["kufar"],
        {"query": "MacBook"},
        transport=httpx.MockTransport(handle),
    ))
    assert len(requests) == 1
    assert result["status"] == expected
    assert result["site_url"] == "https://www.kufar.by/"
    assert result["results"] == []


async def test_invalid_arguments_do_not_hit_network():
    def unexpected(_):
        pytest.fail("unexpected outbound request")

    for args in ({"query": ""}, {"query": ":!?"}, {"query": 123}, {"query": "MacBook", "max_results": 11}):
        result = await search_marketplace(MARKETPLACES["avito"], args, transport=httpx.MockTransport(unexpected))
        assert result.startswith("ERROR:")



def test_dashboard_native_marketplace_connections(tmp_path, project_root, monkeypatch):
    from fastapi.testclient import TestClient

    from app.container import AppContainer
    from app.main import create_app

    container = AppContainer.build(
        code_dir=project_root,
        state_dir=tmp_path / "state",
        brains_dir=tmp_path / "brains",
        force_login=False,
    )
    calls = []

    async def fake_call(**kwargs):
        calls.append(kwargs)
        return json.dumps({"status": "search_unavailable"})

    monkeypatch.setattr(container.hub, "call_tool", fake_call)
    with TestClient(create_app(container)) as client:
        items = client.get("/api/hub/marketplaces").json()["marketplaces"]
        assert {item["tool"] for item in items} == {
            "onliner_search", "kufar_search", "avito_search", "allegro_search",
        }
        assert not calls
        assert client.post("/api/hub/marketplaces/unknown/check").status_code == 404
        assert not calls
        checked = client.post("/api/hub/marketplaces/allegro/check")
        assert checked.status_code == 200
        assert checked.json() == {"status": "search_unavailable"}
        assert len(calls) == 1
        assert calls[0]["name"] == "allegro_search"
        assert calls[0]["args"] == {"query": "iPhone 15", "max_results": 1}
        assert calls[0]["run_mode"] == "suggest"
