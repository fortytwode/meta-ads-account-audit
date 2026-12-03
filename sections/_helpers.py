"""Markdown table helpers and value formatters.

Conventions:
- None / divide-by-zero / missing data: render "-"
- Currency: 3-letter ISO code, default USD
- Percentages: signed; up arrow on increase, down on decrease
"""
import sys
from pathlib import Path
from typing import Iterable, Sequence

sys.path.insert(0, str(Path(__file__).parent.parent))

from _shared import currency_symbol  # noqa: E402

DASH = "-"


def md_table(headers: Sequence[str], rows: Iterable[Sequence]) -> str:
    """Render a GitHub-flavored Markdown table.

    Each cell is stringified; None becomes the dash. Rows shorter than headers
    get padded; longer get truncated.
    """
    n = len(headers)
    head_line = "| " + " | ".join(str(h) for h in headers) + " |"
    sep_line = "|" + "|".join(["---"] * n) + "|"
    body_lines = []
    for row in rows:
        cells = list(row) + [DASH] * max(0, n - len(row))
        cells = cells[:n]
        # Escape pipes inside a cell (common in campaign names) so they do not split the column.
        body_lines.append("| " + " | ".join(DASH if c is None else str(c).replace("|", "\\|") for c in cells) + " |")
    return "\n".join([head_line, sep_line, *body_lines])


def fmt_money(amount, currency: str = "USD") -> str:
    """Format a monetary amount with currency symbol/code."""
    if amount is None:
        return DASH
    try:
        v = float(amount)
    except (TypeError, ValueError):
        return DASH
    sym = currency_symbol(currency)
    # Whole units read best, but a sub-10 cost per event needs its decimals.
    digits = 2 if 0 < abs(v) < 10 else 0
    if sym:
        return f"{sym}{v:,.{digits}f}"
    return f"{v:,.{digits}f} {currency}"


def fmt_int(n) -> str:
    if n is None:
        return DASH
    try:
        return f"{int(n):,}"
    except (TypeError, ValueError):
        return DASH


def fmt_pct(v, decimals: int = 1) -> str:
    if v is None:
        return DASH
    try:
        return f"{float(v):.{decimals}f}%"
    except (TypeError, ValueError):
        return DASH


def fmt_ratio(num, denom, as_pct: bool = True) -> str:
    """Numerator / denominator with zero-guard. If as_pct, formatted as %."""
    if num is None or denom is None:
        return DASH
    try:
        d = float(denom)
        if d == 0:
            return DASH
        ratio = float(num) / d
        if as_pct:
            return f"{ratio * 100:.1f}%"
        return f"{ratio:.2f}"
    except (TypeError, ValueError, ZeroDivisionError):
        return DASH


def fmt_pct_delta(prev, cur, decimals: int = 0) -> str:
    """Percent change vs prior period. '+12% ↑' / '-8% ↓' / '-' for unknown."""
    if prev is None or cur is None:
        return DASH
    try:
        p, c = float(prev), float(cur)
        if p == 0:
            if c == 0:
                return DASH
            return "+∞ ↑" if c > 0 else "−∞ ↓"
        change = (c - p) / abs(p) * 100
        if abs(change) < 0.05:
            return "0%"
        sign = "+" if change > 0 else "−"
        arrow = "↑" if change > 0 else "↓"
        return f"{sign}{abs(change):.{decimals}f}% {arrow}"
    except (TypeError, ValueError):
        return DASH


def fmt_money_signed_delta(prev, cur, currency: str = "USD") -> str:
    """Absolute money delta with sign."""
    if prev is None or cur is None:
        return DASH
    try:
        delta = float(cur) - float(prev)
        sign = "+" if delta >= 0 else "−"
        return f"{sign}{fmt_money(abs(delta), currency)}"
    except (TypeError, ValueError):
        return DASH
