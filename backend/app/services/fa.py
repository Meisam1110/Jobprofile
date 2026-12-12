"""Persian text helpers: one search treats Arabic and Persian letter forms (ی/ي, ک/ك), half-spaces and digit forms as equal."""
from __future__ import annotations

import itertools
import re

_MAP = str.maketrans({"ي": "ی", "ى": "ی", "ك": "ک", "ة": "ه", "ۀ": "ه", "أ": "ا", "إ": "ا",
                      **{chr(0x660 + i): str(i) for i in range(10)}, **{chr(0x6F0 + i): str(i) for i in range(10)}})
_DROP = re.compile("[‌‍ـً-ٟ]")  # half-space, joiner, tatweel, Arabic diacritics


def norm(text: str | None) -> str:
    """Canonical form used for comparing Persian / English text (lower-case, unified letters, no half-space)."""
    return _DROP.sub("", (text or "").translate(_MAP)).lower()


def like_variants(text: str) -> list[str]:
    """SQL LIKE patterns covering the spellings of the same word: Arabic/Persian letters, with or without half-spaces."""
    text = (text or "").lower()
    unified = text.translate(_MAP)  # unified letters, half-spaces kept
    bases = {unified, _DROP.sub("", unified), _DROP.sub("", unified).replace("", "") if False else unified.replace("\u200c", " ")}
    swaps = [("ی", "ي"), ("ک", "ك")]
    out = set(bases) | {text}
    for base in bases:
        present = [(a, b) for a, b in swaps if a in base]
        for combo in itertools.product([0, 1], repeat=len(present)):
            v = base
            for use_alt, (a, b) in zip(combo, present):
                if use_alt:
                    v = v.replace(a, b)
            out.add(v)
    esc = lambda v: v.replace(chr(92), chr(92) * 2).replace("%", chr(92) + "%").replace("_", chr(92) + "_")
    return [f"%{esc(v)}%" for v in out if v]
