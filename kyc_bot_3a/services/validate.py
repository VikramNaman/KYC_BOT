import datetime as dt
from typing import Dict, Optional

from rapidfuzz import fuzz
import re


def _parse_date(date_str: str) -> Optional[dt.date]:
    if not date_str:
        return None
    for fmt in ("%d-%m-%Y", "%d/%m/%Y", "%Y-%m-%d", "%d-%b-%Y", "%d/%b/%Y", "%d-%m-%y", "%d/%m/%y"):
        try:
            return dt.datetime.strptime(date_str, fmt).date()
        except Exception:
            continue
    return None


def is_in_current_financial_year(date_str: Optional[str], today: Optional[dt.date] = None) -> bool:
    if not date_str:
        return False
    dt_obj = _parse_date(date_str)
    if dt_obj is None:
        return False
    today = today or dt.date.today()
    # Financial year: Apr 1 - Mar 31
    fy_start_year = today.year if today.month >= 4 else today.year - 1
    fy_start = dt.date(fy_start_year, 4, 1)
    fy_end = dt.date(fy_start_year + 1, 3, 31)
    return fy_start <= dt_obj <= fy_end


def names_match(name_a: Optional[str], name_b: Optional[str], threshold: int = 85) -> bool:
    if not name_a or not name_b:
        return False
    score = fuzz.token_set_ratio(name_a, name_b)
    return score >= threshold


def person_names_equivalent(a: Optional[str], b: Optional[str]) -> bool:
    """Strict person-name equivalence ignoring honorifics, dots, hyphens and spacing.

    Rules:
    - Compare alphabetic tokens only
    - Drop honorifics like Shri/Sri/Mr/Ms/Smt
    - Require last token to match exactly (case-insensitive)
    - For remaining tokens, allow initials or exact matches (order-insensitive)
    """
    if not a or not b:
        return False
    honorifics = {"shri", "sri", "mr", "mrs", "ms", "smt"}
    ta = [t.lower() for t in re.findall(r"[A-Za-z]+", a) if t]
    tb = [t.lower() for t in re.findall(r"[A-Za-z]+", b) if t]
    ta = [t for t in ta if t not in honorifics]
    tb = [t for t in tb if t not in honorifics]
    if not ta or not tb:
        return False
    last_a, last_b = ta[-1], tb[-1]
    if last_a != last_b:
        return False
    # Compare remaining tokens as sets allowing initials
    rest_a = set(ta[:-1])
    rest_b = set(tb[:-1])
    if not rest_a and not rest_b:
        return True
    # If there is at least one intersection between non-last tokens (or initials), accept
    if rest_a & rest_b:
        return True
    # Map longer tokens to their initial and check intersection
    initials_a = {t[0] for t in rest_a if t}
    initials_b = {t[0] for t in rest_b if t}
    return bool(initials_a & initials_b)


def is_today_within_range(
    start_date_str: Optional[str],
    end_date_str: Optional[str],
    today: Optional[dt.date] = None,
) -> bool:
    """Return True if today is within [start, end] inclusive.

    Falls back to False if either date cannot be parsed.
    """
    if not start_date_str or not end_date_str:
        return False
    start = _parse_date(start_date_str)
    end = _parse_date(end_date_str)
    if start is None or end is None:
        return False
    if start > end:
        # Swap if inverted
        start, end = end, start
    today = today or dt.date.today()
    return start <= today <= end


