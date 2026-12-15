"""Synthetic owner-only media tests: no actual photo, personal note, model or remote account."""
import base64
import hashlib
import sqlite3
import struct
import zlib

import pytest
from fastapi import HTTPException

from app.brain import client_fragments as export
from app.brain import personal_photos as media
from app.runtime.backup import BackupManager

API = "/api/brain/media/"
VISIBLE = "Монтаж начнётся после замера."
SECOND = "Мы пришлём смету на согласование."


def note(client, text=VISIBLE, name="Вымышленная площадка"):
    saved = client.post("/api/brain/notes", json={"title": name, "content": text})
    assert saved.status_code == 201, saved.text
    body = saved.json()
    src = client.get("/api/brain/file", params={"brain": body["brain"], "path": body["path"]}).json()
    return {field: src[field] for field in ("brain", "path", "sha256")}


def chunk(kind, payload=b""):
    return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", zlib.crc32(kind + payload))


def png(*, width=1, mode=6, raw=b"\x00\xff\x00\x80\xff", extra=b"", tail=b""):
    header = struct.pack(">IIBBBBB", width, 1, 8, mode, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + extra
            + chunk(b"IDAT", zlib.compress(raw) + tail) + chunk(b"IEND"))


def url(blob):
    return "data:image/png;base64," + base64.b64encode(blob).decode("ascii")


def test_png_rgb_and_rgba_strip_metadata_and_compression_tricks():
    metadata = chunk(b"eXIf", b"GPS_SECRET") + chunk(b"tEXt", b"Title\0HIDDEN") + chunk(b"iTXt", b"SECRET")
    assert media.sanitized_image(url(png(extra=metadata))) == png()
    rgb = {"mode": 2, "raw": b"\x00\xff\x00\x80"}
    assert media.sanitized_image(url(png(**rgb, extra=metadata))) == png(**rgb)
    for bad in [
        "https://invalid.example/remote.png", "data:image/png;base64,**", url(b"<svg/>"),
        url(png(width=1601)), url(png(width=0)), url(png(mode=3)),
        url(png(raw=b"\x05xxxx")), url(png(raw=b"\x00")), url(png(raw=b"\x00" * 2_000_000)),
        url(png(extra=chunk(b"acTL"))), url(png(tail=b"HIDDEN")), url(png() + b"TAIL"),
        url(png()[:-1] + b"\0"), url(png()[:-12]), url(png(extra=chunk(b"ABCD"))),
        "x" * (media.MAX_DATA_URL + 1),
    ]:
        with pytest.raises(HTTPException):
            media.sanitized_image(bad)


def test_save_voice_lookup_ambiguity_and_source_version(client, container):
    src = note(client)
    brain = src["brain"]
    marker = {"source": src, "label": "Щит на объекте", "x": 0.25, "y": 0.75, "image": url(png())}
    upload = {**marker, "image": url(png(extra=chunk(b"tEXt", b"GPS\0HIDDEN")))}
    response = client.post(API + "markers", json=upload)
    assert response.status_code == 200 and "no-store" in response.headers["cache-control"]
    saved = response.json()["marker"]
    assert saved == {"id": saved["id"], "label": marker["label"], "x": 0.25, "y": 0.75, "source": src}
    assert client.post(API + "markers", json=marker).json()["marker"] == saved
    db = container.paths.state_dir / media.DB_FILENAME
    assert db.stat().st_mode & 0o077 == 0 and b"HIDDEN" not in db.read_bytes()
    with sqlite3.connect(db) as connection:
        assert connection.execute("SELECT COUNT(*) FROM markers").fetchone()[0] == 1

    def search(query):
        return client.post(API + "search", json={"brain": brain, "query": query}).json()["matches"]

    assert search("Метка на фото, щит на объекте.") == [saved]
    assert search("Покажи на фото, где установить щит") == [saved]
    assert search("щиток") == search("покажи фото") == search("щит в гараже") == []
    second = client.post(API + "markers", json={**marker, "label": "Щит зелёный", "x": 1, "y": 0}).json()["marker"]
    assert search("открой щит зеленый") == [second]
    assert search("Покажи щит") == [second, saved]
    req = {"brain": brain, "id": saved["id"]}
    photo = client.post(API + "photo", json=req)
    assert photo.json() == {"marker": saved, "image": url(png()), "source_status": "current"}
    assert "no-store" in photo.headers["cache-control"]
    assert client.post(API + "photo", json={**req, "brain": "Другой"}).status_code == 409
    assert client.post(API + "photo", json={**req, "id": "a"*64}).status_code == 404
    assert media.search(container.paths.state_dir, "Другой", "щит") == []
    with pytest.raises(HTTPException) as blocked:
        media.load_photo(container.paths.state_dir, "Другой", saved["id"])
    assert blocked.value.status_code == 404
    path = container.vaults.brain_path(brain) / src["path"]
    assert path.read_text() == VISIBLE
    path.write_text("A new private line.")
    changed = client.post(API + "photo", json=req)
    assert changed.json()["source_status"] == "changed" and "private line" not in changed.text
    assert client.post(API + "markers", json=upload).status_code == 409
    path.unlink()
    assert client.post(API + "photo", json=req).json()["source_status"] == "missing"


