import time
from types import SimpleNamespace

import httpx
import pytest

from app.integrations.models import RiskLevel
from app.integrations.policy import IntegrationPolicy
from app.integrations.service import IntegrationService
from app.security.secrets import SecretStore


@pytest.mark.parametrize("wrong_page",[False, True])
async def test_scoped_facebook_callback(tmp_path, monkeypatch, wrong_page):
    expected = "111111111222222"
    monkeypatch.setenv("JARVIS_FACEBOOK_PAGE_ID", expected)
    scopes = ["pages_show_list", "pages_read_engagement", "pages_manage_posts"]
    expiry = int(time.time()) + 3600
    calls = []
    def reply(req):
        calls.append(req)
        assert req.url.host == "graph.facebook.com"
        path = req.url.path
        if path.endswith("/oauth/access_token"):
            assert req.method == "GET"
            assert req.url.params["redirect_uri"] == "https://host.test/api/integrations/oauth/callback/facebook"
            return httpx.Response(200,json={"access_token":"login-token"})
        if path.endswith("/me/accounts"):
            assert req.headers["authorization"] == "Bearer login-token"
            return httpx.Response(200,json={"data":[{"id":"222222222" if wrong_page else expected,
                "access_token":"page-token","tasks":["CREATE_CONTENT"]},
                {"id":"444444444","access_token":"unrelated-page-token","tasks":["CREATE_CONTENT"]}]})
        if path.endswith("/debug_token"):
            assert req.url.params["input_token"] == "page-token"
            return httpx.Response(200,json={"data":{"is_valid":True,"type":"PAGE","expires_at":expiry,
                "scopes":scopes,"app_id":"123456789"}})
        assert path == "/v27.0/me" and req.headers["authorization"] == "Bearer page-token"
        return httpx.Response(200,json={"id":expected,"name":"Selected Page"})
    settings = SimpleNamespace(load=lambda: {"integrations":{"facebook":{
        "client_id":"123456789","client_secret":"fake","config_id":"987654321"}}})
    svc=IntegrationService(state_dir=tmp_path, secrets=SecretStore(tmp_path), settings=settings,
                           http_transport=httpx.MockTransport(reply))
    start=svc.start_oauth("facebook",redirect_uri="https://host.test/api/integrations/oauth/callback/facebook")
    if wrong_page:
        with pytest.raises(RuntimeError,match="совпадений: 0"):
            await svc.handle_oauth_callback("facebook",code="one-use-code",state=start["state"])
        assert not svc.storage.list_accounts("facebook")
        assert len(calls) == 2
        return
    result=await svc.handle_oauth_callback("facebook",code="one-use-code",state=start["state"])
    a=svc.storage.get_account(result["account"]["id"])
    creds=svc.storage.get_credentials(a.id)
    assert a.metadata["facebook_page_id"] == expected
    assert creds["access_token"] == "page-token"
    assert "login-token" not in str(creds)
    assert creds["expires_at"] == expiry
    provider=svc.registry.get_provider("facebook")
    with pytest.raises(ValueError,match="Другая"):
        await provider.execute_action("facebook_publish_post",{"page_id":"333333333","message":"test"},a,creds)
    action=next(x for x in provider.list_actions() if x.id=="facebook_publish_post")
    assert action.risk_level == RiskLevel.SENSITIVE
    allowed,_=await IntegrationPolicy().check_approval(action=action,args={},account_id=a.id,
        account_identifier=a.account_identifier,session_id="fake",brain="test",run_mode="full",
        approval_config={"auto_approve_tools":[action.id]})
    assert not allowed and len(calls) == 4
