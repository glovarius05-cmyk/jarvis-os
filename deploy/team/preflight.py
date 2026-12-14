"""Lint a non-secret Jarvis Team VM inventory offline; never deploy or probe hosts."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
FIELDS = ("vm", "host", "volume", "keyset", "backup")


def unique_object(pairs: list[tuple[str, object]]) -> dict:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate JSON key")
    return result


def valid_host(host: str) -> bool:
    # Accept a plain DNS name only. Never interpret URLs, ports, or credentials.
    labels = host.split(".")
    return (
        len(host) <= 253
        and len(labels) >= 2
        and labels[-1] != "localhost"
        and bool(re.fullmatch("[a-z]{2,63}", labels[-1]))
        and all(LABEL.fullmatch(part) and not part.startswith("xn--") for part in labels)
    )


def validate(inventory: object) -> None:
    if not isinstance(inventory, dict) or set(inventory) != {"jarvis", "zulip", "jitsi"}:
        raise ValueError("Expected only jarvis, zulip and jitsi")
    users = inventory["jarvis"]
    if not isinstance(users, list) or not 2 <= len(users) <= 10:
        raise ValueError("Expected 2-10 personal VMs")
    seen = {field: set() for field in FIELDS}
    for index, entry in enumerate([*users, inventory["zulip"], inventory["jitsi"]], 1):
        if not isinstance(entry, dict) or set(entry) != set(FIELDS):
            raise ValueError(f"Entry {index}: expected vm, host, volume, keyset and backup labels only")
        for field in FIELDS:
            value = entry[field]
            if not isinstance(value, str) or not (valid_host(value) if field == "host" else LABEL.fullmatch(value)):
                raise ValueError(f"Entry {index}: invalid {field}")
            if value in seen[field]:
                raise ValueError(f"Entry {index}: shared {field}")
            seen[field].add(value)


def preview(inventory: dict, vm: str, with_chat: bool = False) -> str:
    validate(inventory)
    for user in inventory["jarvis"]:
        if user["vm"] == vm:
            url = "https://" + inventory["zulip"]["host"] if with_chat else ""
            return (
                "JARVIS_ENV=production\n"
                "JARVIS_REQUIRE_LOGIN=1\n"
                f"JARVIS_ALLOWED_HOSTS={user['host']}\n"
                f"JARVIS_TEAM_WORKSPACE_URL={url}"
            )
    raise ValueError("Select one personal Jarvis VM")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inventory", type=Path, help="Non-secret JSON inventory, not an .env file")
    parser.add_argument("--preview", metavar="VM", help="Print non-secret settings for one personal VM")
    parser.add_argument("--with-chat", action="store_true", help="Include the bare Zulip origin in the preview")
    args = parser.parse_args()
    if args.with_chat and not args.preview:
        parser.error("--with-chat requires --preview VM")
    try:
        inventory = json.loads(args.inventory.read_text(encoding="utf-8"), object_pairs_hook=unique_object)
        if args.preview:
            print(preview(inventory, args.preview, args.with_chat))
        else:
            validate(inventory)
            print(f"Inventory OK: {len(inventory['jarvis'])} Jarvis + Zulip + Jitsi. No live checks.")
    except (OSError, UnicodeError, json.JSONDecodeError, RecursionError):
        parser.error("Cannot read a valid UTF-8 JSON inventory")
    except ValueError as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
