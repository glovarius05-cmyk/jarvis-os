"""Fictional Personal estimates and receipts. Platform-specific tests exercise actual local OCR and PDF tools."""
import base64
import importlib.util
import io
import shutil
import sqlite3
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from app.brain import personal_documents as documents
from app.brain import personal_receipts as receipts

API = "/api/personal"
DRAFT = API + "/receipt/draft"
SAVE = API + "/receipt/confirm"
LIST = API + "/receipt/expenses"
QUOTE = API + "/estimate/draft"
PDF = API + "/estimate/pdf"
FIRST = b"\xff\xd8\xffsynthetic-one"
SECOND = b"\xff\xd8\xffsynthetic-two"
FIELDS = ("merchant", "date", "amount", "currency")
EXAMPLE = "Клиент Север; монтаж 12 метров по 18 BYN; выезд 1 по 30 BYN"
VOICE_HEADER = "Кленд Север, монтаж 12 метров по 18 белорусских рублей, выезд 1 по 30 белорусских рублей."
UNPUNCTUATED = "клиент МАКЕТ ЛАБС мантаж 12 метров по 20 белорусских рубрии выезд 1 от 30 белорусских рубрии."


def _line(text, score=1.0):
    return {"text": text, "confidence": score}


def _ocr(shop="Север", number="901923", amount="246.00 BYN"):
    return [_line("Магазин: " + shop), _line("Чек Nº " + number), _line("Дата: 15.12.2026"),
            _line("ИТОГО " + amount, 0.5)]


def _post(client, url, body):
    response = client.post(url, json=body)
    assert response.status_code == 200, response.text
    assert "no-store" in response.headers["cache-control"]
    return response.json()


def _editable(quote):
    return {"client": quote["client"], "currency": quote["currency"],
            "items": [{key: row[key] for key in ("name", "quantity", "price")} for row in quote["items"]]}


def _image(raw):
    return {"image_base64": base64.b64encode(raw).decode("ascii")}


def _approved(view):
    return {"receipt_id": view["receipt_id"], **{key: view[key] for key in FIELDS}, "confirmed": True}


def _items(client):
    response = client.get(LIST)
    assert response.status_code == 200 and "no-store" in response.headers["cache-control"]
    return response.json()["items"]


@pytest.mark.parametrize(("text", "currency", "total"), [
    (EXAMPLE, "BYN", "246.00"),
    ("Мантаж, 12 метров по 18 долларов, выезд, 1 по 30 долларов.", "USD", "246.00"),
    ("Монтаж 12 м по 18 USD; Выезд 1 × 30 USD", "USD", "246.00"),
    ("Монтаж 12 по 18 USD выезд 1 по 30 USD", "USD", "246.00"),
    ("Клиент Восток Мастер покраска стен 3 метра по 100 BYN доставка 1 по 20 BYN", "BYN", "320.00"),
    ("Заказчик: Ян дезинфекция 5 м по 10 EUR протирка 1 × 5 EUR", "EUR", "55.00"),
    ("Клиент Евро; Выезд 1 по 30 BYN", "BYN", "30.00"),
    ("Монтаж 12 метров по 18 евро + Выезд 30 евро", "EUR", "246.00"),
    ("Укладка 1 по 2.675 BYN; Сборка 3 по 0,10 BYN", "BYN", "2.98"),
    ("Укладка 0,5 по 0,01 PLN; Сборка 0,5 по 0,01 PLN", "PLN", "0.02"),
    ("Крепёж 3,5 кг по 1 002,50 RUB", "RUB", "3508.75"),
])
def test_amounts_and_voice_grammar(client, text, currency, total):
    quote = _post(client, QUOTE, {"text": text})
    assert not quote["issues"] and quote["currency"] == currency and quote["total"] == total
    assert _post(client, QUOTE, _editable(quote)) == quote


