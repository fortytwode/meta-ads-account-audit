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
    failed = set(cs.get("failed_months") or [])
    if not months or failed.issuperset(months):
        note = f" The per-ad pull failed for {', '.join(sorted(failed))}." if failed else ""
        return f"{HEADER}\n\nNo per-ad monthly data available.{note}\n"
    fs = get_funnel_spec(account_map)
    currency, label = fs.get("currency") or "USD", fs.get("primary_label") or "conversion"
    fc = cs.get("format_counts") or {}
    out = [HEADER, "",
           f"Delivery rows show {cs.get('ads', 0)} ads from {months[0]} to {months[-1]}. "
           f"Counts by format are {fc.get('Video', 0)} video, {fc.get('Static', 0)} static, "
           f"and {fc.get('Mixed or unclear', 0)} mixed or unclear.",
           "",
           "Format is a delivery proxy. Video requires reported 3-second plays on at least 5% of impressions. "
           "Static requires an explicit zero. Lower play rates or missing play counts are mixed or unclear.", ""]

    # (a) launches
    out += ["### New ads launched per month", ""]
    rows = [[mo] + ([DASH] * 4 if mo in failed else
                     [cs["launches"][mo][f] for f in FORMATS] + [sum(cs["launches"][mo].values())])
            for mo in months]
    out += [md_table(["Month", "Video", "Static", "Mixed or unclear", "Total new"], rows), ""]
    known = cs.get("ads_with_creation_date", 0)
    note = f"Launch month is the ad's creation date in Meta ({known} of {cs.get('ads', 0)} ads have one). For ads without a creation date, first observed delivery after the first month is used when earlier pulls succeeded. Duplicated ads get new dates."
    if cs.get("launched_before_window"):
        note += (f" {cs['launched_before_window']} ads were created before {months[0]} or have an unknown launch month, "
                 "so they are excluded from launch counts.")
    out += [note, ""]

    # (b)+(c) format mix
    out += ["### Format mix by month", ""]
    rows = []
    for mo in months:
        if mo in failed:
            rows.append([mo] + [DASH] * 8)
            continue
        act, sp = cs["active"][mo], cs["spend_by_format"][mo]
        n, s = sum(act.values()), sum(sp.values())
        mixed = "Mixed or unclear"
        rows.append([mo, n, _share(act["Video"], n), _share(act["Static"], n), _share(act[mixed], n),
                     fmt_money(s, currency), _share(sp["Video"], s), _share(sp["Static"], s), _share(sp[mixed], s)])
    out += [md_table(["Month", "Active ads", "Video (count)", "Static (count)", "Mixed (count)",
                      "Spend", "Video (spend)", "Static (spend)", "Mixed (spend)"], rows), ""]
    out += ["Mixed or unclear can include ads that serve both images and video, or ads with incomplete play "
            "reporting. Its spend share shows how much delivery could not be classified.", ""]

    # (d) freshness
    out += ["### Spend by ad age (freshness)", ""]
    rows = []
    for mo in months:
        if mo in failed:
            rows.append([mo] + [DASH] * 5)
            continue
        c = cs["cohorts"][mo]
        s = sum(c.values())
        rows.append([mo, fmt_money(s, currency), _share(c["this_month"], s), _share(c["1_2_months"], s),
                     _share(c["3_plus_months"], s), _share(c["unknown"], s)])
    out += [md_table(["Month", "Spend", "Launched that month", "1 to 2 months old",
                      "3+ months old", "Age unknown"], rows), ""]

    # (e) fatigue
    fat = cs.get("fatigue") or []
    fm = " / ".join(cs.get("fatigue_months") or [])
    if fat and not failed.intersection(cs.get("fatigue_months") or []):
        out += [f"### Creative fatigue ({fm})", "",
                "The highest-spend ads over the period that had spend in all three months. Format labels "
                "come from the delivery proxy and can be unclear even when CPA is available.", ""]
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
                f"{label}s in each month, with its final share of spend at least 90% of its initial share.", ""]
    elif len(cs.get("fatigue_months") or []) == 3:
        if failed.intersection(cs["fatigue_months"]):
            note = "A failed pull left this comparison incomplete."
        else:
            note = "No ad had spend in all three months."
        out += [f"### Creative fatigue ({fm})", "", note, ""]
    if cs.get("failed_months"):
        out += [f"**Missing data:** the per-ad pull failed for {', '.join(cs['failed_months'])}. Those months are "
                "marked with dashes where they fall within the displayed range.", ""]
    return "\n".join(out) + "\n"
