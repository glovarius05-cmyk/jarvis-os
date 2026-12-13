import json
from pathlib import Path
import pytest
from httpx import ASGITransport, AsyncClient

from app.container import AppContainer
from app.main import create_app


@pytest.mark.asyncio
async def test_voice_live_status_endpoint(tmp_path: Path):
    ctr = AppContainer.build(
        state_dir=tmp_path / "state",
        brains_dir=tmp_path / "brains",
        force_login=False,
    )
    app = create_app(ctr)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://127.0.0.1") as client:
        res1 = await client.get("/api/voice/live/status")
        assert res1.status_code == 200
        data1 = res1.json()
        assert data1["configured"] is False
        assert data1["provider"] == "gemini-live"

        ctr.settings.update({"gemini_api_key": "AIzaSyTestLiveKey123"})
        res2 = await client.get("/api/voice/live/status")
        assert res2.status_code == 200
        data2 = res2.json()
        assert data2["configured"] is True
        assert "gemini-2.5-flash-native-audio" in data2["model"]


def test_voice_live_tools_and_date_instruction(tmp_path: Path):
    from app.api.routes.voice_live import _build_live_system_instruction, _build_live_tools

    ctr = AppContainer.build(
        state_dir=tmp_path / "state",
        brains_dir=tmp_path / "brains",
        force_login=False,
    )
    instr = _build_live_system_instruction(ctr, "Brain Default")
    assert "Текущая дата и время:" in instr
    assert "MSK" in instr
    assert "action_id='sheets_create_spreadsheet'" in instr

    tools = _build_live_tools()
    fn_decls = next(t["functionDeclarations"] for t in tools if "functionDeclarations" in t)
    names = {f["name"] for f in fn_decls}
    assert "web_search" in names
    assert "web_fetch" in names
    assert "jarvis_browser_navigate" in names
    assert "jarvis_browser_task" in names
    assert "vault_create_note" in names
    assert "vault_write" not in names
    note_tool = next(item for item in fn_decls if item["name"] == "vault_create_note")
    assert set(note_tool["parameters"]["required"]) == {"title", "content"}
    assert "wiki/notes" in note_tool["description"]
    assert "vault_edit" in names
    assert "vault_read" in names
    assert "vault_search" in names
    assert "vault_list" in names
    assert "zoom_list_meetings" in names
    assert "zoom_create_meeting" in names
    assert "zoom_delete_meeting" in names
    assert "gmail_search_messages" in names
    assert "gmail_get_message" in names
    assert "gmail_create_draft" in names
    assert "integration_search_tools" in names
    assert "integration_execute_tool" in names
    assert "composio_status" not in names
    assert "composio_zoom" not in names
    assert "jarvis_weather" in names
    assert "jarvis_task" in names
    assert "end_voice_conversation" in names


def test_voice_stop_phrase_detection():
    from app.api.routes.voice_live import _is_voice_stop_phrase

    assert _is_voice_stop_phrase("Джарвис, закончим разговор!") is True
    assert _is_voice_stop_phrase("Всё, завершить разговор") is True
    assert _is_voice_stop_phrase("Stop conversation please") is True
    assert _is_voice_stop_phrase("Какая сегодня погода в Москве?") is False


def test_voice_mapping_and_gender_persona(tmp_path: Path):
    from app.api.routes.voice_live import _build_live_system_instruction, _resolve_live_voice
    from app.voice.tts import resolve_edge_voice_and_pitch

    # Gemini Live voice mapping (female Edge voice -> Aoede, male -> Charon, direct Gemini -> preserved)
    assert _resolve_live_voice("ru-RU-SvetlanaNeural") == "Aoede"
    assert _resolve_live_voice("ru-RU-DmitryNeural") == "Charon"
    assert _resolve_live_voice("Kore") == "Kore"
    assert _resolve_live_voice("Fenrir") == "Fenrir"
    assert _resolve_live_voice("Zephyr") == "Zephyr"

    # Edge TTS fallback preserves male/female + pitch distinction for all 12 voices
    edge_v, edge_p = resolve_edge_voice_and_pitch("Kore")
    assert edge_v == "ru-RU-SvetlanaNeural"
    assert edge_p == "-8Hz"

    edge_v2, edge_p2 = resolve_edge_voice_and_pitch("Umbriel")
    assert edge_v2 == "ru-RU-DmitryNeural"
    assert edge_p2 == "-14Hz"

    ctr = AppContainer.build(
        state_dir=tmp_path / "state",
        brains_dir=tmp_path / "brains",
        force_login=False,
    )
    from app.integrations.models import AccountStatus, ConnectedAccount

    ctr.integrations.storage.save_account(
        ConnectedAccount(
            id="acc_voice_zoom",
            provider_id="zoom",
            account_name="Zoom",
            account_identifier="owner@example.com",
            status=AccountStatus.CONNECTED,
        )
    )
    ctr.settings.update({"composio_enabled": True, "composio_connected_apps": ["gmail", "googlecalendar", "notion"]})
    fem_instr = _build_live_system_instruction(ctr, "Brain Default", voice_name="Aoede", with_tools=True)
    assert "женском роде" in fem_instr
    assert "vault_create_note" in fem_instr
    assert "zoom (owner@example.com)" in fem_instr
    assert "gmail" in fem_instr and "googlecalendar" in fem_instr and "notion" in fem_instr
    no_tools_instr = _build_live_system_instruction(ctr, "Brain Default", voice_name="Aoede", with_tools=False)
    assert "отключены" in no_tools_instr
    male_instr = _build_live_system_instruction(ctr, "Brain Default", voice_name="Charon")
    assert "мужском роде" in male_instr



def test_voice_only_links_confirmed_created_google_spreadsheets():
    from app.api.routes.voice_live import _sheets_created_link

    args = {"action_id": "sheets_create_spreadsheet", "arguments": {"title": "QA"}}
    url = "https://docs.google.com/spreadsheets/d/QA_123/edit"
    valid = {"spreadsheet_id": "QA_123", "url": url}
    assert _sheets_created_link("integration_execute_tool", args, json.dumps(valid)) == url
    assert _sheets_created_link("integration_execute_tool", args, json.dumps({**valid, "status": "partial"})) == url
    assert not _sheets_created_link("web_fetch", args, json.dumps(valid))
    assert not _sheets_created_link("integration_execute_tool", {"action_id": "sheets_get_values"}, json.dumps(valid))
    assert not _sheets_created_link("integration_execute_tool", args, json.dumps({**valid, "status": "reconciliation_required"}))
    assert not _sheets_created_link("integration_execute_tool", args, json.dumps({**valid, "url": "https://docs.google.com.evil.invalid/test"}))
    assert not _sheets_created_link("integration_execute_tool", args, "Tool error")
