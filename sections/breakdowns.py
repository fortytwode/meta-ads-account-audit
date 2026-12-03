"""Demographics (age, gender, country), placements, platform and operating system.

Each is one account-level breakdown over the last three complete months. Meta
does not report conversions on every breakdown (common for iOS app campaigns),
so a breakdown with spend and no conversions is called out, never read as zero.
"""
from collections import defaultdict

from sections._helpers import md_table, fmt_money, fmt_pct, fmt_int, DASH
from sections._funnel import get_funnel_spec, value_mode
from _shared import get_event_value, get_purchase_value, get_purchases, purchase_type

LOW_VOLUME = 30
BLOCKS = [
    ("## Demographics", [("age_gender", "Age and gender", ("age", "gender")),
                         ("country", "Country", ("country",))]),
    ("## Placements", [("placement", "Placement", ("publisher_platform", "platform_position"))]),
    ("## Platform and operating system", [("platform", "Platform", ("publisher_platform",)),
                                          ("device", "Device", ("impression_device",))]),
]


def _f(v):
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def _table(rows, keys, title, event, label, currency, account_events=0, show_value=False) -> str:
    agg: dict = defaultdict(lambda: defaultdict(float))
    ptype = purchase_type(rows) if show_value else None
    for r in rows:
        k = " / ".join(str(r.get(x) or "unknown") for x in keys)
        a = agg[k]
        a["spend"] += _f(r.get("spend"))
        a["impressions"] += _f(r.get("impressions"))
        a["clicks"] += _f(r.get("inline_link_clicks"))
        a["events"] += get_event_value(r, event) if event else 0
        a["value"] += get_purchase_value(r, ptype)
        a["purchases"] += get_purchases(r, ptype)
    total = sum(a["spend"] for a in agg.values())
    events = sum(a["events"] for a in agg.values())
    if not total:
        return f"### {title}\n\nNo spend returned on this breakdown.\n"
    ranked = sorted(agg.items(), key=lambda x: -x[1]["spend"])
    shown, rest = ranked[:8], ranked[8:]
    if rest:
        other = defaultdict(float)
        for _, a in rest:
            for k, v in a.items():
                other[k] += v
        shown.append((f"All others ({len(rest)})", other))
    table = []
    for name, a in shown:
        cpa = fmt_money(a["spend"] / a["events"], currency) if a["events"] else DASH
        if events and 0 < a["events"] < LOW_VOLUME:
            cpa += " (low volume)"
        row = [name, fmt_money(a["spend"], currency), fmt_pct(a["spend"] / total * 100, 0),
               fmt_pct(a["clicks"] / a["impressions"] * 100, 2) if a["impressions"] else DASH,
               fmt_int(a["events"]) if events else DASH, cpa if events else DASH]
        if ptype:
            row.append((f"{a['value'] / a['spend']:.2f}" + (" (low volume)" if a["purchases"] < LOW_VOLUME else ""))
                       if a["spend"] else DASH)
        table.append(row)
    headers = [title, "Spend", "Share of spend", "Link CTR", f"{label.capitalize()}s", f"Cost per {label}"]
    if ptype:
        headers.append("ROAS")
    out = [f"### {title}", "", md_table(headers, table), ""]
    if not event:
        out += ["No conversion event was detected for this account, so only spend and CTR are shown.", ""]
    elif not events and account_events:
        out += [f"Meta returned spend but no {label}s on this breakdown, while the account recorded "
                f"{fmt_int(account_events)} in the same months. Meta does not report conversions on this breakdown "
                "for these campaigns (common for iOS app campaigns), so read spend and CTR only. "
                "This is not zero results.", ""]
    elif not events:
        out += [f"No {label}s were recorded in these months.", ""]
    elif account_events and events < account_events * 0.9:
        out += [f"Meta reported {fmt_int(events)} of the account's {fmt_int(account_events)} {label}s on this "
                f"breakdown. Some campaigns do not report here, so cost per {label} in this table is overstated: "
                "compare rows with each other, not with the account.", ""]
    return "\n".join(out)


def render_block(account_map: dict, header: str, parts) -> str:
    data = (account_map.get("data") or {}).get("breakdowns") or {}
    fs = get_funnel_spec(account_map)
    event, currency = fs.get("primary_event"), fs.get("currency") or "USD"
    label = fs.get("primary_label") or "conversion"
    show_value = value_mode(account_map)["on"]
    out = [header, ""]
    months = sorted({r.get("month") for v in data.values() if isinstance(v, list) for r in v if r.get("month")})
    if months:
        out += [f"Last complete months: {months[0]} to {months[-1]}. Rows with fewer than {LOW_VOLUME} {label}s are "
                "marked low volume and are directional only.", ""]
    for key, title, keys in parts:
        v = data.get(key)
        if isinstance(v, dict) and v.get("error"):
            out += [f"### {title}", "", f"Not available: {v['error']}", ""]
        elif not v:
            out += [f"### {title}", "", "No data returned on this breakdown.", ""]
        else:
            mset = {r.get("month") for r in v}
            acct = ((account_map.get("data") or {}).get("reach_monthly") or {})
            acct_rows = acct.get("account") or [] if isinstance(acct, dict) else []
            account_events = sum(get_event_value(r, event) for r in acct_rows if r.get("month") in mset) if event else 0
            out += [_table(v, keys, title, event, label, currency, account_events, show_value)]
    return "\n".join(out) + "\n"


def render(account_map: dict) -> str:
    return "\n---\n\n".join(render_block(account_map, h, parts) for h, parts in BLOCKS)
