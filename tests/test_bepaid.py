import asyncio
import base64
import json

import httpx
import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from app.integrations.models import RiskLevel
from app.integrations.providers.bepaid import BePaidProvider

SECRET = "sample-secret"
SHOP = "123"
ARGS = {"order_id": "order-42", "amount_minor": 12000, "description": "Заказ 42", "method": "credit_card"}
CHECKOUT_TOKEN = "sandbox-token-12345"
LINK = "https://checkout.bepaid.by/v2/checkout?token=" + CHECKOUT_TOKEN


@pytest.fixture()
def signing_key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def configure(container, signing_key, handler):
    public = signing_key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo,
    ).decode()
    provider = container.integrations.registry.get_provider("bepaid")
    assert isinstance(provider, BePaidProvider)
    provider._http_transport = httpx.MockTransport(handler)
    result = asyncio.run(container.integrations.connect_api_key(
        "bepaid", api_key=SECRET, extra={"shop_id": SHOP, "public_key": public, "erip_service_no": "12345678"},
    ))
    aid = result["account"]["id"]
    return provider, container.integrations.storage.get_account(aid), container.integrations.storage.get_credentials(aid)


def balance(request):
    assert request.headers["authorization"] == "Basic " + base64.b64encode(f"{SHOP}:{SECRET}".encode()).decode()
    assert request.headers["x-api-version"] == "2"
    assert json.loads(request.content) == {"request": {"currency": "BYN"}}
    return httpx.Response(200, json={"status": "successful"})


def test_checkout_approval_dedup_and_signed_notification(container, client, monkeypatch, signing_key):
    monkeypatch.setenv("JARVIS_BEPAID_WEBHOOK_ORIGIN", "https://jarvis.example.test")
    calls = []
    def handle(request):
        if request.url.path == "/balance":
            return balance(request)
        assert request.url.host == "checkout.bepaid.by"
        assert request.url.path == "/ctp/api/checkouts"
        data = json.loads(request.content)["checkout"]
        calls.append(data)
        assert data["test"] is True and data["transaction_type"] == "payment"
        assert data["order"]["amount"] == 12000 and data["order"]["currency"] == "BYN"
        assert data["payment_method"] == {"types": ["credit_card"]}
        assert data["settings"]["notification_url"].startswith("https://jarvis.example.test/hooks/bepaid/")
        return httpx.Response(200, json={"checkout": {"token": CHECKOUT_TOKEN, "redirect_url": LINK}})

    provider, account, creds = configure(container, signing_key, handle)
    assert provider.list_actions()[0].risk_level == RiskLevel.SENSITIVE
    executor = container.integrations.executor
    executor._policy.set_approval_manager(None)
    denial = asyncio.run(executor.execute_structured("bepaid_create_checkout", ARGS, account_id=account.id,
                                                    approval_config={"auto_approve_tools": ["bepaid_create_checkout"]}))
    assert denial.status == "denied"
    assert calls == []

    class Approve:
        async def request_approval(self, **_kwargs):
            return True, "test approval"
    executor._policy.set_approval_manager(Approve())
    result = asyncio.run(executor.execute_structured("bepaid_create_checkout", ARGS, account_id=account.id))
    assert result.status == "success" and result.result["checkout_url"] == LINK
    second = asyncio.run(provider.execute_action("bepaid_create_checkout", ARGS, account, creds))
    assert second["checkout_url"] == LINK and len(calls) == 1
    assert CHECKOUT_TOKEN.encode() not in provider._db.read_bytes()
    assert SECRET.encode() not in (provider._db.parent / "integrations.sqlite3").read_bytes()
    with pytest.raises(ValueError, match="уже"):
        asyncio.run(provider.execute_action(
            "bepaid_create_checkout", {**ARGS, "amount_minor": 12001}, account, creds))

    envelope = {
        "transaction": {"type": "payment", "status": "successful", "test": True, "uid": "txn-one",
                        "tracking_id": result.result["tracking_id"], "amount": 12000, "currency": "BYN"}
    }
    raw = json.dumps(envelope).encode()
    signature = base64.b64encode(signing_key.sign(raw, padding.PKCS1v15(), hashes.SHA256())).decode()
    route = f"/hooks/bepaid/{account.id}"
    auth = "Basic " + base64.b64encode(f"{SHOP}:{SECRET}".encode()).decode()
    assert client.post(route, content=raw, headers={"Authorization": auth}).status_code == 401
    assert client.post(route, content=raw, headers={"Content-Signature": signature}).status_code == 401
    assert client.post(route, content=raw + b" ", headers={
        "Authorization": auth, "Content-Signature": signature}).status_code == 401
    assert provider._get(SHOP, ARGS["order_id"])["state"] == "awaiting_payment"
    for _ in range(2):
        assert client.post(route, content=raw, headers={
            "Authorization": auth, "Content-Signature": signature}).status_code == 200
    assert provider._get(SHOP, ARGS["order_id"])["state"] == "paid"
    assert len(asyncio.run(provider.execute_action("bepaid_list_orders", {}, account, creds))["orders"]) == 1


def test_erip_timeout_is_persisted_and_never_retried(container, signing_key):
    calls = []
    def handle(request):
        if request.url.path == "/balance":
            return balance(request)
        calls.append(json.loads(request.content)["checkout"])
        raise httpx.ReadTimeout("simulated", request=request)
    provider, account, creds = configure(container, signing_key, handle)
    args = {**ARGS, "method": "erip"}
    first = asyncio.run(provider.execute_action("bepaid_create_checkout", args, account, creds))
    assert first["status"] == "reconciliation_required" and calls[0]["test"] is True
    erip = calls[0]["payment_method"]
    assert erip["types"] == ["erip"] and erip["erip"]["service_no"] == 12345678
    result = asyncio.run(provider.execute_action("bepaid_create_checkout", args, account, creds))
    assert result["status"] == "reconciliation_required"
    assert result["tracking_id"] == first["tracking_id"] and len(calls) == 1


def test_status_checks_provider_without_exposing_token_or_personal_data(container, signing_key):
    original = {}
    def handle(request):
        if request.url.path == "/balance":
            return balance(request)
        if request.method == "POST":
            original.update(json.loads(request.content)["checkout"])
            return httpx.Response(200, json={"checkout": {"token": CHECKOUT_TOKEN, "redirect_url": LINK}})
        assert request.url.path.endswith("/" + CHECKOUT_TOKEN)
        return httpx.Response(200, json={"checkout": {
            **original, "status": "successful", "gateway_response": {"payment": {
                "type": "payment", "status": "successful", "amount": 12000, "currency": "BYN",
                "uid": "checked-payment", "email": "not-for-agent@example.invalid",
            }},
        }})
    provider, account, creds = configure(container, signing_key, handle)
    asyncio.run(provider.execute_action("bepaid_create_checkout", ARGS, account, creds))
    result = asyncio.run(provider.execute_action("bepaid_get_status", {"order_id": "order-42"}, account, creds))
    assert result["status"] == "paid" and result["amount_minor"] == 12000
    assert CHECKOUT_TOKEN not in repr(result) and "example.invalid" not in repr(result)
