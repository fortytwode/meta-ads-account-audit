"""Creative volume, format mix, freshness and fatigue, by calendar month.

Renders account_map["creative_summary"] (built in run.py from every ad that
delivered, before the material gate).
"""
from sections._helpers import md_table, fmt_money, fmt_pct, DASH
from sections._funnel import get_funnel_spec, value_mode

HEADER = "## Creative volume, format mix and freshness"
FORMATS = ("Video", "Static", "Mixed or unclear")


def _share(part, total):
    return fmt_pct(part / total * 100, 0) if total else DASH


def render(account_map: dict) -> str:
    cs = account_map.get("creative_summary") or {}
    months = cs.get("months") or []
    if not months:
        return f"{HEADER}\n\nNo per-ad monthly data available.\n"
    fs = get_funnel_spec(account_map)
    currency, label = fs.get("currency") or "USD", fs.get("primary_label") or "conversion"
    fc = cs.get("format_counts") or {}
    out = [HEADER, "",
           f"{cs.get('ads', 0)} ads delivered in the window ({months[0]} to {months[-1]}): "
           f"{fc.get('Video', 0)} video, {fc.get('Static', 0)} static, {fc.get('Mixed or unclear', 0)} mixed or unclear.",
           "",
           "Format comes from delivery, not names: an ad is video when 3-second plays are at least 5% of its "
           "impressions, static when it has none, and mixed or unclear in between. Sub-types such as UGC are not "
           "detected.", ""]

    # (a) launches
    out += ["### New ads launched per month", ""]
    rows = [[mo] + [cs["launches"][mo][f] for f in FORMATS] + [sum(cs["launches"][mo].values())] for mo in months]
    out += [md_table(["Month", "Video", "Static", "Mixed or unclear", "Total new"], rows), ""]
    known = cs.get("ads_with_creation_date", 0)
    note = f"Launch month is the ad's creation date in Meta ({known} of {cs.get('ads', 0)} ads have one). A duplicated ad gets a new date, so it counts as new."
    if cs.get("launched_before_window"):
        note += (f" {cs['launched_before_window']} ads were created before {months[0]}, or have no creation date and "
                 "were already running in the first month, so they are not counted as launches.")
    out += [note, ""]

    # (b)+(c) format mix
    out += ["### Format mix by month", ""]
    rows = []
    for mo in months:
        act, sp = cs["active"][mo], cs["spend_by_format"][mo]
        n, s = sum(act.values()), sum(sp.values())
        mixed = "Mixed or unclear"
        rows.append([mo, n, _share(act["Video"], n), _share(act["Static"], n), _share(act[mixed], n),
                     fmt_money(s, currency), _share(sp["Video"], s), _share(sp["Static"], s), _share(sp[mixed], s)])
    out += [md_table(["Month", "Active ads", "Video (count)", "Static (count)", "Mixed (count)",
                      "Spend", "Video (spend)", "Static (spend)", "Mixed (spend)"], rows), ""]
    out += ["Mixed or unclear is usually an ad that serves both images and video (catalog, flexible or "
            "Advantage+ creative formats). A large mixed share means the video vs static split is only partly "
            "readable for this account.", ""]

    # (d) freshness
    out += ["### Spend by ad age (freshness)", ""]
    rows = []
    for mo in months:
        c = cs["cohorts"][mo]
        s = sum(c.values())
        rows.append([mo, fmt_money(s, currency), _share(c["this_month"], s), _share(c["1_2_months"], s),
                     _share(c["3_plus_months"], s), _share(c["unknown"], s)])
    out += [md_table(["Month", "Spend", "Launched that month", "1 to 2 months old",
                      "3+ months old", "Age unknown"], rows), ""]

    # (e) fatigue
    fat = cs.get("fatigue") or []
    fm = " / ".join(cs.get("fatigue_months") or [])
    if fat:
        out += [f"### Creative fatigue ({fm})", "",
                "The highest-spend ads that delivered in each of the latest three months.", ""]
        rows = []
        for a in fat:
            s3 = a["series"]
            rows.append([
                a["name"][:55], a["format"],
                " / ".join(fmt_money(s["cpa"], currency) if s["cpa"] else DASH for s in s3),
                " / ".join(fmt_pct(s["ctr"] * 100, 2) if s["ctr"] is not None else DASH for s in s3),
                " / ".join(fmt_pct(s["share"] * 100, 0) if s["share"] is not None else DASH for s in s3),
                " / ".join(f"{s['roas']:.2f}" if s.get("roas") is not None else DASH for s in s3),
                "FLAG" if a["flagged"] else "",
            ])
        heads = ["Ad", "Format", f"Cost per {label}", "Link CTR", "Share of month spend", "ROAS", ""]
        if not (cs.get("value") and value_mode(account_map)["on"]):
            heads.pop(5)
            rows = [r[:5] + r[6:] for r in rows]
        out += [md_table(heads, rows), ""]
        n = sum(1 for a in fat if a["flagged"])
        out += [f"{n} of {len(fat)} flagged. A flag means cost per {label} rose two months running, with at least 30 "
                f"{label}s in each month, while the ad kept a steady or rising share of spend.", ""]
    elif fm:
        out += [f"### Creative fatigue ({fm})", "", "No ad delivered in all three of the latest months.", ""]
    if cs.get("failed_months"):
        out += [f"**Missing data:** the per-ad pull failed for {', '.join(cs['failed_months'])}. Those months are "
                "understated in every table above.", ""]
    return "\n".join(out) + "\n"
