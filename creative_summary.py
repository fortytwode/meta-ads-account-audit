"""Creative summary: launches, format mix, freshness, fatigue and video attention.

Computed in run.py from the FULL per-ad monthly rows (before the material gate),
so counts cover every ad that delivered, not only the high-spend ones. Pure
function, no I/O: the sections only render what this returns.
"""
from collections import defaultdict
from math import isfinite

from _shared import get_event_value, get_purchase_value, get_purchases, purchase_type

VIDEO_SHARE = 0.05   # 3-second plays on at least 5% of impressions -> Video
LOW_VOLUME = 30      # fewer conversions than this in a comparison = directional only
FORMATS = ("Video", "Static", "Mixed or unclear")


def _f(v) -> float:
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def _reported_counts(actions, action_type=None):
    counts = []
    for action in actions or []:
        if action_type is not None and action.get("action_type") != action_type:
            continue
        try:
            count = float(action.get("value"))
        except (TypeError, ValueError):
            continue
        if isfinite(count) and count >= 0:
            counts.append(count)
    return counts


def classify_format(impressions: float, plays_3s: float | None) -> str:
    """Video / Static from delivery, never from the ad name.

    Image ads can record a trickle of video plays (music or motion added by Meta),
    so a small non-zero share is reported as "Mixed or unclear" instead of guessed.
    """
    if impressions <= 0 or plays_3s is None:
        return "Mixed or unclear"
    share = plays_3s / impressions
    if share >= VIDEO_SHARE:
        return "Video"
    if plays_3s == 0:
        return "Static"
    return "Mixed or unclear"


def _months_between(a: str, b: str) -> int:
    """Whole months from YYYY-MM a to YYYY-MM b."""
    return (int(b[:4]) - int(a[:4])) * 12 + int(b[5:7]) - int(a[5:7])


