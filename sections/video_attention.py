"""Video hook and hold: attention signals for the highest-spend video ads.

hook rate = 3-second video plays / impressions
hold rate = ThruPlays / 3-second video plays
These are attention signals, not results, and are only comparable between ads
inside the same account.
"""
from sections._helpers import md_table, fmt_money, fmt_pct, fmt_int, DASH
from sections._funnel import get_funnel_spec, value_mode

HEADER = "## Video hook and hold"


def render(account_map: dict) -> str:
    cs = account_map.get("creative_summary") or {}
    recent = cs.get("video_recent_months") or []
    failed = set(cs.get("failed_months") or [])
    missing = failed.intersection(recent)
    if missing:
        return f"{HEADER}\n\nThe per-ad pull failed for {', '.join(sorted(missing))}, leaving the video window incomplete.\n"
    if not recent:
        return f"{HEADER}\n\nNo per-ad monthly data available.\n"
    video = cs.get("video") or []
    if not video:
        return f"{HEADER}\n\nNo ads had enough reported 3-second plays to clear the video threshold in the latest complete months shown.\n"
    fs = get_funnel_spec(account_map)
    currency, label = fs.get("currency") or "USD", fs.get("primary_label") or "conversion"
    has_value = bool(cs.get("value")) and value_mode(account_map)["on"]
    headers = ["Ad", "Spend", "Hook rate", "Hold rate", f"{label.capitalize()}s", f"Cost per {label}"]
    if has_value:
        headers.append("ROAS")
    rows = []
    for v in video:
        low = " (low volume)" if v["events"] < 30 else ""
        row = [v["name"][:55], fmt_money(v["spend"], currency), fmt_pct(v["hook"] * 100),
               fmt_pct(v["hold"] * 100) if v["hold"] is not None else DASH,
               fmt_int(v["events"]),
               (fmt_money(v["cpa"], currency) + low) if v["cpa"] else DASH]
        if has_value:
            row.append(f"{v['roas']:.2f}" + (" (low volume)" if v.get("purchases", 0) < 30 else "")
                       if v.get("roas") is not None else DASH)
        rows.append(row)
    out = [HEADER, "",
           f"Top {len(video)} of {cs.get('video_ads_total', len(video))} video ads by spend, "
           f"{recent[0]} to {recent[-1]}." if recent else "", "",
           md_table(headers, rows), "",
           "Video is inferred from ads with complete reported 3-second plays and a hook rate of at least 5% "
           "over these months. The cost and return comparisons cover that group. Hold is withheld when a row "
           "reported plays but omitted ThruPlays. "
           "Hook rate is 3-second plays divided by impressions. Hold rate is ThruPlays divided by 3-second plays. "
           "A ThruPlay is 15 seconds or the full video, so short videos score higher on hold: compare videos of "
           "similar length. Autoplay inflates 3-second plays on some placements, so compare ads with each other, "
           "not with outside numbers.", ""]
    rated = [v for v in video if v["cpa"] and v["events"] >= 30]
    if len(rated) >= 4:
        by_hook = sorted(rated, key=lambda v: -v["hook"])
        half = len(by_hook) // 2
        hi, lo = by_hook[:half], by_hook[-half:]
        cpa = lambda g: sum(v["spend"] for v in g) / sum(v["events"] for v in g)  # noqa: E731
        out += [f"**Read:** the {half} ads with the highest hook rate cost {fmt_money(cpa(hi), currency)} per {label}; "
                f"the {half} with the lowest cost {fmt_money(cpa(lo), currency)}. "
                + ("A stronger hook did not come with a lower cost here." if cpa(hi) >= cpa(lo)
                   else "A stronger hook came with a lower cost here."), ""]
    return "\n".join(out) + "\n"
