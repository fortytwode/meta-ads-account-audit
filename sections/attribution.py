"""Attribution: which windows the account's results are counted on, and how much they depend on it.

Every number in the audit follows each ad set's own attribution setting, as Ads
Manager does. This section says which settings are in use, warns when they are
mixed, and shows the same results under each window side by side.
"""
from collections import defaultdict

from sections._helpers import md_table, fmt_money, fmt_pct, fmt_int, DASH
from sections._funnel import get_funnel_spec, value_mode

HEADER = "## Attribution"
WINDOWS = [("1d_click", "1-day click"), ("7d_click", "7-day click"), ("28d_click", "28-day click"),
           ("1d_view", "1-day view"), ("1d_ev", "1-day engaged view")]
UNKNOWN_SETTING = "Unknown setting"
EVENT_WORDS = {"CLICK_THROUGH": "click", "VIEW_THROUGH": "view", "ENGAGED_VIDEO_VIEW": "engaged view"}


def _f(v):
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def setting_label(spec) -> str:
    """'7-day click, 1-day view' from an ad set's attribution_spec."""
    parts = []
    for s in sorted(spec or [], key=lambda s: (s.get("event_type") != "CLICK_THROUGH", s.get("event_type") or "")):
        word = EVENT_WORDS.get(s.get("event_type"), (s.get("event_type") or "").lower())
        parts.append(f"{s.get('window_days')}-day {word}")
    return ", ".join(parts) if parts else "not set (Meta default)"


def settings_in_use(account_map: dict) -> list[dict]:
    """Attribution settings ranked by 30-day spend. [{label, spend, share, adsets}]"""
    data = account_map.get("data") or {}
    spec_by = {a.get("id"): setting_label(a.get("attribution_spec")) for a in data.get("adsets_meta") or []
               if a.get("id") and "attribution_spec" in a}
    spend, adsets = defaultdict(float), defaultdict(set)
    for r in data.get("insights_per_adset_30d") or []:
        adset_id = r.get("adset_id")
        label = spec_by.get(adset_id, UNKNOWN_SETTING)
        if _f(r.get("spend")) > 0:
            spend[label] += _f(r.get("spend"))
            if adset_id:
                adsets[label].add(adset_id)
    total = sum(spend.values())
    return [{"label": k, "spend": v, "share": v / total if total else 0, "adsets": len(adsets[k])}
            for k, v in sorted(spend.items(), key=lambda x: -x[1])]


def is_mixed(account_map: dict) -> bool:
    """More than one setting each holding at least 10% of 30-day spend."""
    return sum(1 for s in settings_in_use(account_map) if s["label"] != UNKNOWN_SETTING and s["share"] >= 0.10) > 1


def _window_values(rows, arrays, action_type):
    """Sum each window, taking the first array that supplies it on each row."""
    out, coverage = defaultdict(float), defaultdict(int)
    for r in rows:
        row_values = {}
        for array in arrays:
            action = next((a for a in r.get(array) or [] if a.get("action_type") == action_type), {})
            for k, v in action.items():
                if k != "action_type":
                    try:
                        row_values.setdefault(k, float(v))
                    except (TypeError, ValueError):
                        continue
        for k, v in row_values.items():
            out[k] += v
            coverage[k] += 1
    return out, coverage


