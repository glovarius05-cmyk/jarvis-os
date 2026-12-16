"""Personal measurement drafts. Explicit fields only are accepted for PDF generation."""
from __future__ import annotations

import re
import unicodedata
from decimal import ROUND_HALF_UP, Decimal, localcontext

from pydantic import Field

from app.brain.voice_rows import CURRENCIES, StrictBody, parse_positive_decimal

_LIMIT = Decimal("999999999999.99")
_CENT = Decimal("0.01")
_CODES = {
    "USD": r"USD|доллар(?:а|ов|ы)?|\$",
    "EUR": r"EUR|евро|€",
    "RUB": r"RUB|российск(?:ий|их|ие) руб(?:ль|ля|лей)|₽",
    "BYN": r"BYN|белорусск(?:ий|их|ие) руб(?:ль|ля|лей|рии)",
    "PLN": r"PLN|злот(?:ый|ых|ые)|zł",
}
_CURRENCY = re.compile(r"(?<![^\W\d])(?:" + "|".join(f"(?P<{code}>{rx})" for code, rx in _CODES.items()) +
                       r")(?!\w)", re.I)
# Numbers are checked again with the common parser, including grouping and precision.
_VALUE = r"[0-9]+(?:[ \u00a0\u202f][0-9]{3})*(?:[.,][0-9]+)?"
_UNIT = r"м(?:[23²³]|\.)?|метр(?:ов|а|ы)?|кв\.?\s*м|см|мм|час(?:а|ов)?|шт\.?|штук(?:а|и)?|кг|л"
_OPERATOR = r"(?P<operator>по|[×хx*]|от|до)"
_MEASUREMENT = re.compile(
    rf"(?P<name>[^\d]+?)\s+(?P<quantity>{_VALUE})\s*(?P<unit>{_UNIT})?\s*{_OPERATOR}\s*(?P<price>{_VALUE})",
    re.I,
)
_FLAT_LABELS = r"выезд|доставка|подъ[её]м|доплата|визит|погрузка|разгрузка"
_FLAT = re.compile(rf"(?P<name>{_FLAT_LABELS})\s+(?:(?P<operator>по|от|до)\s+)?(?P<price>{_VALUE})", re.I)
_WORK_START = re.compile(
    rf"(?:{_FLAT_LABELS}|монтаж|мантаж|демонтаж|ремонт|замер|укладка|установка|"
    r"покраска|сборка|сварка|замена|чистка|прокладка|шлифовка|облицовка|штукатурка|грунтовка)\b",
    re.I,
)
_BLOCKED_START = re.compile(
    r"(?:и\s+)?(?:без|не|за|от|до|итого|всего|кроме|вместо|скидка|аванс|предоплата|оплачено|клиент|заказчик)\b", re.I,
)
_NEGATIVE_NAME_END = re.compile(r"(?:[-−–—+]|\bминус)\s*$", re.I)
_NAME_STOPWORDS = {"и", "по", "от", "до", "без", "за", "не"}
_CLIENT_HEADER = re.compile(r"(?:клиент|заказчик)(?:[ \t]*:[ \t]*|[ \t]+)(?P<tail>.+)", re.I)
_MONEY_OR_MEASURE = re.compile(
    rf"(?<!\w)(?:[0-9]+\s*(?:{_UNIT}|по|от|до)\b|(?:по|от|до)\s+[0-9]|[0-9]+\s*[×хx*]\s*[0-9])",
    re.I,
)
# An observed local STT substitution, not fuzzy matching. Only a first,
# delimited segment with a single name can recover a misheard header.
_HEARD_CLIENT = re.compile(r"(?i:кленд)(?:[ \t]*:[ \t]*|[ \t]+)(?P<client>[А-ЯЁ][А-ЯЁа-яё]{1,47})")
_UNSAFE_NAME = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029\u202a-\u202e\u2066-\u2069\ud800-\udfff\ufffe\uffff]")


class Measurement(StrictBody):
    text: str = Field(max_length=6000)


class Item(StrictBody):
    name: str = Field(default="", max_length=500)
    quantity: str = Field(default="", max_length=64)
    price: str = Field(default="", max_length=64)


class Estimate(StrictBody):
    client: str = Field(default="", max_length=500)
    currency: str = Field(default="", max_length=32)
    items: list[Item] = Field(default_factory=list, max_length=50)


def _item_name(name: str, unit: str = "") -> str:
    return name.strip() + (f" ({unit})" if unit else "")


