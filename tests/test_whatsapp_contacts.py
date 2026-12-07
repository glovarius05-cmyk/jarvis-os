import json
import sqlite3

import httpx
from fastapi.testclient import TestClient

from app.container import AppContainer
from app.integrations.models import AccountStatus, ConnectedAccount
from app.integrations.service import IntegrationService
from app.integrations.providers.whatsapp import _message_error
from app.main import create_app
from app.security.secrets import SecretStore


def test_contacts_api_crud_and_encryption(tmp_path, project_root):
    ctr = AppContainer.build(code_dir=project_root, state_dir=tmp_path / "state",
                             brains_dir=tmp_path / "brains", force_login=False)
    base = "/api/integrations/whatsapp/contacts"
    with TestClient(create_app(ctr)) as client:
        assert client.get(base).status_code == 401
        assert client.post(base, json={"name": "Сергей", "phone": "12025550147"}).status_code == 401
        setup = client.post("/api/auth/setup", json={"username": "owner", "password": "test-only-password"})
        assert setup.status_code == 200
        assert client.get(base).headers["Cache-Control"] == "no-store"
        assert client.post(base, json={"name": "Сергей", "phone": "ABC"}).status_code == 422
        result = client.post(base, json={"name": " Сергей  Иванов ", "phone": "+1 (202) 555-0147"})
        assert result.status_code == 201
        c = result.json()
        assert c["name"] == "Сергей Иванов" and c["phone"] == "12025550147"
        with sqlite3.connect(tmp_path / "state" / "integrations.sqlite3") as db:
            payload = db.execute("SELECT encrypted_data FROM whatsapp_contacts").fetchone()[0]
            assert payload.startswith("enc:") and "12025550147" not in payload and "Сергей" not in payload
        url = f"{base}/{c['id']}"
        assert client.put(url, json={"name": "Иван", "phone": "+1 202 555 0120"}).json()["name"] == "Иван"
        assert client.delete(url).json() == {"ok": True}
        assert client.get(base).json() == {"contacts": []}
        assert client.delete(url).status_code == 404


async def test_name_ambiguity_and_exact_number_bound_to_approval(tmp_path):
    sent = []
    approvals = []

    def outbound(request):
        assert request.method == "POST" and request.url.path.endswith("/messages")
        sent.append(json.loads(request.content))
        return httpx.Response(200, json={"messages": [{"id": "mock"}]})

    service = IntegrationService(state_dir=tmp_path, secrets=SecretStore(tmp_path),
                                 http_transport=httpx.MockTransport(outbound))
    first = service.storage.save_whatsapp_contact("Сергей Иванов", "+1 (202) 555-0147")
    duplicate = service.storage.save_whatsapp_contact("сергей иванов", "12025550148")
    account = ConnectedAccount("wa-test", "whatsapp", "test", status=AccountStatus.CONNECTED,
                               metadata={"phone_number_id": "12345"})
    service.storage.save_account(account)
    service.storage.save_credentials(account.id, access_token="test-only-token")

    async def send(args, **kwargs):
        return await service.executor.execute_structured(
            "whatsapp_send_message", args, account_id=account.id, **kwargs,
        )

    ambiguous = await send({"recipient_name": "Сергей Иванов", "text": "Привет"})
    assert ambiguous.status == "failed" and "Несколько совпадений" in ambiguous.error
    assert "…0147" in ambiguous.error and "12025550147" not in ambiguous.error and not sent
    assert (await send({"recipient_name": "Сергей", "text": "Привет"})).status == "failed"
    typo = await send({"recipient_name": "Сергей Ивнов", "text": "Привет"})
    assert typo.status == "failed" and "Похожие контакты" in typo.error
    assert "…0147" in typo.error and "12025550147" not in typo.error and not sent

    assert (await send({"to": "12025550147", "recipient_name": "Сергей Иванов", "text": "Привет"})).status == "failed"
    no_approval = await send({"recipient_contact_id": first["id"], "text": "Привет"},
                             approval_config={"auto_approve_tools": ["whatsapp_send_message"]})
    assert no_approval.status == "denied" and not sent
    assert service.storage.delete_whatsapp_contact(duplicate["id"])

    class Approve:
        async def request_approval(self, **kwargs):
            approvals.append(kwargs["args"]["parameters"].copy())
            service.storage.save_whatsapp_contact(first["name"], "12025550149", contact_id=first["id"])
            return True, "approved"

    service.policy.set_approval_manager(Approve())
    reply = await send({"recipient_name": " СЕРГЕЙ  Иванов ", "text": "Привет"})
    assert reply.status == "success"
    assert approvals[0]["to"] == sent[0]["to"] == "12025550147"
    assert approvals[0]["recipient_name"] == "Сергей Иванов"


