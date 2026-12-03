"""Creative summary: launches, format mix, freshness, fatigue and video attention.

Computed in run.py from the FULL per-ad monthly rows (before the material gate),
so counts cover every ad that delivered, not only the high-spend ones. Pure
function, no I/O: the sections only render what this returns.
"""
from collections import defaultdict

from _shared import get_action, get_event_value

VIDEO_SHARE = 0.05   # 3-second plays on at least 5% of impressions -> Video
LOW_VOLUME = 30      # fewer conversions than this in a comparison = directional only
FORMATS = ("Video", "Static", "Mixed or unclear")


def _f(v) -> float:
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def _thruplays(row: dict) -> float:
    return sum(_f(a.get("value")) for a in row.get("video_thruplay_watched_actions") or [])


def classify_format(impressions: float, plays_3s: float) -> str:
    """Video / Static from delivery, never from the ad name.

    Image ads can record a trickle of video plays (music or motion added by Meta),
    so a small non-zero share is reported as "Mixed or unclear" instead of guessed.
    """
    if impressions <= 0:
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


def build(per_ad_monthly: list[dict], ads_meta: list[dict], primary_event: str | None) -> dict:
    created = {a.get("id"): (a.get("created_time") or "")[:7] for a in ads_meta if a.get("id")}
    ads: dict = {}
    for r in per_ad_monthly:
        ad_id, month = r.get("ad_id"), (r.get("month") or "")[:7]
        if not ad_id or not month:
            continue
        a = ads.setdefault(ad_id, {"name": r.get("ad_name") or "", "campaign": r.get("campaign_name") or "", "m": {}})
        m = a["m"].setdefault(month, defaultdict(float))
        m["spend"] += _f(r.get("spend"))
        m["impressions"] += _f(r.get("impressions"))
        m["clicks"] += _f(r.get("inline_link_clicks"))
        m["plays_3s"] += get_action(r.get("actions"), "video_view")
        m["thruplays"] += _thruplays(r)
        if primary_event:
            m["events"] += get_event_value(r, primary_event)

    seen = sorted({mo for a in ads.values() for mo in a["m"]})
    if not seen:
        return {"months": [], "ads": 0}
    # Continuous range, so a fully paused month still shows up (with zeros).
    months, cur = [], seen[0]
    while cur <= seen[-1]:
        months.append(cur)
        y, m = int(cur[:4]), int(cur[5:7])
        cur = f"{y + (m == 12)}-{(m % 12) + 1:02d}"
    first_month = months[0]

    for ad_id, a in ads.items():
        tot = defaultdict(float)
        for m in a["m"].values():
            for k, v in m.items():
                tot[k] += v
        a["total"] = dict(tot)
        a["format"] = classify_format(tot["impressions"], tot["plays_3s"])
        first_seen = min(a["m"])
        c = created.get(ad_id) or ""
        # A creation date is the launch date when Meta gives one. Without it, an ad
        # already delivering in the first month may have launched earlier.
        a["launch"] = c or first_seen
        a["launch_known"] = bool(c) or first_seen != first_month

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
    ranked = sorted(ads.values(), key=lambda a: -a["total"].get("spend", 0))

    # Fatigue: top spenders that delivered in each of the latest three months.
    fatigue = []
    last3_months = months[-3:]
    eligible = [x for x in ranked if len(months) >= 3 and all(mo in x["m"] for mo in last3_months)]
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
    for a in ads.values():
        if a["format"] != "Video":
            continue
        t = defaultdict(float)
        for mo in recent:
            for k, v in (a["m"].get(mo) or {}).items():
                t[k] += v
        if t["spend"] <= 0 or t["impressions"] <= 0:
            continue
        video.append({
            "name": a["name"],
            "spend": round(t["spend"], 2),
            "hook": t["plays_3s"] / t["impressions"],
            "hold": t["thruplays"] / t["plays_3s"] if t["plays_3s"] else None,
            "events": t["events"],
            "cpa": t["spend"] / t["events"] if t["events"] else None,
        })
    video.sort(key=lambda v: -v["spend"])

    return {
        "months": months,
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