def _priced_item(text: str) -> tuple[Item, str] | None:
    """Recognize one bounded work item, never interpret 'from/to' as fixed."""
    if len(text) > 500 or _BLOCKED_START.match(text):
        return None
    measured = _MEASUREMENT.fullmatch(text)
    fixed = _FLAT.fullmatch(text) if measured is None else None
    match = measured or fixed
    if match is None:
        return None
    quantity = measured["quantity"] if measured else "1"
    rate = match["price"]
    if len(quantity) > 64 or len(rate) > 64 or _NEGATIVE_NAME_END.search(match["name"]):
        return None
    name = _item_name(match["name"], (measured["unit"] or "") if measured else "")
    operator = (match["operator"] or "").lower()
    if operator in ("от", "до"):
        minimum = operator == "от"
        side = "минимальная" if minimum else "максимальная"
        bound = "от" if minimum else "до"
        return Item(name=name, quantity=quantity), f"продиктована {side} цена („{bound} {rate}“). Укажите точную цену."
    return Item(name=name, quantity=quantity, price=rate), ""


def _clean_work_prefix(text: str) -> str:
    # An optional spoken conjunction is safe only before a known work label.
    rest = re.sub(r"^и\s+(?=\S)", "", text, count=1, flags=re.I)
    return rest if _WORK_START.match(rest) else text


def _first_position(text: str) -> bool:
    for currency in _CURRENCY.finditer(text):
        if _priced_item(text[:currency.start()].strip()) is not None:
            return True
    return _priced_item(text) is not None


def _split_client(name_and_work: str) -> tuple[str, str] | None:
    """Separate a name only at a unique work-label or letter-case boundary."""
    names = []
    work_labels: list[tuple[str, str]] = []
    case_changes: list[tuple[str, str]] = []
    for token in re.finditer(r"\S+", name_and_work):
        word = token[0].strip('«»„“”"')
        if names and token.start() <= 120:
            rest = name_and_work[token.start():]
            explicit_work = _WORK_START.match(rest)
            # An unknown work label is acceptable after a visibly named client,
            # e.g. title-case or uppercase name followed by a lowercase work.
            changes_case = bool(word and word[0].islower() and all(name[0].isupper() for name in names))
            if (explicit_work or changes_case) and _first_position(rest):
                selection = (name_and_work[:token.start()].rstrip(), rest)
                if explicit_work:
                    work_labels.append(selection)
                else:
                    case_changes.append(selection)
        if (len(names) == 8
                or word.casefold() in _NAME_STOPWORDS
                or not all(piece.isalpha() for piece in re.split("[-'’]", word))):
            break
        names.append(word)
    candidates = work_labels or case_changes
    return candidates[0] if len(candidates) == 1 else None


def _split_positions(text: str, currencies: set[str]) -> list[tuple[Item, str]]:
    """Without punctuation, only a recognized rate plus currency ends a row."""
    rows: list[tuple[Item, str]] = []
    start = 0
    for currency in _CURRENCY.finditer(text):
        prefix = text[start:currency.start()].strip()
        candidate = _priced_item(_clean_work_prefix(prefix))
        if candidate is not None:
            rows.append(candidate)
            if currency.lastgroup:
                currencies.add(currency.lastgroup)
            start = currency.end()
    remainder = text[start:].strip()
    if not remainder:
        return rows
    # A standalone code can apply to all items; other unread pieces remain
    # visible in the draft rather than disappearing from a quote.
    codes = {match.lastgroup for match in _CURRENCY.finditer(remainder) if match.lastgroup}
    currencies.update(codes)
    if _CURRENCY.fullmatch(remainder):
        return rows
    candidate = _priced_item(_clean_work_prefix(remainder))
    if candidate:
        rows.append(candidate)
    else:
        rows.append((Item(name=remainder), ""))
    return rows


def _dictated(text: str, issues: list[str]) -> tuple[Estimate, dict[int, str]]:
    """Conservative grammar. Preserve unrecognized lines for human correction."""
    # A pause before a number ("монтаж, 12 м ...") isn't a new work item.
    text = re.sub(r"(?<=[^\W\d]),\s*(?=[0-9])", " ", text)
    parts = [
        part for token in re.split(r"[;\n+]|\.(?=\s+\D)|,(?![0-9])", text)
        if (part := token.strip().rstrip(".").strip())
    ]
    heard_client = _HEARD_CLIENT.fullmatch(parts[0]) if parts else None
    currencies: set[str] = set()
    parsed: list[tuple[Item, str]] = []
    client = ""
    for part in parts[1:] if heard_client else parts:
        customer = _CLIENT_HEADER.fullmatch(part)
        if customer and not client:
            tail = customer["tail"]
            if split := _split_client(tail):
                client, part = split
            elif _MONEY_OR_MEASURE.search(tail) or (_CURRENCY.search(tail) and re.search(r"[0-9]", tail)):
                # The header may contain a job but no reliable start of work.
                # Don't bury it in the customer name or guess numbers.
                issues.append("Отделите имя заказчика от работ точкой с запятой.")
                parsed.append((Item(name=part), ""))
                continue
            else:
                client = tail.strip()
                continue
        parsed.extend(_split_positions(part, currencies))
    if heard_client:
        # An observed STT substitution needs a separate priced work item.
        if not client and any(item.quantity and item.price for item, _ in parsed):
            client = heard_client["client"]
        else:
            parsed.insert(0, (Item(name=parts[0]), ""))
    if len(parsed) > 50:
        raise ValueError("Сократите замер до 50 позиций, не более 500 знаков каждая.")
    if len(currencies) > 1:
        issues.append("В замере несколько валют. Разделите сметы: курс автоматически не применяется.")
    draft = Estimate(client=client, currency=next(iter(currencies)) if len(currencies) == 1 else "",
                     items=[item for item, _ in parsed])
    return draft, {idx: warning for idx, (_, warning) in enumerate(parsed, 1) if warning}


