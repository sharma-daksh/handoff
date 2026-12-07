"""Requirement-text normalization shared by the Planner and the Architect.

Text pasted into the web UI often carries characters that look like ordinary
Markdown but are not: exotic bullets (for example U+2981 "z notation spot"),
a byte-order mark, non-breaking spaces, full-width colons or CRLF line endings.
Every downstream parser expects plain Markdown, so the requirement is
normalized once, as early as possible, and again defensively by the parsers
(saved projects may hold an un-normalized requirement).
"""

import re
import unicodedata

# Characters removed outright: BOM, zero-width characters, soft hyphen.
_INVISIBLE = dict.fromkeys(
    map(ord, "\ufeff\u200b\u200c\u200d\u2060\u00ad"),
    None,
)

# Characters that are used as list bullets by editors and chat applications.
_BULLET_CHARS = (
    "\u2022\u2023\u2043\u204c\u204d\u2219\u00b7"
    "\u25aa\u25ab\u25a0\u25a1\u25cf\u25cb\u25e6"
    "\u2981\u29be\u29bf"
    "\uf0b7\uf0a7"
)

_LEADING_BULLET_RE = re.compile(
    rf"^[ \t]*[{_BULLET_CHARS}][ \t]*",
    re.MULTILINE,
)
_LEADING_DASH_RE = re.compile(
    r"^[ \t]*[\u2013\u2014][ \t]+",
    re.MULTILINE,
)
_TRAILING_SPACE_RE = re.compile(r"[ \t]+$", re.MULTILINE)


def normalize_requirement_text(text: str | None) -> str:
    """Return the requirement with pasted-text artifacts replaced.

    Only characters that act as list markers at the start of a line are
    rewritten to "- ", so inline text (dashes inside sentences, etc.) is
    preserved. The function is idempotent.
    """

    if not text:
        return ""

    text = unicodedata.normalize("NFC", str(text))
    text = text.translate(_INVISIBLE)
    text = text.replace("\r\n", "\n").replace("\r", "\n")

    for space in ("\u00a0", "\u2007", "\u202f"):
        text = text.replace(space, " ")

    text = text.replace("\uff1a", ":")

    text = _LEADING_BULLET_RE.sub("- ", text)
    text = _LEADING_DASH_RE.sub("- ", text)
    text = _TRAILING_SPACE_RE.sub("", text)

    return text


def entity_key(value) -> str:
    """Canonical key for comparing entity names.

    Case, punctuation and simple singular/plural differences are ignored, so
    "Author", "authors" and "AUTHOR" all map to "author". This is the single
    normalization used by the Architect for every entity comparison.
    """

    key = re.sub(r"[^a-z0-9]", "", str(value).lower())

    if key.endswith("ies") and len(key) > 3:
        return key[:-3] + "y"

    if (
        key.endswith("s")
        and not key.endswith(("ss", "us", "is"))
        and len(key) > 2
    ):
        return key[:-1]

    return key
