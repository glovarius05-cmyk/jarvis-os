"""Offline checks: no account, browser or Google credentials required."""

import base64
import json
from email import message_from_bytes, policy
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from app.hub.approval import ApprovalManager
from app.integrations.models import AccountStatus, ConnectedAccount
from app.integrations.providers.gmail import GmailProvider
from app.integrations.providers.google_calendar import GoogleCalendarProvider
from app.integrations.service import IntegrationService
from app.security.secrets import SecretStore

AUTH = "https://www.googleapis.com/auth/"
EMAIL = AUTH + "userinfo.email"
GMAIL = AUTH + "gmail.readonly"
CALENDAR = AUTH + "calendar.readonly"
REDIRECT = "https://personal.example.test/callback"
INTERVAL = {"time_min": "2027-02-03T09:00:00Z", "time_max": "2027-02-03T10:00:00Z"}
MESSAGE = {"to": "owner@example.test", "subject": "Тест", "body": "  Строка 1\nСтрока 2.  "}


def _service(tmp_path, handler=None, approvals=None):
    def unexpected(request):
        pytest.fail(f"Unexpected network call to {request.url.path}")

    return IntegrationService(
        state_dir=tmp_path,
        settings=SimpleNamespace(load=lambda: {"google_client_id": "synthetic"}),
        secrets=SecretStore(tmp_path),
        http_transport=httpx.MockTransport(handler or unexpected),
        approvals=approvals,
    )


@pytest.mark.parametrize(("provider", "choice", "expected"), [
    ("gmail", "read", [GMAIL, EMAIL]),
    ("gmail", "send", [GMAIL, EMAIL, AUTH + "gmail.send"]),
    ("gmail", "compose", [GMAIL, EMAIL, AUTH + "gmail.compose"]),
    ("google_calendar", "read", [CALENDAR, EMAIL]),
    ("google_calendar", "events", [CALENDAR, EMAIL, AUTH + "calendar.events"]),
])
def test_consent_presets_produce_precise_oauth_requests(tmp_path, provider, choice, expected):
    service = _service(tmp_path)
    catalog = {item["id"]: item for item in service.get_catalog()}
    presets = catalog[provider]["oauth_scope_presets"]
    assert presets[choice] == expected
    assert catalog[provider]["default_scopes"] == presets["read"]
    assert "oauth_scope_presets" not in catalog["google_sheets"]
    start = service.start_oauth(
        provider, redirect_uri=REDIRECT, custom_scopes=None if choice == "read" else presets[choice]
    )
    params = parse_qs(urlsplit(start["auth_url"]).query)
    assert params["scope"] == [" ".join(expected)]
    assert params["prompt"] == ["consent"]


@pytest.mark.parametrize(("provider", "custom"), [
    ("gmail", [GMAIL, EMAIL, AUTH + "gmail.modify"]),
    ("gmail", [GMAIL, EMAIL, AUTH + "gmail.send", AUTH + "gmail.compose"]),
    ("gmail", [GMAIL, EMAIL, AUTH + "calendar.events"]),
    ("google_calendar", [CALENDAR, EMAIL, AUTH + "calendar"]),
    ("google_calendar", [CALENDAR, EMAIL, AUTH + "gmail.send"]),
])
def test_only_allowlisted_consent_profiles(tmp_path, provider, custom):
    with pytest.raises(ValueError, match="уровней доступа"):
        _service(tmp_path).start_oauth(provider, redirect_uri=REDIRECT, custom_scopes=custom)


async def test_google_callback_rejects_extra_or_missing_grants_before_replacing_account(tmp_path):
    scopes = [GMAIL, "openid", "email"]
    calls = []

    def reply(req):
        calls.append(req.url.path)
        if req.url.path == "/token":
            return httpx.Response(200, json={"access_token": "fake", "scope": " ".join(scopes)})
        assert req.url.path.endswith("/profile")
        return httpx.Response(200, json={"emailAddress": "pilot@example.test"})

    service = _service(tmp_path, reply)
    start = service.start_oauth("gmail", redirect_uri=REDIRECT)
    response = await service.handle_oauth_callback("gmail", code="mock", state=start["state"])
    account = response["account"]
    assert account["scopes"] == [GMAIL, EMAIL]
    calls.clear()
    for scopes in ([GMAIL, EMAIL, AUTH + "gmail.send"], [EMAIL], []):
        start = service.start_oauth("gmail", redirect_uri=REDIRECT)
        with pytest.raises(ValueError, match="набор прав"):
            await service.handle_oauth_callback("gmail", code="mock", state=start["state"])
    assert calls == ["/token"] * 3
    assert service.get_account(account["id"]) == account


@pytest.mark.parametrize(("provider", "action", "scopes"), [
    (GmailProvider, "gmail_create_draft", [GMAIL, EMAIL]),
    (GmailProvider, "gmail_create_draft", [GMAIL, EMAIL, AUTH + "gmail.send"]),
    (GmailProvider, "gmail_send_draft", [GMAIL, EMAIL]),
    (GmailProvider, "gmail_send_draft", []),
    (GoogleCalendarProvider, "calendar_create_event", [CALENDAR, EMAIL]),
    (GoogleCalendarProvider, "calendar_update_event", [CALENDAR, EMAIL]),
])
async def test_writes_require_explicit_access(provider, action, scopes):
    def unexpected(request):
        pytest.fail("No API calls without the necessary access")

    integration = provider(http_transport=httpx.MockTransport(unexpected))
    account = ConnectedAccount("pilot", integration.meta.id, "pilot@example.test", scopes=scopes)
    with pytest.raises(ValueError, match="переподключите"):
        await integration.execute_action(action, MESSAGE, account, {"access_token": "fake"})