def test_recovers_observed_stt_client_header(client):
    quote = _post(client, QUOTE, {"text": VOICE_HEADER})
    assert quote == _post(client, QUOTE, {"text": EXAMPLE})
    assert quote["client"] == "Север" and quote["currency"] == "BYN"
    assert not quote["issues"] and quote["total"] == "246.00"
    assert [(item["name"], item["quantity"], item["price"], item["total"]) for item in quote["items"]] == [
        ("монтаж (метров)", "12", "18.00", "216.00"), ("выезд", "1", "30.00", "30.00"),
    ]


@pytest.mark.parametrize(("text", "unparsed"), [
    ("Кленд Север", "Кленд Север"),  # no corroborating priced item
    ("Выезд 1 по 30 BYN; Кленд Север", "Кленд Север"),  # not the first segment
    ("Клент Север; Выезд 1 по 30 BYN", "Клент Север"),  # no fuzzy guessing
    ("Кленд Север 12 м; Выезд 1 по 30 BYN", "Кленд Север 12 м"),
    ("Кленд Север по 18 BYN; Выезд 1 по 30 BYN", "Кленд Север по 18 BYN"),
    ("Кленд монтаж; Выезд 1 по 30 BYN", "Кленд монтаж"),
    ("Кленд Север; Клиент Юг; Выезд 1 по 30 BYN", "Кленд Север"),  # prefer explicit label
    ("Кленд Север; монтаж 12 м; Выезд 1 по 30 BYN", "монтаж 12 м"),  # incomplete work retained
])
def test_ambiguous_header_or_incomplete_work_is_not_dropped(client, text, unparsed):
    quote = _post(client, QUOTE, {"text": text})
    assert quote["issues"] and not quote["total"]
    assert next(item for item in quote["items"] if item["name"] == unparsed)["quantity"] == ""
    assert client.post(PDF, json=_editable(quote)).status_code == 422


def test_recovered_header_does_not_supply_currency_or_count_as_work(client):
    positions = "; выезд 1 по 30 BYN" * 50
    view = _post(client, QUOTE, {"text": "Кленд Евро" + positions})
    assert view["client"] == "Евро" and view["currency"] == "BYN"
    assert not view["issues"] and view["total"] == "1500.00" and len(view["items"]) == 50
    assert client.post(QUOTE, json={"text": "Кленд Евро" + positions + "; выезд 1 по 30 BYN"}).status_code == 422


def test_priced_work_starting_with_heard_label_remains_work(client):
    quote = _post(client, QUOTE, {"text": "Кленд Север 12 м по 18 BYN; Выезд 1 по 30 BYN"})
    assert not quote["client"] and not quote["issues"] and quote["total"] == "246.00"
    assert [item["name"] for item in quote["items"]] == ["Кленд Север (м)", "Выезд"]


@pytest.mark.parametrize("text", [
    "", "Монтаж 3 по 0 USD", "Монтаж 3 по 18", "Монтаж по 18 USD",
    "Монтаж - 2 по 13 BYN", "Монтаж минус 2 по 13 BYN", "Выезд минус 30 BYN", "Визит − 25 BYN",
    "Монтаж 3 по 10 USD; Выезд 3 по 25 EUR", "Монтаж 3 по 10 BYN; неразобранная строка",
    "Монтаж 12 по 18 выезд 1 по 30 USD", "Монтаж 1 20 по 20 BYN",
    "Монтаж 12 по 18 USD и не выполнять выезд 1 по 30 USD", "Монтаж 1 по 100 USD скидка 1 по 10 USD",
    "Монтаж 12 по 18 USD за метр выезд 1 по 30 USD", "монтаж 12 по 20 рубрии", "монтаж 12 по 20 белорусских рубрик",
    "клиент север запад неясные работы 12 по 20 BYN",
    "клиент ООО Монтаж Профи покраска стен 12 по 20 BYN",
    "клиент Иван монтаж 12 метров",
    "Монтаж 1 по 1,550.20 USD", "Монтаж 1 по -50 USD", "Монтаж 5 по 10 руб.",
])
def test_estimate_unparsed_missing_and_mixed_currency_are_not_exportable(client, text):
    quote = _post(client, QUOTE, {"text": text})
    assert quote["issues"] and not quote["total"]
    assert client.post(PDF, json=_editable(quote)).status_code == 422


