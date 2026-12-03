"""Meta Ads API data pulls for the account-structure-audit skill.

Each function returns raw list-of-dicts from the API. No normalization.
"""
import json
import logging
from datetime import date, timedelta

from _shared import (
    META_BASE,
    complete_month_range,
    paginate,
    month_start,
    months_back_from,
    days_back_from,
    fmt_date,
)

logger = logging.getLogger(__name__)

# Results follow each ad set's own attribution setting (click and view windows), the
# same as Ads Manager's default view. Sent on every insights call so the whole audit
# is on one consistent basis.
ATTRIBUTION = {"use_unified_attribution_setting": "true"}

# Windows requested side by side for the sensitivity table.
ATTRIBUTION_WINDOWS = ["1d_click", "7d_click", "28d_click", "1d_view", "1d_ev"]

# Months whose per-ad pull failed, so the audit can say the month is missing.
FAILED_AD_MONTHS: list[str] = []


def pull_account_meta(ad_account_id: str, token: str) -> dict:
    """Account-level metadata: currency, timezone, name."""
    import requests
    r = requests.get(
        f"{META_BASE}/{ad_account_id}",
        params={
            "access_token": token,
            "fields": "id,name,currency,timezone_name,account_status,created_time",
        },
        timeout=30,
    )
    r.raise_for_status()
    return r.json()


def pull_lifetime_monthly_account(ad_account_id: str, token: str, months: int = 24) -> list[dict]:
    """Monthly account-level insights for the last N completed months. Returns one row per month."""
    today = date.today()
    out: list[dict] = []
    for i in range(months, 0, -1):
        ms = months_back_from(today, i)
        # Compute next month start for `until`
        if ms.month == 12:
            me = date(ms.year + 1, 1, 1)
        else:
            me = date(ms.year, ms.month + 1, 1)
        # Cap at today
        until = min(me - timedelta(days=1), today)  # `until` is inclusive
        if ms >= today:
            continue
        rows = paginate(
            f"{META_BASE}/{ad_account_id}/insights",
            {
                "access_token": token,
                **ATTRIBUTION,
                "level": "account",
                "time_range": json.dumps({"since": fmt_date(ms), "until": fmt_date(until)}),
                "fields": "spend,impressions,clicks,inline_link_clicks,actions,action_values,conversions,date_start,date_stop",
            },
            max_pages=2,
        )
        if rows:
            row = rows[0]
            row["month"] = ms.isoformat()
            out.append(row)
    return out


def pull_per_objective_monthly(ad_account_id: str, token: str, months: int = 12) -> list[dict]:
    """Monthly insights split by objective. Uses breakdowns via campaign-level rollup."""
    today = date.today()
    out: list[dict] = []
    for i in range(months, 0, -1):
        ms = months_back_from(today, i)
        if ms.month == 12:
            me = date(ms.year + 1, 1, 1)
        else:
            me = date(ms.year, ms.month + 1, 1)
        until = min(me - timedelta(days=1), today)  # `until` is inclusive
        if ms >= today:
            continue
        # Pull campaign-level for the month, then aggregate by objective downstream
        rows = paginate(
            f"{META_BASE}/{ad_account_id}/insights",
            {
                "access_token": token,
                **ATTRIBUTION,
                "level": "campaign",
                "time_range": json.dumps({"since": fmt_date(ms), "until": fmt_date(until)}),
                "fields": "campaign_id,campaign_name,objective,spend,impressions,actions,action_values,conversions",
                "limit": 500,
            },
            max_pages=10,
        )
        for r in rows:
            r["month"] = ms.isoformat()
        out.extend(rows)
    return out


def pull_campaigns_meta(ad_account_id: str, token: str) -> list[dict]:
    """All campaigns (active + paused) with config metadata."""
    return paginate(
        f"{META_BASE}/{ad_account_id}/campaigns",
        {
            "access_token": token,
            "fields": "id,name,objective,status,effective_status,bid_strategy,daily_budget,lifetime_budget,buying_type,start_time,stop_time,created_time",
            "limit": 500,
        },
        max_pages=20,
    )


def pull_per_campaign_insights(ad_account_id: str, token: str, days: int = 90) -> list[dict]:
    """Per-campaign insights for the last N days."""
    today = date.today()
    since = days_back_from(today, days)
    return paginate(
        f"{META_BASE}/{ad_account_id}/insights",
        {
            "access_token": token,
            **ATTRIBUTION,
            "level": "campaign",
            "time_range": json.dumps({"since": fmt_date(since), "until": fmt_date(today)}),
            "fields": "campaign_id,campaign_name,spend,impressions,actions,action_values,conversions,objective",
            "limit": 500,
        },
        max_pages=20,
    )


