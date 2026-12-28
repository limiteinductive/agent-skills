"""Unrelated string helper with no date arithmetic."""


def format_display_name(first: str, last: str) -> str:
    return f"{first.strip()} {last.strip()}".strip()
