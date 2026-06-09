"""Campaign/ad-set structure over time.

The account-level question this answers is operational: how many campaigns and
ad sets are actually delivering at a point in time, and how does that change?
It uses daily delivery rows, not naming convention parsing.
"""
from __future__ import annotations

import re
from collections import defaultdict
from datetime import date, datetime, timedelta

from sections._helpers import md_table, fmt_money, fmt_int, DASH


CT_RE = re.compile(r"(^|[_\-\s])CT\d", re.I)


def _parse_day(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return datetime.strptime(value[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def _week_start(day: date) -> date:
    return day - timedelta(days=day.weekday())


def _money_value(value) -> float:
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def _delivered(row: dict) -> bool:
    return _money_value(row.get("spend")) > 0 or _money_value(row.get("impressions")) > 0


def _daily_rollup(rows: list[dict]) -> dict[date, dict]:
    daily: dict[date, dict] = {}
    for row in rows:
        day = _parse_day(row.get("date_start"))
        if not day or not _delivered(row):
            continue
        bucket = daily.setdefault(
            day,
            {
                "campaigns": set(),
                "adsets": set(),
                "campaign_adsets": defaultdict(set),
                "spend": 0.0,
            },
        )
        campaign_id = row.get("campaign_id") or row.get("campaign_name")
        adset_id = row.get("adset_id") or row.get("adset_name")
        if campaign_id:
            bucket["campaigns"].add(campaign_id)
        if adset_id:
            bucket["adsets"].add(adset_id)
        if campaign_id and adset_id:
            bucket["campaign_adsets"][campaign_id].add(adset_id)
        bucket["spend"] += _money_value(row.get("spend"))
    return daily


def _weekly_rollup(daily: dict[date, dict]) -> dict[date, dict]:
    weekly: dict[date, dict] = {}
    for day, row in daily.items():
        wk = _week_start(day)
        bucket = weekly.setdefault(
            wk,
            {
                "days": 0,
                "daily_campaign_counts": [],
                "daily_adset_counts": [],
                "daily_adsets_per_campaign": [],
                "spend": 0.0,
            },
        )
        campaigns = len(row["campaigns"])
        adsets = len(row["adsets"])
        bucket["days"] += 1
        bucket["daily_campaign_counts"].append(campaigns)
        bucket["daily_adset_counts"].append(adsets)
        bucket["daily_adsets_per_campaign"].append(adsets / campaigns if campaigns else 0)
        bucket["spend"] += row["spend"]
    return weekly


def _avg(values: list[float]) -> float | None:
    vals = [v for v in values if v is not None]
    if not vals:
        return None
    return sum(vals) / len(vals)


def _campaign_lookup(account_map: dict) -> dict[str, dict]:
    return {
        str(c.get("id")): c
        for c in account_map.get("data", {}).get("campaigns_meta") or []
        if c.get("id")
    }


def _adsets_by_campaign(account_map: dict) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = defaultdict(list)
    for adset in account_map.get("data", {}).get("adsets_meta") or []:
        if adset.get("campaign_id"):
            out[str(adset["campaign_id"])].append(adset)
    return out


def _spend_by_campaign(rows: list[dict]) -> dict[str, float]:
    spend: dict[str, float] = defaultdict(float)
    for row in rows:
        cid = row.get("campaign_id")
        if cid and _delivered(row):
            spend[str(cid)] += _money_value(row.get("spend"))
    return spend


def _fmt_float(value: float | None, decimals: int = 1) -> str:
    if value is None:
        return DASH
    return f"{value:.{decimals}f}"


def render(account_map: dict) -> str:
    header = "## Account structure over time"
    data = account_map.get("data", {})
    rows = data.get("structure_daily_120d") or []
    currency = account_map.get("account_meta", {}).get("currency") or "USD"

    if not rows:
        return f"{header}\n\nNo daily structure rows available.\n"

    daily = _daily_rollup(rows)
    weekly = _weekly_rollup(daily)
    if not weekly:
        return f"{header}\n\nNo delivery recorded in the structure window.\n"

    latest_day = max(daily)
    latest = daily[latest_day]
    latest_campaigns = len(latest["campaigns"])
    latest_adsets = len(latest["adsets"])
    latest_adsets_per_campaign = latest_adsets / latest_campaigns if latest_campaigns else None

    week_rows = []
    for wk in sorted(weekly)[-13:]:
        item = weekly[wk]
        avg_campaigns = _avg(item["daily_campaign_counts"])
        avg_adsets = _avg(item["daily_adset_counts"])
        avg_apc = _avg(item["daily_adsets_per_campaign"])
        week_rows.append([
            wk.isoformat(),
            fmt_money(item["spend"], currency),
            _fmt_float(avg_campaigns),
            _fmt_float(avg_adsets),
            _fmt_float(avg_apc),
            fmt_int(item["days"]),
        ])

    camp_lookup = _campaign_lookup(account_map)
    adsets_by_campaign = _adsets_by_campaign(account_map)
    camp_spend = _spend_by_campaign(rows)
    ct_campaigns = []
    for cid, meta in camp_lookup.items():
        name = meta.get("name") or ""
        if not CT_RE.search(name):
            continue
        created = _parse_day(meta.get("created_time")) or date.min
        ct_campaigns.append((created, cid, meta))
    ct_campaigns.sort(reverse=True, key=lambda x: x[0])

    ct_rows = []
    for created, cid, meta in ct_campaigns[:12]:
        ct_rows.append([
            meta.get("name") or cid,
            created.isoformat() if created != date.min else DASH,
            meta.get("effective_status") or meta.get("status") or DASH,
            fmt_int(len(adsets_by_campaign.get(cid, []))),
            fmt_money(camp_spend.get(cid, 0), currency),
        ])

    weeks_sorted = sorted(weekly)
    first_complete = None
    last_complete = None
    for wk in weeks_sorted:
        if weekly[wk]["days"] >= 5:
            first_complete = wk
            break
    for wk in reversed(weeks_sorted):
        if weekly[wk]["days"] >= 5:
            last_complete = wk
            break

    read_bits = [
        (
            f"Latest delivery day `{latest_day.isoformat()}` had **{fmt_int(latest_campaigns)} campaigns** "
            f"and **{fmt_int(latest_adsets)} ad sets** delivering "
            f"({_fmt_float(latest_adsets_per_campaign)} ad sets/campaign)."
        )
    ]
    if first_complete and last_complete and first_complete != last_complete:
        first = weekly[first_complete]
        last = weekly[last_complete]
        read_bits.append(
            "Average daily delivering structure moved from "
            f"**{_fmt_float(_avg(first['daily_campaign_counts']))} campaigns / "
            f"{_fmt_float(_avg(first['daily_adset_counts']))} ad sets** in week "
            f"`{first_complete.isoformat()}` to **{_fmt_float(_avg(last['daily_campaign_counts']))} campaigns / "
            f"{_fmt_float(_avg(last['daily_adset_counts']))} ad sets** in week `{last_complete.isoformat()}`."
        )
    if ct_campaigns:
        read_bits.append(
            f"Detected **{fmt_int(len(ct_campaigns))} CT-labeled campaigns** in campaign metadata. "
            "This is a structure signal only: it indicates a recurring creative-test campaign cadence, "
            "not creative format mix."
        )

    parts = [
        header,
        "",
        " ".join(read_bits),
        "",
        "### Weekly delivering structure",
        md_table(
            ["Week start", "Spend", "Avg daily campaigns", "Avg daily ad sets", "Avg ad sets/campaign", "Delivery days"],
            week_rows,
        ),
    ]
    if ct_rows:
        parts.extend([
            "",
            "### Recent CT-labeled campaigns",
            md_table(
                ["Campaign", "Created", "Status", "Ad sets", "120d spend"],
                ct_rows,
            ),
        ])
    return "\n".join(parts) + "\n"