def _decimal(value: Decimal, *, money: bool = False) -> str:
    return f"{value:.2f}" if money and value == value.quantize(_CENT) else format(value.normalize(), "f")


def _work_key(name: str) -> str:
    """Compare labels only. Never change the wording used in the draft or PDF."""
    key = " ".join(unicodedata.normalize("NFC", name).casefold().split()).replace("ё", "е")
    # The parser keeps dictated units in parentheses. Treat only equivalent
    # spellings as the same unit; a square metre is not a linear metre.
    key = re.sub(r"\((?:метр(?:ов|а|ы)?|м\.?)\)$", "(м)", key)
    key = re.sub(r"\((?:кв\.?\s*м|м2)\)$", "(м²)", key)
    key = re.sub(r"\(м3\)$", "(м³)", key)
    key = re.sub(r"\(час(?:а|ов)?\)$", "(час)", key)
    return re.sub(r"\((?:шт\.?|штук(?:а|и)?)\)$", "(шт)", key)


def _price_conflicts(lines: list[dict]) -> list[list[int]]:
    """Return zero-based groups without dropping repeats or suggesting a winner."""
    groups: dict[str, list[int]] = {}
    for index, line in enumerate(lines):
        if line["total"] and line["name"]:
            groups.setdefault(_work_key(line["name"]), []).append(index)
    # Prices have already been normalized as decimal strings including mills.
    return [group for group in groups.values() if len({lines[i]["price"] for i in group}) > 1]


def calculate(body: Measurement | Estimate) -> dict:
    issues: list[str] = []
    draft, price_notes = _dictated(body.text, issues) if isinstance(body, Measurement) else (body, {})
    currency = draft.currency.strip().upper()
    client = draft.client.strip()
    if len(client) > 120 or _UNSAFE_NAME.search(client):
        issues.append("Проверьте имя заказчика: до 120 знаков в одну строку.")
    if currency not in CURRENCIES:
        issues.append("Укажите одну валюту: BYN, RUB, USD, EUR или PLN.")
    if not draft.items:
        issues.append("Добавьте хотя бы одну позицию.")
    result = []
    total = Decimal(0)
    # A 12+3 digit quantity times a 12+3 digit rate needs >28 places
    # before rounding. Don't let the process-wide Decimal context change cents.
    with localcontext() as context:
        context.prec = 36
        for idx, item in enumerate(draft.items, 1):
            line = {**item.model_dump(), "name": item.name.strip(), "total": ""}
            result.append(line)
            if not line["name"] or len(line["name"]) > 120 or _UNSAFE_NAME.search(line["name"]):
                issues.append(f"Позиция {idx}: укажите название до 120 знаков в одну строку.")
            if idx in price_notes:
                issues.append(f"Позиция {idx}: {price_notes[idx]}")
                try:
                    qty = parse_positive_decimal(item.quantity, fractional_digits=3)
                    line["quantity"] = _decimal(qty)
                except ValueError:
                    issues.append(f"Позиция {idx}: проверьте количество.")
                continue
            try:
                qty = parse_positive_decimal(item.quantity, fractional_digits=3)
                price = parse_positive_decimal(item.price, fractional_digits=3)
            except ValueError:
                issues.append(f"Позиция {idx}: проверьте количество и цену (больше нуля, до трёх знаков после запятой).")
                continue
            amount = (qty * price).quantize(_CENT, rounding=ROUND_HALF_UP)
            if not _CENT <= amount <= _LIMIT:
                issues.append(f"Позиция {idx}: итог должен быть от 0,01 до 999 999 999 999,99.")
                continue
            line.update(quantity=_decimal(qty), price=_decimal(price, money=True), total=str(amount))
            total += amount
    if total > _LIMIT:
        issues.append("Сумма сметы слишком велика.")
    conflicts = _price_conflicts(result)
    for group in conflicts:
        numbers = ", ".join(str(i + 1) for i in group)
        issues.append(f"Позиции {numbers}: разные цены за одну работу. Выберите одну позицию или уточните названия.")
    quote = {"client": client, "currency": currency, "items": result, "total": "" if issues else str(total), "issues": issues}
    if conflicts:
        quote["price_conflicts"] = conflicts
    return quote