def test_unpunctuated_customer_and_minimum_price_remain_reviewable(client):
    quote = _post(client, QUOTE, {"text": UNPUNCTUATED})
    assert quote == {
        "client": "МАКЕТ ЛАБС", "currency": "BYN", "total": "",
        "items": [
            {"name": "мантаж (метров)", "quantity": "12", "price": "20.00", "total": "240.00"},
            {"name": "выезд", "quantity": "1", "price": "", "total": ""},
        ],
        "issues": ["Позиция 2: продиктована минимальная цена („от 30“). Укажите точную цену."],
    }
    body = _editable(quote)
    assert client.post(PDF, json=body).status_code == 422
    body["items"][1]["price"] = "35"
    checked = _post(client, QUOTE, body)
    assert checked["total"] == "275.00" and not checked["issues"]
    stated = _post(client, QUOTE, {"text": UNPUNCTUATED.replace(" от 30", " по 30")})
    assert not stated["issues"] and stated["total"] == "270.00"


@pytest.mark.parametrize(("word", "quantity", "description"), [
    ("от", "1 ", "минимальная"), ("ОТ", "1 ", "минимальная"),
    ("от", "", "минимальная"), ("ДО", "1 ", "максимальная"),
])
def test_bounds_are_not_fixed_prices(client, word, quantity, description):
    quote = _post(client, QUOTE, {"text": f"Выезд {quantity}{word} 30 BYN"})
    assert quote["items"] == [{"name": "Выезд", "quantity": "1", "price": "", "total": ""}]
    assert description in quote["issues"][0]
    assert not quote["total"] and client.post(PDF, json=_editable(quote)).status_code == 422


@pytest.mark.parametrize("price", ["1e2", "2.3456", "-8", "0", "NaN", "1,500.23", "1 00", ""])
def test_invalid_rate_rejected(client, price):
    body = {"currency": "BYN", "items": [{"name": "Выезд", "quantity": "1", "price": price}]}
    assert _post(client, QUOTE, body)["issues"]
    assert client.post(PDF, json=body).status_code == 422


@pytest.mark.parametrize(("keep", "total"), [(1, "330.00"), (2, "300.00")])
def test_conflicting_prices_require_a_choice_before_pdf(client, monkeypatch, keep, total):
    captured = []
    monkeypatch.setattr(documents, "render", lambda quote: captured.append(quote) or b"%PDF-test")
    text = "Клиент Север, монтаж 12 метров по 20 белорусских рублей, выезд 3 по 30 BYN, ВЫЕЗД 3 по 20 BYN"
    quote = _post(client, QUOTE, {"text": text})
    assert quote["price_conflicts"] == [[1, 2]]
    assert not quote["total"] and "разные цены" in quote["issues"][0]
    assert [row["price"] for row in quote["items"]] == ["20.00", "30.00", "20.00"]
    body = _editable(quote)
    assert _post(client, QUOTE, body) == quote
    refused = client.post(PDF, json=body)
    assert refused.status_code == 422 and "разные цены" in refused.json()["detail"]
    assert "no-store" in refused.headers["cache-control"] and not captured
    body["items"] = [body["items"][0], body["items"][keep]]
    assert _post(client, QUOTE, body)["total"] == total
    assert client.post(PDF, json=body).status_code == 200
    assert len(captured) == 1 and captured[0]["total"] == total


def test_independent_price_conflicts_keep_all_rows_and_decimal_precision(client):
    text = ("Монтаж кабеля 2 м по 10,001 EUR; подъем 3 по 20 EUR; "
            "монтаж   КАБЕЛЯ 2 метров по 10.002 EUR; подъём 2 по 30 EUR; подъём 2 по 30 EUR")
    quote = _post(client, QUOTE, {"text": text})
    assert quote["price_conflicts"] == [[0, 2], [1, 3, 4]]
    assert len(quote["items"]) == 5 and not quote["total"]
    body = _editable(quote)
    body["items"][2]["name"] = "Монтаж кабеля на крыше (м)"
    assert _post(client, QUOTE, body)["price_conflicts"] == [[1, 3, 4]]
    assert client.post(PDF, json=body).status_code == 422
    body["items"][1]["name"] = "Подъём вручную"
    updated = _post(client, QUOTE, body)
    assert not updated["issues"] and len(updated["items"]) == 5 and updated["total"] == "220.00"


