import pytest
import httpx

from app.integrations.models import ConnectedAccount, RiskLevel
from app.integrations.policy import IntegrationPolicy
from app.integrations.providers.instagram import InstagramProvider


@pytest.fixture
def scoped_instagram(monkeypatch):
    monkeypatch.setenv("JARVIS_INSTAGRAM_UNIFIED_CONFIG_ID", "123456789")
    monkeypatch.setenv("JARVIS_INSTAGRAM_UNIFIED_USERNAME", "project.test")
    return {"access_token": "secret-test-value"}


async def test_unified_login_targets_assigned_asset_and_never_puts_token_in_url(scoped_instagram):
    seen = []

    def route(req):
        seen.append(req)
        assert req.url.host == "graph.facebook.com"
        assert req.headers["authorization"] == "Bearer secret-test-value"
        assert "secret-test-value" not in str(req.url)
        path = req.url.path
        if path.endswith("/assigned_instagram_accounts"):
            return httpx.Response(200, json={"data": [{"id": "123456789012", "username": "Project.Test"}]})
        if path.endswith("/media"):
            assert req.method == "POST" and b"image_url=" in req.content
            return httpx.Response(200, json={"id": "creation"})
        if path.endswith("/media_publish"):
            assert req.method == "POST" and req.content == b"creation_id=creation"
            return httpx.Response(200, json={"id": "published-test"})
        return httpx.Response(200, json={"username": "Project.Test"})

    provider = InstagramProvider(http_transport=httpx.MockTransport(route))
    cfg = provider.get_oauth_config({"integrations": {"instagram": {"config_id": "wrong-old-config"}}})
    assert cfg.extra_auth_params["config_id"] == "123456789"
    assert set(provider.meta.default_scopes) == {"instagram_basic", "instagram_content_publish"}
    account = ConnectedAccount("fake", "instagram", "pending")
    success, _, account.metadata = await provider.test_connection(account, scoped_instagram)
    assert success and account.metadata["ig_user_id"] == "123456789012"
    profile = await provider.execute_action("instagram_get_user_profile", {}, account, scoped_instagram)
    assert profile["username"] == "Project.Test"
    publish = next(i for i in provider.list_actions() if i.id == "instagram_publish_photo")
    assert publish.risk_level == RiskLevel.SENSITIVE
    approved, _ = await IntegrationPolicy().check_approval(
        action=publish, args={}, account_id=account.id, account_identifier="@Project.Test",
        session_id="test", brain="test", run_mode="full",
        approval_config={"auto_approve_tools": [publish.id]},
    )
    assert not approved
    result = await provider.execute_action(publish.id, {"image_url": "https://example.org/a.jpg"},
                                           account, scoped_instagram)
    assert result["post_id"] == "published-test"
    assert all(r.url.path.startswith("/v27.0/123456789012") for r in seen[1:])


@pytest.mark.parametrize("payload", [
    {"data": []},
    {"data": [{"id": "123456789", "username": "unrelated"}]},
    {"data": [{"id": "123456789", "username": "project.test"}, {"id": "987654321", "username": "other"}]},
])
async def test_unified_login_rejects_unexpected_targets(scoped_instagram, payload):
    provider = InstagramProvider(http_transport=httpx.MockTransport(lambda _: httpx.Response(200, json=payload)))
    account = ConnectedAccount("fake", "instagram", "pending")
    assert (await provider.test_connection(account, scoped_instagram))[0] is False
    with pytest.raises(ValueError, match="Unified Login"):
        await provider.execute_action("instagram_get_user_profile", {}, account, scoped_instagram)



async def test_unified_oauth_exchange_matches_meta_get_contract(scoped_instagram, tmp_path):
    from app.integrations.oauth import OAuthEngine
    from app.integrations.storage import IntegrationStorage
    from app.security.secrets import SecretStore

    def token_endpoint(req):
        assert req.method == "GET"
        assert req.url.path == "/v27.0/oauth/access_token"
        assert dict(req.url.params) == {
            "client_id": "fake-app", "client_secret": "fake-secret", "code": "fake-code",
            "redirect_uri": "https://example.org/callback",
        }
        return httpx.Response(200, json={"access_token": "test-only", "expires_in": 5184000})

    store = IntegrationStorage(tmp_path / "integrations.sqlite3", SecretStore(tmp_path))
    engine = OAuthEngine(store, http_transport=httpx.MockTransport(token_endpoint))
    config = InstagramProvider().get_oauth_config({"integrations": {"instagram": {
        "client_id": "fake-app", "client_secret": "fake-secret",
    }}})
    _, state = engine.build_authorization_url(
        config, redirect_uri="https://example.org/callback", scopes=["instagram_basic"],
    )
    result, _ = await engine.exchange_code(config, code="fake-code", state=state)
    assert result["access_token"] == "test-only"
    with pytest.raises(ValueError, match="previously consumed"):
        await engine.exchange_code(config, code="fake-code", state=state)


def test_unified_prefers_private_runtime_app_secret(monkeypatch, scoped_instagram):
    monkeypatch.setenv("JARVIS_INSTAGRAM_UNIFIED_APP_SECRET", "protected-fake-new")
    settings = {"integrations": {"instagram": {"client_secret": "old-fake-secret"}}}
    provider = InstagramProvider()
    assert provider.get_oauth_config(settings).client_secret == "protected-fake-new"
    monkeypatch.delenv("JARVIS_INSTAGRAM_UNIFIED_CONFIG_ID")
    monkeypatch.delenv("JARVIS_INSTAGRAM_UNIFIED_USERNAME")
    assert provider.get_oauth_config(settings).client_secret == "old-fake-secret"
