"""Demographics (age, gender, country), placements, platform and operating system.

Each is one account-level breakdown over the last three complete months. Meta
does not report conversions on every breakdown (common for iOS app campaigns),
so a breakdown with spend and no conversions is called out, never read as zero.
"""
from collections import defaultdict
from math import isfinite

from sections._helpers import md_table, fmt_money, fmt_pct, fmt_int, DASH
from sections._funnel import get_funnel_spec, value_mode
from _shared import get_event_value, get_purchases, purchase_value_entry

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


def _reports_event(row, event):
    for field in ("conversions", "actions"):
        for action in row.get(field) or []:
            if action.get("action_type") == event:
                try:
                    if isfinite(float(action.get("value"))):
                        return True
                except (TypeError, ValueError):
                    continue
    return False


def _table(rows, keys, title, event, label, currency, account_rows, ptype) -> str:
    agg: dict = defaultdict(lambda: defaultdict(float))
    for r in rows:
        k = " / ".join(str(r.get(x) or "unknown") for x in keys)
        a = agg[k]
        spend = _f(r.get("spend"))
        a["spend"] += spend
        a["impressions"] += _f(r.get("impressions"))
        a["clicks"] += _f(r.get("inline_link_clicks"))
        if event:
            a["events"] += get_event_value(r, event)
            if _reports_event(r, event):
                a["event_rows"] += 1
            elif spend > 0:
                a["missing_events"] += 1
        if ptype:
            _, value = purchase_value_entry(r, ptype)
            if value is not None:
                a["value"] += value
                a["value_rows"] += 1
                a["purchases"] += get_purchases(r, ptype)
            elif spend > 0:
                a["missing_value"] += 1
    total = sum(a["spend"] for a in agg.values())
    events = sum(a["events"] for a in agg.values())
    account_events = sum(get_event_value(r, event) for r in account_rows) if event else 0
    event_shortfall = events + 1e-6 < account_events
    account_value = sum(purchase_value_entry(r, ptype)[1] or 0 for r in account_rows) if ptype else 0
    value_shortfall = sum(a["value"] for a in agg.values()) + 1e-6 < account_value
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
        events_complete = not (a["missing_events"] or event_shortfall)
        low_volume = 0 < a["events"] < LOW_VOLUME
        count = fmt_int(a["events"]) if a["event_rows"] else DASH
        if a["event_rows"] and not events_complete:
            count += " (partial)"
        if low_volume:
            count += " (low volume)"
        cpa = (fmt_money(a["spend"] / a["events"], currency)
               if a["spend"] > 0 and a["events"] >= LOW_VOLUME and events_complete else DASH)
        row = [name, fmt_money(a["spend"], currency), fmt_pct(a["spend"] / total * 100, 0),
               fmt_pct(a["clicks"] / a["impressions"] * 100, 2) if a["impressions"] else DASH,
               count, cpa]
        if ptype:
            value_complete = a["value_rows"] and not (a["missing_value"] or value_shortfall)
            row.append(f"{a['value'] / a['spend']:.2f}"
                       if a["spend"] > 0 and value_complete and a["purchases"] >= LOW_VOLUME else DASH)
        table.append(row)
    headers = [title, "Spend", "Share of spend", "Link CTR", f"{label.capitalize()}s", f"Cost per {label}"]
    if ptype:
        headers.append("ROAS")
    out = [f"### {title}", "", md_table(headers, table), ""]
    if not event:
        out += ["CPA is unavailable because the audit could not identify a conversion event.", ""]
    elif not events and account_events:
        out += [f"Meta returned spend but no {label}s on this breakdown, while the account recorded "
                f"{fmt_int(account_events)} in the same months. Meta does not report conversions on this breakdown "
                "for these campaigns (common for iOS app campaigns), so read spend and CTR only. "
                "This is not zero results.", ""]
    elif not events:
        out += [f"Meta returned no {label}s on this breakdown.", ""]
    elif event_shortfall:
        out += [f"Meta reported {fmt_int(events)} of the account's {fmt_int(account_events)} {label}s on this "
                f"breakdown. Cost per {label} is withheld because the conversion count is incomplete.", ""]
    if any(a["missing_events"] for a in agg.values()):
        out += [f"Some spend rows omitted {label} counts. Missing counts appear as dashes and reported subtotals "
                "with gaps are marked partial.", ""]
    if ptype and (value_shortfall or any(a["missing_value"] for a in agg.values())):
        out += ["ROAS is withheld where purchase value reporting is incomplete.", ""]
    return "\n".join(out)


def render_block(account_map: dict, header: str, parts) -> str:
    data = (account_map.get("data") or {}).get("breakdowns") or {}
    fs = get_funnel_spec(account_map)
    event, currency = fs.get("primary_event"), fs.get("currency") or "USD"
    label = fs.get("primary_label") or "conversion"
    vm = value_mode(account_map)
    ptype = vm["purchase_type"] if vm["on"] else None
    out = [header, ""]
    months = sorted({r.get("month") for v in data.values() if isinstance(v, list) for r in v if r.get("month")})
    if months:
        threshold = f"CPA requires at least {LOW_VOLUME} {label}s."
        if ptype:
            threshold += f" ROAS requires at least {LOW_VOLUME} purchases."
        out += [f"Last complete months: {months[0]} to {months[-1]}. {threshold}", ""]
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
            matched = [r for r in acct_rows if r.get("month") in mset]
            out += [_table(v, keys, title, event, label, currency, matched, ptype)]
    return "\n".join(out) + "\n"


def render(account_map: dict) -> str:
    return "\n---\n\n".join(render_block(account_map, h, parts) for h, parts in BLOCKS)