def test_same_rate_repeats_and_distinct_labels_and_units_remain_separate(client):
    text = ("Выезд 3 по 20 BYN; выезд 3 по 20,000 BYN; Выезд за город 3 по 30 BYN; "
            "Укладка 1 м по 5 BYN; укладка 1 м² по 10 BYN")
    quote = _post(client, QUOTE, {"text": text})
    assert not quote["issues"] and "price_conflicts" not in quote
    assert len(quote["items"]) == 5 and quote["total"] == "225.00"


def test_incomplete_dictation_is_not_silently_removed_with_a_price_conflict(client):
    text = "Выезд 3 по 30 белорусских рублей, выезд 3 по 20 белорусских рублей, выезд 3 по 20 белорусских"
    quote = _post(client, QUOTE, {"text": text})
    assert quote["price_conflicts"] == [[0, 1]] and not quote["total"]
    assert quote["items"][2]["name"] == "выезд 3 по 20 белорусских"
    body = _editable(quote)
    body["items"].pop(0)
    assert _post(client, QUOTE, body)["issues"]
    assert client.post(PDF, json=body).status_code == 422


def test_edit_then_pdf_trusts_no_totals_and_never_gets_note(client, monkeypatch):
    captured = []
    monkeypatch.setattr(documents, "render", lambda quote: captured.append(quote) or b"%PDF-test")
    quote = _post(client, QUOTE, {"text": EXAMPLE})
    assert quote["client"] == "Север" and not captured
    body = _editable(quote)
    body["items"][1]["price"] = "31"
    assert client.post(PDF, json={**body, "total": "1"}).status_code == 422
    assert client.post(PDF, json={**body, "text": "Never sent"}).status_code == 422
    assert not captured
    response = client.post(PDF, json=body)
    assert response.headers["content-type"] == "application/pdf"
    assert captured == [_post(client, QUOTE, body)] and captured[0]["total"] == "247.00"


def test_ocr_missing_ambiguous_uncertain_and_no_largest_number_heuristic():
    fields, number = receipts.read_lines(_ocr())
    assert fields["uncertain"] == ["amount", "currency"]
    shaky = _ocr()
    shaky[1] = _line("Чек № Q20I", 0.5)
    assert receipts.read_lines(shaky)[1] == ""
    assert number == "901923" and fields["amount"] == "246.00" and fields["date"] == "2026-12-15"
    view, _ = receipts.read_lines([_line("Магазин: Север"), _line("Дата: 15.12.2026"), _line("НАЛИЧНЫЕ 1200 BYN")])
    assert "amount" in view["uncertain"] and not view["amount"]
    assert view["date"] == "2026-12-15"
    view, _ = receipts.read_lines(_ocr() + [_line("TOTAL 150 USD"), _line("Дата: 16.12.2026")])
    assert {"currency", "amount", "date"} <= set(view["uncertain"])
    assert view["issues"] and not any(view[key] for key in ["amount", "currency", "date"])


