"""Reach and frequency: is spend growth coming from new people, or from showing
ads more often to the same people?

Reach is deduplicated by Meta at the level requested. Account rows are true
account-wide reach per month. Nothing here is ever summed across campaigns or
months, because reach does not add.
"""
from sections._helpers import md_table, fmt_money, fmt_int, fmt_pct_delta, DASH
from sections._funnel import get_funnel_spec, value_mode
from _shared import get_event_value, get_purchase_value

HEADER = "## Reach and frequency"


def _f(v):
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def _row(r, event, currency, ptype=None):
    spend, reach = _f(r.get("spend")), _f(r.get("reach"))
    events = get_event_value(r, event) if event else 0
    return [
        r.get("month") or DASH,
        fmt_money(spend, currency),
        fmt_int(reach),
        f"{_f(r.get('frequency')):.2f}" if r.get("frequency") else DASH,
        fmt_money(_f(r.get("cpm")), currency) if r.get("cpm") else DASH,
        fmt_money(spend / events, currency) if events else DASH,
    ] + ([f"{get_purchase_value(r, ptype) / spend:.2f}" if spend and get_purchase_value(r, ptype) else DASH]
         if ptype else [])


def _base_month(acct):
    """Earliest month with material spend: at least half the median month."""
    spends = sorted(_f(r.get("spend")) for r in acct)
    median = spends[len(spends) // 2]
    for r in acct[:-1]:
        if _f(r.get("spend")) >= median * 0.5 and _f(r.get("reach")) and _f(r.get("frequency")) and _f(r.get("cpm")):
            return r
    return None


def _read(first, last, currency) -> str:
    import math
    s0, s1 = _f(first.get("spend")), _f(last.get("spend"))
    parts = {"reach": (_f(first.get("reach")), _f(last.get("reach"))),
             "frequency": (_f(first.get("frequency")), _f(last.get("frequency"))),
             "CPM": (_f(first.get("cpm")), _f(last.get("cpm")))}
    if not s0 or not s1 or any(not a or not b for a, b in parts.values()):
        return "Not enough data to compare."
    head = (f"From {first['month']} to {last['month']}: spend {fmt_pct_delta(s0, s1)}, "
            f"reach {fmt_pct_delta(*parts['reach'])}, "
            f"frequency {parts['frequency'][0]:.2f} to {parts['frequency'][1]:.2f}, "
            f"CPM {fmt_money(parts['CPM'][0], currency)} to {fmt_money(parts['CPM'][1], currency)}.")
    # spend = reach x frequency x CPM / 1000, so the three log changes add up to the spend change.
    moves = {k: math.log(b / a) for k, (a, b) in parts.items()}
    if abs(math.log(s1 / s0)) < 0.10:
        return head + " Spend was roughly flat, so this is not a scaling read."
    biggest = max(moves, key=lambda k: abs(moves[k]))
    meaning = {"reach": "the number of people reached", "frequency": "how often the same people saw ads",
               "CPM": "the cost of impressions, not audience size or repetition"}[biggest]
    direction = "rose" if s1 > s0 else "fell"
    return head + f" Spend {direction}, and the largest of the three moves behind it was {biggest}: {meaning}."


def render(account_map: dict) -> str:
    data = (account_map.get("data") or {}).get("reach_monthly") or {}
    if isinstance(data, dict) and data.get("error"):
        return f"{HEADER}\n\nNot available: {data['error']}\n"
    acct = sorted(data.get("account") or [], key=lambda r: r.get("month") or "")
    if not acct:
        return f"{HEADER}\n\nNo reach data returned for the last complete months.\n"
    fs = get_funnel_spec(account_map)
    event, currency = fs.get("primary_event"), fs.get("currency") or "USD"
    label = fs.get("primary_label") or "conversion"
    vm = value_mode(account_map)
    ptype = vm["purchase_type"] if vm["on"] else None
    out = [HEADER, "",
           "Account-wide reach by calendar month, deduplicated by Meta. Reach cannot be added across "
           "campaigns or months, so nothing below is a sum.", "",
           md_table(["Month", "Spend", "Reach", "Frequency", "CPM", f"Cost per {label}"] + (["ROAS"] if ptype else []),
                    [_row(r, event, currency, ptype) for r in acct]), ""]
    # Compare the earliest month with material spend against the latest one.
    base = _base_month(acct) if len(acct) >= 2 else None
    if base:
        out += [f"**Read:** {_read(base, acct[-1], currency)}", ""]

    camp = data.get("campaign") or []
    last_month = acct[-1]["month"]
    by_camp: dict = {}
    for r in camp:
        by_camp.setdefault(r.get("campaign_id"), {})[r.get("month")] = r
    top = sorted((c for c in by_camp.values() if last_month in c),
                 key=lambda c: -_f(c[last_month].get("spend")))[:5]
    if top:
        first_month = acct[0]["month"]
        rows = []
        for c in top:
            a, b = c.get(first_month), c[last_month]
            rows.append([
                (b.get("campaign_name") or "")[:60],
                fmt_money(_f(b.get("spend")), currency),
                fmt_int(_f(b.get("reach"))),
                f"{_f(a.get('frequency')):.2f}" if a and a.get("frequency") else DASH,
                f"{_f(b.get('frequency')):.2f}" if b.get("frequency") else DASH,
                fmt_pct_delta(_f(a.get("reach")), _f(b.get("reach"))) if a else DASH,
            ])
        out += [f"### Top campaigns by {last_month} spend", "",
                md_table(["Campaign", f"Spend {last_month}", f"Reach {last_month}",
                          f"Frequency {first_month}", f"Frequency {last_month}", "Reach change"], rows), ""]
    return "\n".join(out) + "\n"