def test_meta_send_errors_explain_access_without_exposing_account_ids():
    response = httpx.Response(400, json={"error": {
        "code": 10, "message": "(#10) Viewer cannot access the provided Paid Message Account 1234567890123",
    }})
    result = str(_message_error(response))
    assert "код #10" in result and "Открыть WhatsApp" in result
    assert "1234567890123" not in result and "проблеме с оплатой" not in result
    for code, expected in [(131030, "тестовых получателей"), (131047, "24-часового"), (131042, "оплатой")]:
        assert expected in str(_message_error(httpx.Response(400, json={"error": {"code": code}})))
    assert "Meta не приняла" in str(_message_error(httpx.Response(502, text="private response")))


async def test_meta_test_alias_is_private_scoped_and_bound_to_approval(tmp_path, monkeypatch):
    sent, approval = [], []

    def outbound(request):
        sent.append((request.url.path, json.loads(request.content)["to"]))
        return httpx.Response(200, json={"messages": [{"id": "mock"}]})

    svc = IntegrationService(state_dir=tmp_path, secrets=SecretStore(tmp_path),
                             http_transport=httpx.MockTransport(outbound))
    original = "375440001234"
    aliased = "37580440001234"
    c = svc.storage.save_whatsapp_contact("Тестовый контакт", original)
    different = svc.storage.save_whatsapp_contact("Другой контакт", original)
    for aid, phone in (("sandbox", "123"), ("regular", "456")):
        acc = ConnectedAccount(aid, "whatsapp", aid, status=AccountStatus.CONNECTED,
                               metadata={"phone_number_id": phone})
        svc.storage.save_account(acc)
        svc.storage.save_credentials(acc.id, access_token="fake-only")
    key = "JARVIS_WHATSAPP_META_TEST_RECIPIENT"
    rule = {"account_id": "sandbox", "phone_id": "123", "contact_id": c["id"], "canonical": original}
    monkeypatch.setenv(key, json.dumps(rule))

    class Approve:
        async def request_approval(self, **kwargs):
            approval.append(kwargs["args"]["parameters"]["to"])
            return True, "approved"

    async def send(selector, aid="sandbox"):
        return await svc.executor.execute_structured(
            "whatsapp_send_message", {**selector, "text": "test"}, account_id=aid,
        )

    named = {"recipient_name": c["name"]}
    assert (await send(named)).status == "denied" and not sent
    svc.policy.set_approval_manager(Approve())
    assert (await send(named)).status == "success"
    assert approval[-1] == sent[-1][1] == aliased
    assert svc.storage.get_whatsapp_contact(c["id"])["phone"] == original

    for selector, aid in ((named, "regular"), ({"to": original}, "sandbox"),
                          ({"recipient_contact_id": different["id"]}, "sandbox")):
        assert (await send(selector, aid)).status == "success"
        assert approval[-1] == sent[-1][1] == original

    monkeypatch.setenv(key, json.dumps({**rule, "phone_id": "456"}))
    assert (await send(named)).status == "success"
    assert approval[-1] == sent[-1][1] == original

    monkeypatch.setenv(key, json.dumps(rule))
    updated = "375440001235"
    svc.storage.save_whatsapp_contact(c["name"], updated, contact_id=c["id"])
    assert (await send(named)).status == "success"
    assert approval[-1] == sent[-1][1] == updated

    monkeypatch.setenv(key, "malformed")
    assert (await send(named)).status == "success"
    assert approval[-1] == sent[-1][1] == updated