def test_ticket_not_an_expense_no_raw_ocr_stored_and_invalid_confirmation_blocked(client, container, monkeypatch):
    monkeypatch.setattr(documents, "recognize", lambda data: _ocr() + [_line("sensitive-text-not-for-storage")])
    view = _post(client, DRAFT, _image(FIRST))
    assert not _items(client)
    raw = (container.paths.state_dir / "personal_expenses.sqlite3").read_bytes()
    assert not any(value in raw for value in [FIRST, view["receipt_id"].encode(), "Север".encode(),
                                               b"sensitive-text-not-for-storage", b"901923", b"246.00"])
    for key, value in [
        ("confirmed", False), ("confirmed", "true"), ("merchant", ""), ("amount", "2.675"),
        ("currency", "ZZZ"), ("amount", "1 00"), ("date", "2026-02-29"), ("date", "15.12.26"),
        ("amount", "1,234.00"), ("amount", True), ("internal_note", "DO_NOT_RETURN"),
    ]:
        response = client.post(SAVE, json={**_approved(view), key: value})
        assert response.status_code == 422 and "DO_NOT_RETURN" not in response.text
    assert not _items(client)
    assert client.post(SAVE, json={**_approved(view), "receipt_id": "x" * 43}).status_code == 409
    monkeypatch.setattr(receipts.time, "time", lambda: 9_999_999_999)
    assert client.post(SAVE, json=_approved(view)).status_code == 409
    assert not _items(client)


def test_uncertain_corrected_manually_and_post_commit_retry(client, monkeypatch):
    monkeypatch.setattr(documents, "recognize", lambda data: [])
    view = _post(client, DRAFT, _image(FIRST))
    assert set(view["uncertain"]) == set(FIELDS) and not _items(client)
    assert client.post(SAVE, json=_approved(view)).status_code == 422
    corrected = {**_approved(view), "merchant": "Север", "date": "15.12.2026",
                 "amount": "1 234,50", "currency": "byn"}
    first = _post(client, SAVE, corrected)
    replay = _post(client, SAVE, {**corrected, "amount": "1"})
    assert replay["duplicate"] and first["expense_id"] == replay["expense_id"]
    assert _items(client) == [{"expense_id": first["expense_id"], "merchant": "Север", "date": "2026-12-15",
                               "amount": "1234.50", "currency": "BYN"}]
    assert _post(client, DRAFT, _image(FIRST))["duplicate"]


def test_concurrent_confirmations_reupload_and_distinct_receipts(client, monkeypatch):
    monkeypatch.setattr(documents, "recognize", lambda raw: _ocr(shop="СЕВЕР" if raw == SECOND else "Север"))
    a, b = [_post(client, DRAFT, _image(raw)) for raw in (FIRST, SECOND)]
    assert not a["duplicate"] and not b["duplicate"] and not _items(client)
    with ThreadPoolExecutor(max_workers=4) as pool:
        events = list(pool.map(lambda v: _post(client, SAVE, _approved(v)), (a, a, b, b)))
    assert len({event["expense_id"] for event in events}) == 1
    assert sum(not event["duplicate"] for event in events) == 1
    assert len(_items(client)) == 1
    for raw in [FIRST, SECOND, FIRST + b"reencoded"]:
        duplicate = _post(client, DRAFT, _image(raw))
        assert duplicate["duplicate"]
        assert _post(client, SAVE, {**_approved(duplicate), "amount": "7"})["duplicate"]
    assert len(_items(client)) == 1
    for n, fields in enumerate([_ocr(shop="Юг"), _ocr(number="901924")]):
        monkeypatch.setattr(documents, "recognize", lambda raw: fields)
        different = _post(client, DRAFT, _image(FIRST + bytes([n])))
        assert not different["duplicate"] and not _post(client, SAVE, _approved(different))["duplicate"]
    assert len(_items(client)) == 3


def test_failed_write_rolls_back_then_manual_retry(client, container, monkeypatch):
    monkeypatch.setattr(documents, "recognize", lambda raw: _ocr())
    body = _approved(_post(client, DRAFT, _image(FIRST)))
    with sqlite3.connect(container.paths.state_dir / "personal_expenses.sqlite3") as db:
        db.execute("""CREATE TRIGGER qa_failure AFTER INSERT ON expenses
                      BEGIN SELECT RAISE(ABORT, 'do-not-leak'); END""")
        response = client.post(SAVE, json=body)
        assert response.status_code == 503 and "do-not-leak" not in response.text and not _items(client)
        db.execute("DROP TRIGGER qa_failure")
    assert not _post(client, SAVE, body)["duplicate"] and len(_items(client)) == 1


