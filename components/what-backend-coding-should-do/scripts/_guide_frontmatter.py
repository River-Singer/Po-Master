"""后端 living manual 的固定 frontmatter helper。"""

from __future__ import annotations

ALLOWED_AUTHORITY = ("canonical", "derived")
ALLOWED_STATUS = ("planned", "verified", "drift", "blocked")
REQUIRED_KEYS = ("id", "owner", "authority", "status")


def render_frontmatter(
    *,
    guide_id: str,
    owner: str,
    authority: str,
    status: str,
) -> str:
    if not guide_id or any(character.isspace() for character in guide_id):
        raise ValueError("guide_id 必须是无空白的稳定 ID")
    if not owner or any(character.isspace() for character in owner):
        raise ValueError("owner 必须是无空白的稳定组件 ID")
    if authority not in ALLOWED_AUTHORITY:
        raise ValueError(f"authority 必须属于 {ALLOWED_AUTHORITY}")
    if status not in ALLOWED_STATUS:
        raise ValueError(f"status 必须属于 {ALLOWED_STATUS}")
    return (
        "---\n"
        f"id: {guide_id}\n"
        f"owner: {owner}\n"
        f"authority: {authority}\n"
        f"status: {status}\n"
        "---\n"
    )


def parse_frontmatter(text: str) -> dict[str, str] | None:
    if not text.startswith("---\n"):
        return None
    end = text.find("\n---\n", 4)
    if end == -1:
        return None
    parsed: dict[str, str] = {}
    for line in text[4:end].splitlines():
        key, separator, value = line.partition(":")
        if not separator or not key.strip() or key.strip() in parsed:
            return None
        parsed[key.strip()] = value.strip()
    if tuple(parsed) != REQUIRED_KEYS:
        return None
    return parsed
