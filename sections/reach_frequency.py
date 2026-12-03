"""Reach and frequency: is spend growth coming from new people, or from showing
ads more often to the same people?

Reach is deduplicated by Meta at the level requested. Account rows are true
account-wide reach per month. Nothing here is ever summed across campaigns or
months, because reach does not add.
"""
from sections._helpers import md_table, fmt_money, fmt_int, fmt_pct_delta, DASH
from sections._funnel import get_funnel_spec
from _shared import get_event_value

HEADER = "## Reach and frequency"


def _f(v):
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def _row(r, event, currency):
    spend, reach = _f(r.get("spend")), _f(r.get("reach"))
    events = get_event_value(r, event) if event else 0
    return [
        r.get("month") or DASH,
        fmt_money(spend, currency),
        fmt_int(reach),
        f"{_f(r.get('frequency')):.2f}" if r.get("frequency") else DASH,
        fmt_money(_f(r.get("cpm")), currency) if r.get("cpm") else DASH,
        fmt_money(spend / events, currency) if events else DASH,
    ]


def _read(first, last, currency) -> str:
    s0, s1 = _f(first.get("spend")), _f(last.get("spend"))
    r0, r1 = _f(first.get("reach")), _f(last.get("reach"))
    f0, f1 = _f(first.get("frequency")), _f(last.get("frequency"))
    c0, c1 = _f(first.get("cpm")), _f(last.get("cpm"))
    if not (s0 and r0 and f0):
        return "Not enough data in the first month to compare."
    ds, dr = (s1 - s0) / s0, (r1 - r0) / r0
    head = (f"From {first['month']} to {last['month']}: spend {fmt_pct_delta(s0, s1)}, "
            f"reach {fmt_pct_delta(r0, r1)}, frequency {f0:.2f} to {f1:.2f}, "
            f"CPM {fmt_money(c0, currency)} to {fmt_money(c1, currency)}.")
    if ds >= 0.10 and f1 >= f0 * 1.15 and dr < ds * 0.5:
        return head + (" Reach grew much less than spend while frequency rose: more of the added spend went to "
                       "repeat exposure, and to a higher CPM where that rose, than to new people.")
    if ds >= 0.10 and dr >= ds * 0.8:
        return head + " Reach grew roughly in line with spend: the added spend mostly reached new people."
    if ds <= -0.10:
        return head + " Spend fell over the window, so this is not a scaling read."
    return head + " No clear shift between new people and repeat exposure."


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
    out = [HEADER, "",
           "Account-wide reach by calendar month, deduplicated by Meta. Reach cannot be added across "
           "campaigns or months, so nothing below is a sum.", "",
           md_table(["Month", "Spend", "Reach", "Frequency", "CPM", f"Cost per {label}"],
                    [_row(r, event, currency) for r in acct]), ""]
    # Compare the first month with real spend against the latest one.
    if len(acct) >= 2:
        out += [f"**Read:** {_read(acct[0], acct[-1], currency)}", ""]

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