def build(
    per_ad_monthly: list[dict], ads_meta: list[dict], primary_event: str | None,
    *, window_months: list[str] | None = None, failed_months: list[str] | None = None,
) -> dict:
    failed = sorted(set(failed_months or []))
    requested = set(window_months or [])
    ptype = purchase_type(per_ad_monthly)
    created = {a.get("id"): (a.get("created_time") or "")[:7] for a in ads_meta if a.get("id")}
    ads: dict = {}
    for r in per_ad_monthly:
        ad_id, month = r.get("ad_id"), (r.get("month") or r.get("date_start") or "")[:7]
        if not ad_id or not month or (requested and month not in requested):
            continue
        a = ads.setdefault(ad_id, {"name": r.get("ad_name") or "", "campaign": r.get("campaign_name") or "", "m": {}})
        m = a["m"].setdefault(month, defaultdict(float))
        m["spend"] += _f(r.get("spend"))
        impressions = _f(r.get("impressions"))
        m["impressions"] += impressions
        m["clicks"] += _f(r.get("inline_link_clicks"))
        plays = _reported_counts(r.get("actions"), "video_view")
        thruplays = _reported_counts(r.get("video_thruplay_watched_actions"))
        if plays:
            m["plays_3s"] += plays[0]
            if plays[0] > 0 and not thruplays:
                m["missing_thruplays"] += 1
        elif impressions > 0:
            m["missing_plays"] += 1
        m["thruplays"] += sum(thruplays)
        if primary_event:
            m["events"] += get_event_value(r, primary_event)
        m["value"] += get_purchase_value(r, ptype)
        m["purchases"] += get_purchases(r, ptype)

    seen = sorted(requested or ({mo for a in ads.values() for mo in a["m"]} | set(failed)))
    if not seen:
        return {"months": [], "ads": 0, "failed_months": failed}
    # Continuous range, so a fully paused month still shows up (with zeros).
    months, cur = [], seen[0]
    while cur <= seen[-1]:
        months.append(cur)
        y, m = int(cur[:4]), int(cur[5:7])
        cur = f"{y + (m == 12)}-{(m % 12) + 1:02d}"
    first_month = months[0]
    ads = {
        ad_id: a for ad_id, a in ads.items()
        if any(m["impressions"] > 0 or m["spend"] > 0 for m in a["m"].values())
    }
    last3_months = months[-3:]
    recent_incomplete = bool(set(failed).intersection(last3_months))

    for ad_id, a in ads.items():
        tot = defaultdict(float)
        for m in a["m"].values():
            for k, v in m.items():
                tot[k] += v
        a["format"] = classify_format(tot["impressions"], None if tot["missing_plays"] else tot["plays_3s"])
        first_seen = min(mo for mo, m in a["m"].items() if m["impressions"] > 0 or m["spend"] > 0)
        c = created.get(ad_id) or ""
        # A creation date is the launch date when Meta gives one. Without it, an ad
        # already delivering in the first month may have launched earlier.
        a["launch"] = c or first_seen
        a["launch_known"] = bool(c) or (first_seen != first_month and not any(mo < first_seen for mo in failed))

    launches = {mo: {f: 0 for f in FORMATS} for mo in months}
    before_window = 0
    for a in ads.values():
        if not a["launch_known"] or a["launch"] < first_month:
            before_window += 1
        elif a["launch"] in launches:
            launches[a["launch"]][a["format"]] += 1

    active = {mo: {f: 0 for f in FORMATS} for mo in months}
    spend_fmt = {mo: {f: 0.0 for f in FORMATS} for mo in months}
    cohorts = {mo: {"this_month": 0.0, "1_2_months": 0.0, "3_plus_months": 0.0, "unknown": 0.0} for mo in months}
    for a in ads.values():
        for mo, m in a["m"].items():
            if m["impressions"] > 0:
                active[mo][a["format"]] += 1
            spend_fmt[mo][a["format"]] += m["spend"]
            if not a["launch_known"]:
                cohorts[mo]["unknown"] += m["spend"]
                continue
            age = _months_between(a["launch"], mo)
            key = "this_month" if age <= 0 else "1_2_months" if age <= 2 else "3_plus_months"
            cohorts[mo][key] += m["spend"]

    month_spend = {mo: sum(spend_fmt[mo].values()) for mo in months}

    # Fatigue: top spenders that delivered in each of the latest three months.
    fatigue = []
    eligible = [
        a for a in ads.values()
        if len(months) >= 3 and not recent_incomplete and all(
            mo in a["m"] and a["m"][mo]["spend"] > 0 for mo in last3_months
        )
    ]
    eligible.sort(key=lambda a: -sum(a["m"][mo]["spend"] for mo in last3_months))
    for a in eligible[:10]:
        series = []
        for mo in last3_months:
            m = a["m"][mo]
            series.append({
                "month": mo,
                "spend": round(m["spend"], 2),
                "share": m["spend"] / month_spend[mo] if month_spend[mo] else None,
                "ctr": m["clicks"] / m["impressions"] if m["impressions"] else None,
                "events": m["events"],
                "cpa": m["spend"] / m["events"] if m["events"] else None,
                "roas": m["value"] / m["spend"] if m["spend"] else None,
            })
        cpas = [s["cpa"] for s in series]
        flagged = (
            all(c is not None for c in cpas) and cpas[0] < cpas[1] < cpas[2]
            and all(s["events"] >= LOW_VOLUME for s in series)
            and series[0]["share"] is not None and series[2]["share"] is not None
            and series[2]["share"] >= series[0]["share"] * 0.9
        )
        fatigue.append({"name": a["name"], "format": a["format"], "series": series, "flagged": flagged})

    # Video attention over the last three complete months.
    recent = months[-3:]
    video = []
    for a in ads.values() if not recent_incomplete else ():
        t = defaultdict(float)
        for mo in recent:
            for k, v in (a["m"].get(mo) or {}).items():
                t[k] += v
        if t["spend"] <= 0 or t["missing_plays"] or classify_format(t["impressions"], t["plays_3s"]) != "Video":
            continue
        video.append({
            "name": a["name"],
            "spend": round(t["spend"], 2),
            "hook": t["plays_3s"] / t["impressions"],
            "hold": t["thruplays"] / t["plays_3s"] if not t["missing_thruplays"] else None,
            "events": t["events"],
            "cpa": t["spend"] / t["events"] if t["events"] else None,
            "purchases": t["purchases"],
            "roas": t["value"] / t["spend"],
        })
    video.sort(key=lambda v: -v["spend"])

    # Value view over the latest three months: who holds the spend vs who earns the revenue.
    value = None
    if ptype and not recent_incomplete:
        tot = []
        for a in ads.values():
            s = sum((a["m"].get(mo) or {}).get("spend", 0) for mo in recent)
            v = sum((a["m"].get(mo) or {}).get("value", 0) for mo in recent)
            pu = sum((a["m"].get(mo) or {}).get("purchases", 0) for mo in recent)
            if s > 0:
                tot.append({"name": a["name"], "format": a["format"], "spend": s, "value": v, "purchases": pu})
        tot.sort(key=lambda x: -x["spend"])
        S, V = sum(x["spend"] for x in tot), sum(x["value"] for x in tot)
        n = len(tot)
        if n >= 100:
            tiers = [("Top 1%", max(1, n // 100)), ("Top 5%", max(1, n // 20)), ("Top 10%", max(1, n // 10))]
        else:
            tiers = [(f"Top {k}", k) for k in (1, 5, 10) if k <= n]
        conc = [{"tier": name, "ads": k,
                 "spend_share": sum(x["spend"] for x in tot[:k]) / S if S else None,
                 "value_share": sum(x["value"] for x in tot[:k]) / V if V else None} for name, k in tiers]
        by_format = {}
        for f in FORMATS:
            fs_, fv = sum(x["spend"] for x in tot if x["format"] == f), sum(x["value"] for x in tot if x["format"] == f)
            by_format[f] = {"spend": round(fs_, 2), "value": round(fv, 2)}
        account_roas = V / S if S else None
        # Spend traps: at least 2% of spend at under half the window's ROAS, and either
        # 30+ purchases, or so few purchases that it has spent three purchases' worth for them.
        P = sum(x["purchases"] for x in tot)
        cost_per_purchase = S / P if P else None
        traps = []
        for x in tot[:30]:
            if not account_roas or x["spend"] < 0.02 * S or x["value"] / x["spend"] >= account_roas * 0.5:
                continue
            trusted = x["purchases"] >= LOW_VOLUME or (
                cost_per_purchase and x["spend"] >= 3 * cost_per_purchase)
            if trusted:
                traps.append(dict(x, roas=x["value"] / x["spend"]))
        value = {"purchase_type": ptype, "months": recent, "ads": n, "spend": round(S, 2), "value": round(V, 2),
                 "concentration": conc, "by_format": by_format, "spend_traps": traps[:8],
                 "window_roas": account_roas}

    return {
        "months": months,
        "failed_months": failed,
        "value": value,
        "ads": len(ads),
        "ads_with_creation_date": sum(1 for i in ads if created.get(i)),
        "launched_before_window": before_window,
        "format_counts": {f: sum(1 for a in ads.values() if a["format"] == f) for f in FORMATS},
        "launches": launches,
        "active": active,
        "spend_by_format": {mo: {f: round(v, 2) for f, v in d.items()} for mo, d in spend_fmt.items()},
        "cohorts": {mo: {k: round(v, 2) for k, v in d.items()} for mo, d in cohorts.items()},
        "fatigue": fatigue,
        "fatigue_months": last3_months,
        "video_recent_months": recent,
        "video": video[:15],
        "video_ads_total": len(video),
    }