@pytest.mark.parametrize("grant", ["gmail.send", "gmail.compose", "gmail.modify"])
async def test_gmail_only_sends_approved_rendered_fields(tmp_path, grant):
    calls, prompts = [], []
    approvals = ApprovalManager(state_dir=tmp_path)

    async def answer(event):
        if event["type"] == "approval_request":
            prompts.append(event["args"])
            await approvals.resolve(event["approval_id"], approved=True)

    approvals.add_notifier(answer)

    def reply(request):
        calls.append(request)
        return httpx.Response(200, json={"id": "synthetic-message"})

    service = _service(tmp_path, reply, approvals)
    account = ConnectedAccount("pilot", "gmail", "pilot@example.test", status=AccountStatus.CONNECTED,
                               scopes=[GMAIL, EMAIL, AUTH + grant])
    service.storage.save_account(account)
    service.storage.save_credentials(account.id, access_token="fake")
    service.get_catalog()
    assert service.get_account(account.id)["scopes"] == account.scopes
    result = await service.executor.execute_structured(
        "gmail_send_draft", MESSAGE.copy(), account_id=account.id, run_mode="full",
        approval_config={"timeout_s": 1},
    )
    assert result.ok and len(calls) == len(prompts) == 1
    assert prompts[0]["parameters"] == MESSAGE and prompts[0]["account_id"] == account.id
    assert calls[0].url.path.endswith("/messages/send")
    message = message_from_bytes(base64.urlsafe_b64decode(json.loads(calls[0].content)["raw"]), policy=policy.default)
    assert message["To"] == MESSAGE["to"]
    assert message["Subject"] == MESSAGE["subject"]
    assert message.get_content() == MESSAGE["body"]
    assert not message["Cc"] and not message["Bcc"]


@pytest.mark.parametrize("change", [{"draft_id": "mutable"}, {"body": "   "}, {"subject": "Two\nlines"}])
async def test_no_ambiguous_draft_or_incomplete_letter_is_sent(change):
    def unexpected(request):
        pytest.fail("No API call for an ambiguous or incomplete letter")

    provider = GmailProvider(http_transport=httpx.MockTransport(unexpected))
    account = ConnectedAccount("pilot", "gmail", "pilot@example.test", scopes=[AUTH + "gmail.compose"])
    with pytest.raises(ValueError):
        await provider.execute_action("gmail_send_draft", MESSAGE | change, account, {"access_token": "fake"})


async def _check_free_busy(response):
    def reply(request):
        assert request.url.path.endswith("/freeBusy")
        assert json.loads(request.content)["items"] == [{"id": "primary"}]
        return response

    provider = GoogleCalendarProvider(http_transport=httpx.MockTransport(reply))
    account = ConnectedAccount("pilot", "google_calendar", "pilot@example.test", scopes=[CALENDAR, EMAIL])
    return await provider.execute_action("calendar_check_availability", INTERVAL, account, {"access_token": "fake"})


@pytest.mark.parametrize("data", [
    {}, [], {"calendars": {"elsewhere": {"busy": []}}},
    {"calendars": {"primary": {"errors": [{"reason": "notFound"}]}}},
    {"calendars": {"primary": {"busy": []}}, "groups": {"primary": {"errors": [{"reason": "unknown"}]}}},
    {"calendars": {"primary": {"errors": [{"reason": "internalError"}], "busy": []}}},
    {"calendars": {"primary": {}}}, {"calendars": {"primary": {"busy": None}}},
    {"calendars": {"primary": {"busy": {}}}}, {"calendars": {"primary": {"busy": [{"start": "incomplete"}]}}},
    {"calendars": {"primary": {"busy": []}}, "timeMin": INTERVAL["time_min"]},
    {"calendars": {"primary": {"busy": []}}, "timeMin": "2027-02-03T09:30:00Z", "timeMax": INTERVAL["time_max"]},
])
async def test_freebusy_errors_and_partial_data_are_not_free(data):
    with pytest.raises(RuntimeError, match="Занятость не подтверждена"):
        await _check_free_busy(httpx.Response(200, json=data))


@pytest.mark.parametrize("response", [httpx.Response(200, content=b"broken"), httpx.Response(503)])
async def test_freebusy_unavailable(response):
    with pytest.raises(RuntimeError, match="Занятость не подтверждена"):
        await _check_free_busy(response)


@pytest.mark.parametrize("busy", [[], [{"start": "2027-02-03T09:05:00Z", "end": "2027-02-03T09:25:00Z"}]])
async def test_valid_busy_or_free_interval(busy):
    result = await _check_free_busy(httpx.Response(200, json={
        "timeMin": "2027-02-03T10:00:00+01:00", "timeMax": "2027-02-03T11:00:00+01:00",
        "calendars": {"primary": {"busy": busy}},
    }))
    assert result["available"] is (not busy)
    assert result["busy_periods"] == busy
