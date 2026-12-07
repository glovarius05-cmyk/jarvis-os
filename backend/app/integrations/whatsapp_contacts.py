"""Resolve one WhatsApp destination before requesting approval."""

import json
import re
import unicodedata
from difflib import get_close_matches
from typing import Any


def normalize_phone(value: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"\+?[0-9 ()-]{8,28}", value.strip()):
        raise ValueError("Укажите номер с международным кодом страны.")
    digits = re.sub(r"[^0-9]", "", value)
    if not re.fullmatch(r"[1-9][0-9]{7,14}", digits):
        raise ValueError("Укажите номер с международным кодом страны.")
    return digits


def normalize_name(value: str) -> str:
    if not isinstance(value, str) or len(value) > 100:
        raise ValueError("Укажите имя длиной от 1 до 100 символов.")
    name = " ".join(unicodedata.normalize("NFKC", value).split())
    if not 1 <= len(name) <= 100 or not all(
        c in " -'’." or unicodedata.category(c)[0] in "LMN" for c in name
    ):
        raise ValueError("Имя может содержать буквы, цифры, пробелы, дефис, точку и апостроф.")
    return name


def resolve_recipient(args: dict[str, Any], storage: Any) -> dict[str, Any]:
    selectors = [k for k in ("to", "recipient_name", "recipient_contact_id") if k in args]
    if len(selectors) != 1:
        raise ValueError("Укажите одного получателя: номер, сохранённое имя или ID контакта.")
    if selectors[0] == "to":
        return {**args, "to": normalize_phone(args["to"])}
    if selectors[0] == "recipient_name":
        name = normalize_name(args["recipient_name"]).casefold()
        contacts = storage.list_whatsapp_contacts()
        matches = [c for c in contacts if c["name"].casefold() == name]
        if not matches:
            alternatives = get_close_matches(name, sorted({c["name"].casefold() for c in contacts}), n=3, cutoff=0.72)
            related = [c for key in alternatives for c in contacts if c["name"].casefold() == key][:3]
            if related:
                choices = "; ".join(f"{c['name']} (…{c['phone'][-4:]})" for c in related)
                raise ValueError(f"Точного совпадения нет. Похожие контакты: {choices}. Попросите пользователя уточнить; не отправляйте автоматически.")
            raise ValueError("Точного совпадения нет. Уточните сохранённое имя или номер.")
        if len(matches) != 1:
            choices = "; ".join(f"{c['name']} (…{c['phone'][-4:]}, ID {c['id']})" for c in matches[:10])
            raise ValueError(f"Несколько совпадений. Не отправляйте без выбора пользователя: {choices}")
        contact = matches[0]
    else:
        cid = args["recipient_contact_id"]
        if not isinstance(cid, str) or not re.fullmatch(r"[0-9a-f]{32}", cid):
            raise ValueError("Некорректный ID контакта.")
        contact = storage.get_whatsapp_contact(cid)
        if not contact:
            raise ValueError("Контакт не найден.")
    return {**args, "to": contact["phone"], "recipient_name": contact["name"], "recipient_contact_id": contact["id"]}

def apply_meta_test_recipient_alias(
    args: dict[str, Any], *, account_id: str, phone_id: str, config: str,
) -> dict[str, Any]:
    """Apply the Meta sandbox's BY trunk-prefix alias to one configured contact."""
    if not config or not args.get("recipient_contact_id"):
        return args
    try:
        rule = json.loads(config)
    except (ValueError, RecursionError):
        return args
    if not isinstance(rule, dict) or set(rule) != {"account_id", "phone_id", "contact_id", "canonical"}:
        return args
    canonical = args.get("to")
    if (
        not account_id or not phone_id
        or rule["account_id"] != account_id
        or rule["phone_id"] != phone_id
        or rule["contact_id"] != args["recipient_contact_id"]
        or rule["canonical"] != canonical
        or not isinstance(canonical, str)
        or not re.fullmatch(r"375[0-9]{9}", canonical)
    ):
        return args
    return {**args, "to": "37580" + canonical[3:]}