def pull_adsets_meta(ad_account_id: str, token: str) -> list[dict]:
    """All ad sets with config metadata."""
    return paginate(
        f"{META_BASE}/{ad_account_id}/adsets",
        {
            "access_token": token,
            "fields": "id,name,campaign_id,status,effective_status,bid_strategy,bid_amount,daily_budget,lifetime_budget,optimization_goal,destination_type,billing_event,created_time,start_time,end_time,promoted_object,attribution_spec",
            "limit": 500,
        },
        max_pages=50,
    )


def pull_per_adset_insights(ad_account_id: str, token: str, days: int = 90) -> list[dict]:
    """Per-ad-set insights for the last N days."""
    today = date.today()
    since = days_back_from(today, days)
    return paginate(
        f"{META_BASE}/{ad_account_id}/insights",
        {
            "access_token": token,
            **ATTRIBUTION,
            "level": "adset",
            "time_range": json.dumps({"since": fmt_date(since), "until": fmt_date(today)}),
            "fields": "campaign_id,campaign_name,adset_id,adset_name,spend,impressions,actions,action_values,conversions",
            "limit": 500,
        },
        max_pages=50,
    )


def pull_structure_daily(ad_account_id: str, token: str, days: int = 120) -> list[dict]:
    """Daily ad-set-level delivery rows for structure-over-time analysis.

    This intentionally uses delivery data instead of names. A campaign/ad set is
    counted for a day only if Meta returns spend/impressions for that date.
    """
    today = date.today()
    since = days_back_from(today, days)
    out: list[dict] = []
    chunk_start = since
    while chunk_start < today:
        chunk_end = min(chunk_start + timedelta(days=30), today)
        try:
            rows = paginate(
                f"{META_BASE}/{ad_account_id}/insights",
                {
                    "access_token": token,
                    **ATTRIBUTION,
                    "level": "adset",
                    "time_increment": "1",
                    "time_range": json.dumps({"since": fmt_date(chunk_start), "until": fmt_date(chunk_end)}),
                    "fields": "campaign_id,campaign_name,adset_id,adset_name,spend,impressions,date_start,date_stop",
                    "limit": 500,
                },
                max_pages=80,
            )
        except Exception as e:
            logger.warning(
                "structure daily chunk %s..%s failed (%s); continuing",
                fmt_date(chunk_start),
                fmt_date(chunk_end),
                e.__class__.__name__,
            )
            rows = []
        out.extend(rows)
        chunk_start = chunk_end + timedelta(days=1)
    return out


def pull_ads_meta(ad_account_id: str, token: str) -> list[dict]:
    """All ads with adset_id mapping."""
    return paginate(
        f"{META_BASE}/{ad_account_id}/ads",
        {
            "access_token": token,
            "fields": "id,name,adset_id,campaign_id,status,effective_status,created_time",
            "limit": 500,
        },
        max_pages=50,
    )


def pull_per_ad_insights(ad_account_id: str, token: str, days: int = 30) -> list[dict]:
    """Per-ad insights for the last N days."""
    today = date.today()
    since = days_back_from(today, days)
    return paginate(
        f"{META_BASE}/{ad_account_id}/insights",
        {
            "access_token": token,
            **ATTRIBUTION,
            "level": "ad",
            "time_range": json.dumps({"since": fmt_date(since), "until": fmt_date(today)}),
            "fields": "ad_id,ad_name,adset_id,campaign_id,campaign_name,spend,impressions,actions,action_values,conversions",
            "limit": 500,
        },
        max_pages=50,
    )


def pull_per_ad_monthly(ad_account_id: str, token: str, months: int = 12) -> list[dict]:
    """Per-ad insights at MONTHLY granularity over the last N months.

    One row per ad per delivering month. Heavier than the 30d per-ad pull
    (Meta returns a row per ad-month it delivered), so callers should
    material-gate the result for large accounts. Powers decay-vs-scale
    trajectories and the CPA shift-share decomposition.
    """
    today = date.today()
    out: list[dict] = []
    for i in range(months, 0, -1):
        ms = months_back_from(today, i)
        if ms.month == 12:
            me = date(ms.year + 1, 1, 1)
        else:
            me = date(ms.year, ms.month + 1, 1)
        until = min(me - timedelta(days=1), today)  # `until` is inclusive
        if ms >= today:
            continue
        try:
            rows = paginate(
                f"{META_BASE}/{ad_account_id}/insights",
                {
                    "access_token": token,
                    **ATTRIBUTION,
                    "level": "ad",
                    "time_range": json.dumps({"since": fmt_date(ms), "until": fmt_date(until)}),
                    "fields": "ad_id,ad_name,adset_id,campaign_id,campaign_name,spend,impressions,inline_link_clicks,actions,action_values,conversions,video_thruplay_watched_actions,date_start,date_stop",
                    "limit": 500,
                },
                max_pages=50,
            )
        except Exception as e:
            logger.warning(
                "per-ad monthly chunk %s failed (%s); continuing",
                ms.isoformat(),
                e.__class__.__name__,
            )
            rows = []
            FAILED_AD_MONTHS.append(ms.isoformat()[:7])
        for r in rows:
            r["month"] = ms.isoformat()
        out.extend(rows)
    return out


