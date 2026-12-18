"""Several links at once: pasted text (one link per line, or links among other text) and
patterns like other download managers' "batch download":

    https://site.com/fotos/img[001-120].jpg   ->  img001.jpg ... img120.jpg
    https://site.com/cap[1-9].pdf             ->  cap1.pdf ... cap9.pdf
    https://site.com/parte[a-e].zip           ->  partea.zip ... partee.zip
    https://site.com/[2024-2026]/[01-12].zip  ->  every year x month (several patterns combine)
"""

from __future__ import annotations

import re

MAX_LINKS = 5000  # (a typo like [1-999999] must not freeze the app)

LINK = re.compile(r"""(?:https?|ftps?)://[^\s<>"'`]+""", re.I)
RANGE = re.compile(r"\[(\d+)-(\d+)\]|\[([a-z])-([a-z])\]|\[([A-Z])-([A-Z])\]")


def expand(url: str, limit: int = MAX_LINKS) -> list[str]:
    """Every link a pattern stands for (the link itself when it has none)."""
    m = RANGE.search(url)
    if not m:
        return [url]
    head, tail = url[:m.start()], url[m.end():]
    if m.group(1) is not None:
        a, b = m.group(1), m.group(2)
        if len(a) > 18 or len(b) > 18:  # (a number that long is not a page or a part number)
            return [url]
        start, end = int(a), int(b)
        width = len(a) if a.startswith("0") and len(a) > 1 else 0
        step = 1 if end >= start else -1
        # One at a time, up to the limit: [0-99999999999] must not build its whole list first.
        values = (str(n).zfill(width) for n in range(start, end + step, step))
    else:
        a, b = (m.group(3), m.group(4)) if m.group(3) else (m.group(5), m.group(6))
        step = 1 if ord(b) >= ord(a) else -1
        values = (chr(c) for c in range(ord(a), ord(b) + step, step))
    out: list[str] = []
    if limit <= 0:
        return out
    for v in values:
        for link in expand(head + v + tail, limit - len(out)):
            out.append(link)
            if len(out) >= limit:
                return out
    return out


def links_in(text: str, limit: int = MAX_LINKS) -> tuple[list[str], bool]:
    """The links in pasted text, patterns expanded, without repeats, in order.
    Returns (links, cut) - cut: there were more than ``limit``."""
    seen: dict[str, None] = {}
    for raw in LINK.findall(text or ""):
        raw = raw.rstrip(".,;:!?)]}") if not RANGE.search(raw[-12:]) else raw.rstrip(".,;:!?)}")
        for link in expand(raw, limit + 1 - len(seen)):
            seen.setdefault(link, None)
            if len(seen) > limit:
                return list(seen)[:limit], True
    return list(seen), False
