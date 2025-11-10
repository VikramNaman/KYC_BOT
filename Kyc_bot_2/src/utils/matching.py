from difflib import SequenceMatcher
from typing import Optional

from .text import normalize_name


def simple_ratio(a: str, b: str) -> float:
    return SequenceMatcher(None, a, b).ratio()


def names_match(a: str, b: str, threshold: float = 0.85, allowed_chars: Optional[str] = None) -> bool:
    an = normalize_name(a)
    bn = normalize_name(b)
    if allowed_chars is not None:
        allowed = set(allowed_chars)
        an = "".join(c for c in an if c in allowed)
        bn = "".join(c for c in bn if c in allowed)
    if not an or not bn:
        return False
    return simple_ratio(an, bn) >= threshold