def pull_activities(ad_account_id: str, token: str, days: int = 730) -> list[dict]:
    """Account-level edit/launch activity log, chunked to avoid Meta 500s."""
    today = date.today()
    since = days_back_from(today, days)
    out: list[dict] = []
    chunk_start = since
    while chunk_start < today:
        chunk_end = min(chunk_start + timedelta(days=30), today)
        try:
            out.extend(
                paginate(
                    f"{META_BASE}/{ad_account_id}/activities",
                    {
                        "access_token": token,
                        "since": fmt_date(chunk_start),
                        "until": fmt_date(chunk_end),
                        "limit": 500,
                    },
                    max_pages=5,
                )
            )
        except Exception as e:
            logger.warning(
                "activities chunk %s..%s failed (%s); continuing",
                fmt_date(chunk_start),
                fmt_date(chunk_end),
                e.__class__.__name__,
            )
        chunk_start = chunk_end + timedelta(days=1)
    return out


def pull_reach_monthly(ad_account_id: str, token: str, months: int = 6) -> dict:
    """Reach and frequency by calendar month, at account level and at campaign level.

    Reach is deduplicated by Meta at the level requested, so the account rows are
    true account-wide reach. Rows must never be added together across campaigns
    or months.
    """
    since, until = complete_month_range(date.today(), months)
    out = {}
    for level in ("account", "campaign"):
        fields = "spend,impressions,reach,frequency,cpm,inline_link_clicks,actions,action_values,conversions,date_start,date_stop"
        if level == "campaign":
            fields = "campaign_id,campaign_name," + fields
        rows = paginate(
            f"{META_BASE}/{ad_account_id}/insights",
            {
                "access_token": token,
                **ATTRIBUTION,
                "level": level,
                "time_increment": "monthly",
                "time_range": json.dumps({"since": fmt_date(since), "until": fmt_date(until)}),
                "fields": fields,
                "limit": 500,
            },
            max_pages=40,
        )
        for r in rows:
            r["month"] = (r.get("date_start") or "")[:7]
        out[level] = rows
    return out


# name -> Meta `breakdowns` value. Each is one account-level call.
BREAKDOWNS = {
    "age_gender": "age,gender",
    "country": "country",
    "placement": "publisher_platform,platform_position",
    "platform": "publisher_platform",
    "device": "impression_device",
}


def pull_breakdown_monthly(ad_account_id: str, token: str, breakdowns: str, months: int = 3) -> list[dict]:
    """Account-level insights by calendar month for one breakdown (for example "age,gender")."""
    since, until = complete_month_range(date.today(), months)
    rows = paginate(
        f"{META_BASE}/{ad_account_id}/insights",
        {
            "access_token": token,
            **ATTRIBUTION,
            "level": "account",
            "breakdowns": breakdowns,
            "time_increment": "monthly",
            "time_range": json.dumps({"since": fmt_date(since), "until": fmt_date(until)}),
            "fields": "spend,impressions,inline_link_clicks,actions,action_values,conversions,date_start,date_stop",
            "limit": 500,
        },
        max_pages=40,
    )
    for r in rows:
        r["month"] = (r.get("date_start") or "")[:7]
    return rows


def pull_attribution_windows(ad_account_id: str, token: str, months: int = 3) -> list[dict]:
    """Account-level results for the last complete months, split by attribution window.

    Each action comes back with one value per window (1d_click, 7d_click, ...), so the
    audit can show how much the result depends on the window chosen.
    """
    since, until = complete_month_range(date.today(), months)
    return paginate(
        f"{META_BASE}/{ad_account_id}/insights",
        {
            "access_token": token,
            "level": "account",
            **ATTRIBUTION,
            "action_attribution_windows": json.dumps(ATTRIBUTION_WINDOWS),
            "time_range": json.dumps({"since": fmt_date(since), "until": fmt_date(until)}),
            "fields": "spend,actions,action_values,conversions,date_start,date_stop",
        },
        max_pages=2,
    )