def test_marker_rejects_bad_coordinates_sources_and_oversized_storage(client, container, monkeypatch):
    src = note(client)
    marker = {"source": src, "image": url(png()), "label": "Окно", "x": 0, "y": 0}
    for changes in (
        {"x": -0.1}, {"y": 1.01}, {"x": True}, {"y": "0.5"}, {"label": "  "}, {"label": "открой фото"},
        {"source": {**src, "brain": "Другой"}}, {"source": {**src, "sha256": "0" * 64}},
        {"image": "https://example.invalid/not-local.png"}, {"image": url(b"bad")},
        {"extra": "SECRET_SENTINEL"},
    ):
        response = client.post(API + "markers", json={**marker, **changes})
        assert response.status_code in (400, 409, 422)
        assert "SECRET_SENTINEL" not in response.text and url(png()) not in response.text
    assert not (container.paths.state_dir / media.DB_FILENAME).exists()
    monkeypatch.setattr(media, "MAX_STORAGE", 1)
    assert client.post(API + "markers", json=marker).status_code == 413
    assert not media.search(container.paths.state_dir, src["brain"], "Окно")


def test_client_only_explicit_prose_and_identical_preview_download(client, container):
    # A duplicate sentence must not select the other occurrence; all non-public markup stays out.
    raw = "\r\n".join((
        "\ufeff---", "client_token: SECRET-YAML", "Hidden YAML body.", "---", "# Внутреннее", "Скрыть.",
        "### Подраздел", "Скрыть тоже.", "# Для клиента", VISIBLE, "Внутреннее: цена закупки 117",
        "[текст](https://secret.invalid/one)", "[текст][ref]", "[ref]: https://secret.invalid/two",
        "![[photo.png]]", "Внутри [[wiki/secret|алиас]] и хвост.", "<img src='foo'/>",
        "Перед <!-- SECRET-COMMENT --> после.", "<!--", "Не передавать.", "-->", "%%", "Скрыто", "%%",
        "Перейти http://hidden.invalid", "private.example", "локальный。пример", "Контакт name@example.invalid",
        "путь /local/filename.md", "Строка ^id", "Клиент:: Внутренний", "Цена: 5", "#tag",
        "НЕ выбирали меня.", SECOND, VISIBLE,
    ))
    src = note(client, raw, name="Скрытое имя файла")
    parts = client.post(API + "fragments", json={"source": src}).json()["fragments"]
    assert [p["text"] for p in parts] == [VISIBLE, "НЕ выбирали меня.", SECOND, VISIBLE]
    assert len({p["id"] for p in parts}) == len(parts)
    data = {"source": src, "ids": [parts[2]["id"], parts[0]["id"]]}
    preview = client.post(API + "preview", json=data)
    expected = (VISIBLE + "\n" + SECOND).encode("utf-8")
    sha = hashlib.sha256(expected).hexdigest()
    assert preview.json() == {"text": expected.decode(), "sha256": sha}
    confirm = {**data, "sha256": sha, "confirmed": True}
    result = client.post(API + "download", json=confirm)
    assert result.status_code == 200 and result.content == expected
    assert result.headers["content-disposition"] == 'attachment; filename="client.txt"'
    assert result.headers["content-type"] == "text/plain; charset=utf-8"
    assert "no-store" in result.headers["cache-control"] and result.headers["x-content-type-options"] == "nosniff"
    for delta in (
        {"confirmed": False}, {"confirmed": "true"}, {"sha256": "0"*64},
        {"ids": [parts[1]["id"]]}, {"ids": []}, {"ids": ["a"*64]}, {"ids": data["ids"]*2},
        {"text": "подмена"}, {"source": {**src, "brain": "Другой"}},
    ):
        res = client.post(API + "download", json={**confirm, **delta})
        assert res.status_code in (400, 409, 422) and "attachment" not in res.headers
    path = container.vaults.brain_path(src["brain"]) / src["path"]
    path.write_text(raw + "\nОдин новый абзац.")
    assert client.post(API + "preview", json=data).status_code == 409
    assert client.post(API + "download", json=confirm).status_code == 409


