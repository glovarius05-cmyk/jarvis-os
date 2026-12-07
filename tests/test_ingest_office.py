import base64

from app.api.routes import chat as routes
from app.ingest_office import office_kind


def test_routes_common_formats_without_treating_binary_as_text():
    assert office_kind(".docx", "", b"PK") == ("fodt", ".docx")
    assert office_kind(".xlsx", "", b"PK") == ("fods", ".xlsx")
    assert office_kind(".pptx", "", b"PK") == ("fodp", ".pptx")
    assert office_kind(".data", "", b"%PDF-") == ("pdf", ".pdf")
    assert office_kind(".custom", "", "Żółta latarnia".encode()) == ("plain", ".txt")
    assert office_kind(".bin", "", bytes(range(256))) is None


def test_web_and_android_upload_original_and_return_extracted_text(client, monkeypatch):
    content = b"PK synthetic Office fixture"
    calls = []

    def reader(kind, ext, data):
        calls.append((kind, ext, data))
        return "Żółta latarnia", None

    monkeypatch.setattr(routes, "office_available", lambda: True)
    monkeypatch.setattr(routes, "read_upload", reader)
    web = client.post("/api/chat/upload", files={"file": ("brief.docx", content)})
    android = client.post("/api/chat/upload-base64", json={
        "filename": "brief.docx", "content_base64": base64.b64encode(content).decode(),
    })
    for result in (web, android):
        assert result.status_code == 200
        reply = result.json()
        assert reply["is_text"] and reply["text_content"] == "Żółta latarnia"
        assert client.get(reply["url"]).content == content
    assert calls == [("fodt", ".docx", content)] * 2


def test_plain_text_remains_available_when_worker_is_not_installed(client, monkeypatch):
    monkeypatch.setattr(routes, "office_available", lambda: False)
    res = client.post("/api/chat/upload", files={"file": ("a.txt", "привет".encode())})
    assert res.status_code == 200
    assert res.json()["text_content"] == "привет"