def test_bad_image_and_no_cloud_fallback(client, monkeypatch):
    def offline(data):
        raise documents.LocalDocumentsUnavailable
    monkeypatch.setattr(documents, "recognize", offline)
    assert client.post(DRAFT, json=_image(FIRST)).status_code == 503
    for payload in [_image(b"<svg/>"), {"image_base64": "not base64"}, {"image_base64": True}]:
        assert client.post(DRAFT, json=payload).status_code == 422
    monkeypatch.setattr(receipts, "MAX_BYTES", 4)
    assert client.post(DRAFT, json=_image(FIRST)).status_code == 422
    assert not _items(client)


@pytest.mark.skipif(sys.platform != "darwin" or not shutil.which("swiftc"), reason="Mac with Swift required")
def test_mac_real_vision_jpeg_png_and_searchable_cyrillic_pdf(client, tmp_path, caplog):
    fixture = tmp_path / "synthetic"
    subprocess.run(["/usr/bin/swiftc", str(Path(__file__).with_name("personal_finance_fixture.swift")), "-o", str(fixture)],
                   check=True, timeout=120)
    for kind in ("png", "jpeg"):
        image = subprocess.check_output([str(fixture), kind], timeout=20)
        view = _post(client, DRAFT, _image(image))
        assert [view[k] for k in FIELDS] == ["Север", "2026-12-15", "246.00", "BYN"]
        assert view["duplicate"] == (kind == "jpeg")
        if not view["duplicate"]:
            _post(client, SAVE, _approved(view))
    assert len(_items(client)) == 1
    assert client.post(DRAFT, json=_image(FIRST)).status_code == 422  # invalid JPEG with real magic
    quote = _editable(_post(client, QUOTE, {"text": VOICE_HEADER}))
    response = client.post(PDF, json=quote)
    assert response.content.startswith(b"%PDF-")
    def extract(content):
        return subprocess.check_output([str(fixture), "read"], input=content, timeout=20).decode()
    text = extract(response.content)
    assert "Заказчик: Север" in text and "монтаж" in text and "Итого 246.00 BYN" in text
    assert "Кленд" not in text and "216.00" in text and "30.00" in text
    fixed = _post(client, QUOTE, {"text": UNPUNCTUATED.replace(" от 30", " по 30")})
    text = extract(client.post(PDF, json=_editable(fixed)).content)
    assert "Заказчик: МАКЕТ ЛАБС" in text and "Итого 270.00 BYN" in text and "240.00" in text
    many = {**quote, "items": [{"name": "Монтажные работы " * 6, "quantity": "1", "price": "100"}] * 50}
    text = extract(client.post(PDF, json=many).content)
    assert int(text.splitlines()[0]) > 1 and text.count("Итого") == 1 and "5000.00 BYN" in text
    assert "Север" not in caplog.text and "901923" not in caplog.text