@pytest.mark.parametrize("hidden", [
    "<div><div>Начало</div>\nСкрыто\n</div>",
    "<div>\n<div>Вложенный</div>\nСкрыто\n</div>",
    "- ```yaml\n Скрыто\n ```",
    "~~~~\nСкрыто\n~~~~", "[[запись\nСкрыто\nконец]]",
    "## Внутреннее\n### Планы\nСкрыто\n## Итоги",
    "Для себя:\nСекретная строка.\nВторой элемент.\n## Итоги",
    "Только <!--\nСкрыто\n--> комментарий.",
    "<!-- Внешнее <!-- Внутри -->\nСкрыто\n-->",
    "## Внутренние [[материалы]]\nСкрытая строка\n## Вывод",
])
def test_nested_private_blocks(hidden):
    parts = export.fragments(hidden + "\n" + VISIBLE, "0" * 64)
    assert [part["text"] for part in parts] == [VISIBLE]


def test_media_auth_source_jail_and_request_bound(client, container, monkeypatch):
    src = note(client)
    file = container.vaults.brain_path(src["brain"]) / src["path"]
    alias = file.with_name("alias.md")
    alias.symlink_to(file)
    for path in ("wiki/notes/../notes/alias.md", "wiki/notes/alias.md", "wiki/notes/.secret.md",
                 "wiki/notes/x/data.md", "memory/MEMORY.md", str(file), "wiki/notes/a\\b.md"):
        data = {"source": {**src, "path": path}}
        assert client.post(API + "fragments", json=data).status_code == 400
    large = client.post(API + "fragments", json={"source": src, "hidden": "x" * 150_000})
    assert large.status_code == 413 and len(large.content) < 200
    monkeypatch.setattr(container.auth, "login_required", lambda: True)
    for endpoint in ("markers", "search", "photo", "fragments", "preview", "download"):
        assert client.post(API + endpoint, json={}).status_code == 401


def test_client_sentence_can_include_a_date_appointment_and_discount_not_a_network_address():
    sentence = "Замер назначен на 22.12.2026 в 10:30. Скидка 10% согласована."
    text = "\n".join([sentence, "IP 192.168.1.1", "Вложение scan.jpg", "encoded%3A%2F%2Fexample"])
    assert [f["text"] for f in export.fragments(text, "0" * 64)] == [sentence]


def test_private_photo_survives_encrypted_local_backup_but_is_not_in_the_vault(tmp_path):
    state = tmp_path / "state"
    state.mkdir()
    brains = tmp_path / "brains"
    src = {"brain": "QA", "path": "wiki/notes/Тест.md", "sha256": hashlib.sha256(VISIBLE.encode()).hexdigest()}
    source_file = brains / src["brain"] / src["path"]
    source_file.parent.mkdir(parents=True)
    source_file.write_text(VISIBLE, encoding="utf-8")
    saved = media.save_marker(state, src, url(png()), "Вымышленный щит", .25, .75)
    assert [p for p in brains.rglob("*") if p.is_file()] == [source_file]
    backup = BackupManager(state_dir=state, brains_dir=brains)
    archive = backup.create_backup(passphrase="test-fixture-not-a-secret")
    assert archive["ok"] and archive["encrypted"]
    restored = tmp_path / "restored"
    result = backup.restore_backup(
        archive["path"], target_state_dir=restored, target_brains_dir=tmp_path / "restored-brains",
        passphrase="test-fixture-not-a-secret",
    )
    assert result["ok"]
    assert media.load_photo(restored, "QA", saved["id"]) == (saved, png())
    assert (restored / media.DB_FILENAME).stat().st_mode & 0o077 == 0
