"""Feed status lives in Obsidian properties; note bodies and paths stay intact."""
from __future__ import annotations

import re
from datetime import datetime, timezone

import yaml

from app.brain.note_tags import split_note

STATUSES = {"active", "pinned", "archived"}
STATUS_KEY = "jarvis_note_status"
CREATED_KEY = "jarvis_created_at"
_HEADER = re.compile(r"^(\ufeff?---(?:\r?\n))(.*?)(^---[ \t]*(?:\r?\n|$)|^\.\.\.[ \t]*(?:\r?\n|$))", re.M | re.S)


def _mapping(frontmatter: str) -> yaml.MappingNode:
    if len(frontmatter) > 8192:
        raise ValueError("Note properties are too large")
    try:
        node = yaml.compose(frontmatter, Loader=yaml.BaseLoader)
    except (yaml.YAMLError, RecursionError) as exc:
        raise ValueError("Note properties could not be read") from exc
    if node is None:
        return yaml.MappingNode("tag:yaml.org,2002:map", [])
    if not isinstance(node, yaml.MappingNode) or node.flow_style:
        raise ValueError("Use block-style Obsidian properties to change note status")
    return node


def _values(mapping: yaml.MappingNode, name: str) -> list:
    return [value for key, value in mapping.value if isinstance(key, yaml.ScalarNode) and key.value == name]


def status_from_properties(frontmatter: str) -> str:
    if STATUS_KEY not in frontmatter:
        return "active"
    try:
        vals = _values(_mapping(frontmatter), STATUS_KEY)
    except ValueError:
        return "active"
    value = vals[0].value if len(vals) == 1 and isinstance(vals[0], yaml.ScalarNode) else None
    return value if value in STATUSES else "active"


def set_status(text: str, status: str, created: float) -> str:
    if status not in STATUSES:
        raise ValueError("Unknown note status")
    body = text
    newline = "\r\n" if "\r\n" in text else "\n"
    match = _HEADER.match(text)
    if match:
        opening, meta, closing = match.groups()
        body = text[match.end():]
    else:
        if text.lstrip("\ufeff").splitlines()[:1] == ["---"]:
            raise ValueError("Note properties are not closed")
        opening, meta, closing = "---" + newline, "", "---" + newline
        if body.startswith("\ufeff"):
            opening = "\ufeff" + opening
            body = body[1:]
    mapping = _mapping(meta)
    statuses = _values(mapping, STATUS_KEY)
    old_creation = _values(mapping, CREATED_KEY)
    if len(statuses) > 1 or len(old_creation) > 1:
        raise ValueError("Duplicate Jarvis note properties")
    if statuses:
        lines = meta.splitlines(keepends=True)
        index = statuses[0].start_mark.line
        if (not isinstance(statuses[0], yaml.ScalarNode) or not 0 <= index < len(lines)
                or not re.match(r"^jarvis_note_status:[ \t]*[\w]+[ \t]*(?:#.*)?$", lines[index].rstrip("\r\n"))):
            raise ValueError("Jarvis note status is not a simple property")
        lines[index] = re.sub(r"(?<=:)[ \t]*[\w]+", " " + status, lines[index], count=1)
        meta = "".join(lines)
    else:
        meta += f"{STATUS_KEY}: {status}{newline}"
    if not old_creation:
        stamp = datetime.fromtimestamp(created, timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
        meta += f'{CREATED_KEY}: "{stamp}"{newline}'
    output = opening + meta + closing + body
    frontmatter, parsed_body = split_note(output)
    if status_from_properties(frontmatter) != status or parsed_body != body:
        raise ValueError("Could not safely update note properties")
    return output