def render(account_map: dict) -> str:
    data = account_map.get("data") or {}
    fs = get_funnel_spec(account_map)
    event, label = fs.get("primary_event"), fs.get("primary_label") or "conversion"
    currency = fs.get("currency") or (account_map.get("account_meta") or {}).get("currency") or "USD"
    out = [HEADER, "",
           "The audit uses the default conversion totals Meta returned. The ad set settings and the "
           "window comparison below show how attribution can affect cost and return figures.", ""]

    settings = settings_in_use(account_map)
    if settings:
        out += ["### Settings in use (last 30 days of spend)", "",
                md_table(["Attribution setting", "Ad sets delivering", "Spend", "Share of spend"],
                         [[s["label"], s["adsets"], fmt_money(s["spend"], currency), fmt_pct(s["share"] * 100, 0)]
                          for s in settings]), ""]
        if is_mixed(account_map):
            out += ["**Mixed settings.** More than one setting holds at least 10% of spend. An ad set on a shorter "
                    "window, or without view-through, can report fewer conversions and a lower return for the same real "
                    "performance. Comparisons between campaigns, ad sets and ads in this audit are only like for "
                    "like where the setting is the same.", ""]
        elif settings[0]["label"] != UNKNOWN_SETTING:
            out += [f"Largest reported setting by spend: {settings[0]['label']}.", ""]
        if len([s for s in settings if s["label"] != UNKNOWN_SETTING]) > 1 and not is_mixed(account_map):
            out += ["Multiple settings are present. The 10% alert threshold only measures spend share. "
                    "Separate these groups when comparing CPA or ROAS.", ""]
        if any(s["label"] == UNKNOWN_SETTING for s in settings):
            out += ["Some spend comes from ad sets whose attribution settings were unavailable.", ""]
    else:
        out += ["No ad-set spend was available for the settings summary.", ""]

    rows = data.get("attribution_windows")
    if isinstance(rows, dict) and rows.get("error"):
        out += ["### Results by window", "", f"Not available: {rows['error']}", ""]
        return "\n".join(out) + "\n"
    if not rows or not event:
        out += ["### Results by window", "",
                "No per-window results in this data pull." if event else "No conversion event detected.", ""]
        return "\n".join(out) + "\n"

    spend = sum(_f(r.get("spend")) for r in rows)
    ev, event_coverage = _window_values(rows, ("conversions", "actions"), event)
    vm = value_mode(account_map)
    val, value_coverage = _window_values(rows, ("action_values",), vm["purchase_type"]) if vm["on"] else ({}, {})
    starts = [r["date_start"][:7] for r in rows if r.get("date_start")]
    stops = [r["date_stop"][:7] for r in rows if r.get("date_stop")]
    period = f" ({min(starts)} to {max(stops)})" if starts and stops else ""
    headers = ["Window", f"{label.capitalize()}s", f"Cost per {label}"] + (["Purchase value", "ROAS"] if vm["on"] else [])
    table = []

    def row(name, key):
        n = ev.get(key)
        event_partial = n is not None and event_coverage[key] < len(rows)
        r = [name, fmt_int(n) + (" (partial)" if event_partial else ""),
             fmt_money(spend / n, currency) if n and not event_partial else DASH]
        if vm["on"]:
            v = val.get(key)
            value_partial = v is not None and value_coverage[key] < len(rows)
            r += [fmt_money(v, currency) + (" (partial)" if value_partial else ""),
                  f"{v / spend:.2f}" if spend and v is not None and not value_partial else DASH]
        return r
    table.append(row("**Default total returned by Meta**", "value"))
    for key, name in WINDOWS:
        if key in ev or key in val:
            table.append(row(name, key))
    out += [f"### Results by window{period}", "",
            f"The same spend ({fmt_money(spend, currency)}), counted on each window. Click windows include the "
            "shorter ones (7-day click includes 1-day click). Window results are shown individually.", "",
            md_table(headers, table), ""]
    d1, d7 = ev.get("1d_click", 0), ev.get("7d_click", 0)
    reads = []
    if d1 and d7 and event_coverage["1d_click"] == event_coverage["7d_click"] == len(rows) and d1 <= d7:
        reads.append(f"{fmt_pct(d1 / d7 * 100, 0)} of 7-day-click {label}s happen within a day of the click")
    view = ev.get("1d_view", 0)
    if view and d7 and event_coverage["1d_view"] == event_coverage["7d_click"] == len(rows):
        reads.append(f"1-day view reports {fmt_pct(view / d7 * 100, 0)} as many {label}s as 7-day click")
    if reads:
        out += ["**Read:** " + "; ".join(reads) + ". The larger these gaps, the more the account's results depend "
                "on the window chosen.", ""]
    return "\n".join(out) + "\n"