@pytest.mark.skipif(sys.platform != "linux", reason="Linux document worker required")
def test_linux_real_tesseract_receipt_and_searchable_cyrillic_pdf(client, caplog):
    font = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
    if not font.is_file() or not Path("/usr/bin/tesseract").is_file() or not shutil.which("pdftotext"):
        pytest.skip("Ubuntu document packages and poppler-utils required")
    if not all(importlib.util.find_spec(name) for name in ("PIL", "reportlab")):
        pytest.skip("Linux Python document dependencies required")
    languages = subprocess.check_output(
        ["/usr/bin/tesseract", "--list-langs"], text=True, timeout=10,
    ).splitlines()
    if not {"rus", "eng", "bel", "pol"}.issubset(languages):
        pytest.skip("Packaged Tesseract languages required")
    from PIL import Image, ImageDraw, ImageFont

    image = Image.new("RGB", (920, 500), color="white")
    ImageDraw.Draw(image).multiline_text(
        (35, 35), "Магазин: Север\nЧек № 901923\nДата: 15.12.2026\nИТОГО 246.00 BYN",
        fill="black", font=ImageFont.truetype(str(font), 39), spacing=24,
    )
    for kind in ("PNG", "JPEG"):
        raw = io.BytesIO()
        image.save(raw, kind)
        draft = _post(client, DRAFT, _image(raw.getvalue()))
        assert [draft[key] for key in FIELDS] == ["Север", "2026-12-15", "246.00", "BYN"]
        assert draft["duplicate"] == (kind == "JPEG")
        if kind == "PNG":
            _post(client, SAVE, _approved(draft))
    assert len(_items(client)) == 1
    assert client.post(DRAFT, json=_image(FIRST)).status_code == 422
    quote = _editable(_post(client, QUOTE, {"text": VOICE_HEADER}))

    def extract(content):
        assert content.startswith(b"%PDF-")
        return subprocess.check_output(
            ["pdftotext", "-layout", "-", "-"], input=content, timeout=15,
        ).decode()

    printed = extract(client.post(PDF, json=quote).content)
    assert all(word in printed for word in ("Заказчик: Север", "монтаж", "216.00", "30.00", "246.00 BYN"))
    assert printed.count("Итого") == 1
    many = {**quote, "items": [{"name": "Монтажные работы " * 6, "quantity": "1", "price": "100"}] * 50}
    printed = extract(client.post(PDF, json=many).content)
    assert printed.count("Работы и материалы") > 1 and printed.count("Итого") == 1
    assert "5000.00 BYN" in printed and "Север" not in caplog.text and "901923" not in caplog.text


def test_expense_db_rejects_symlinks_and_uses_private_permissions(client, container, tmp_path):
    path = container.paths.state_dir / "personal_expenses.sqlite3"
    external = tmp_path / "do-not-write"
    external.write_bytes(b"untouched")
    path.symlink_to(external)
    failed = client.get(LIST)
    assert failed.status_code == 503 and "no-store" in failed.headers["cache-control"]
    assert external.read_bytes() == b"untouched"
    path.unlink()
    assert not _items(client)
    assert path.stat().st_mode & 0o777 == 0o600


def test_private_limits_even_for_chunked_requests(client):
    response = client.post(QUOTE, content=iter([b'{"text":"', b"X" * 131072, b'"}']),
                           headers={"Content-Type": "application/json"})
    assert response.status_code == 413 and "no-store" in response.headers["cache-control"]
    assert "XXXX" not in response.text
    malformed = client.post(DRAFT, json={"image_base64": "PRIVATE", "wrong_field": "PRIVATE"})
    assert malformed.status_code == 422 and "no-store" in malformed.headers["cache-control"]
    assert "PRIVATE" not in malformed.text


@pytest.mark.parametrize(("secondary", "expected"), [
    ([("UTOFO 246.00 BYN", 112, 40)], "ИТОГО 246.00 BYN"),
    ([("UTOFO 246.00 BYN", 170, 40)], "ИТОГО 246.00 ВУМ"),
    ([("UTOFO 246.00 BYN", 110, 430)], "ИТОГО 246.00 ВУМ"),
    ([("UTOFO 247.00 BYN", 110, 40)], "ИТОГО 246.00 ВУМ"),
    ([("UTOFO 246.00 BYM", 110, 40)], "ИТОГО 246.00 ВУМ"),
    ([("UTOFO 246.00 BYN", 110, 40), ("UTOFO 246.00 PLN", 111, 40)], "ИТОГО 246.00 ВУМ"),
])
def test_linux_currency_recovery_requires_exact_code_amount_and_row(secondary, expected):
    from app.brain.personal_documents_linux import _recover_total_codes

    lines = [{"text": "ИТОГО 246.00 ВУМ", "confidence": 0.95, "top": 110, "bottom": 130, "left": 40, "right": 390}]
    _recover_total_codes(lines, [{"text": value, "top": top, "bottom": top + 20,
                                  "left": left, "right": left + 350}
                                 for value, top, left in secondary])
    assert lines[0]["text"] == expected
    if expected.endswith("BYN"):
        fields, _ = receipts.read_lines(lines)
        assert fields["currency"] == "BYN" and "currency" in fields["uncertain"]
