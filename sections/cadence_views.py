"""Cadence views, weekly-binned tables for creation, kill, edit cadence.

Pulls from campaigns_meta.created_time, ads_meta.created_time, and the activities
24-month log. Substring-matches event_type to be resilient to API version drift.
"""
from collections import Counter, defaultdict
from datetime import datetime, timedelta, date
from sections._helpers import md_table, DASH


def _parse_iso(t: str) -> date | None:
    """Parse Meta's timestamp like '2026-04-22T19:34:20+0200' -> date."""
    if not t:
        return None
    try:
        return datetime.fromisoformat(t.replace("Z", "+00:00")).date()
    except (ValueError, TypeError):
        try:
            return datetime.strptime(t[:10], "%Y-%m-%d").date()
        except ValueError:
            return None


def _week_start(d: date) -> date:
    """Monday of the ISO week containing d."""
    return d - timedelta(days=d.weekday())


def _bin_by_week(timestamps: list[date]) -> dict[date, int]:
    counts: Counter = Counter()
    for d in timestamps:
        if d is None:
            continue
        counts[_week_start(d)] += 1
    return dict(counts)


def _render_weekly_bins(counts: dict[date, int], audit_date: date, weeks_back: int = 12) -> list[list[str]]:
    """Build a table of trailing N weeks for binned counts."""
    today_week = _week_start(audit_date)
    rows = []
    for i in range(weeks_back, -1, -1):
        wk = today_week - timedelta(weeks=i)
        rows.append([wk.isoformat(), str(counts.get(wk, 0))])
    return rows


def render(account_map: dict) -> str:
    audit_date_str = account_map.get("audit_date")
    audit_date = date.fromisoformat(audit_date_str) if audit_date_str else date.today()

    campaigns_meta = account_map.get("data", {}).get("campaigns_meta") or []
    ads_meta = account_map.get("data", {}).get("ads_meta") or []
    activities = account_map.get("data", {}).get("activities_24mo") or []

    header = "## Cadence views"
    sections = [header, ""]

    # === A. Campaigns created per week (last 13 weeks) ===
    sections.append("### Campaigns created per week (last 13 weeks)")
    if not campaigns_meta:
        sections.append("No campaign data.\n")
    else:
        camp_dates = [_parse_iso(c.get("created_time")) for c in campaigns_meta]
        camp_counts = _bin_by_week(camp_dates)
        rows = _render_weekly_bins(camp_counts, audit_date)
        sections.append(md_table(["Week starting", "New campaigns"], rows))

    # === B. Ads created per week (last 13 weeks) ===
    sections.append("\n### Ads created per week (last 13 weeks)")
    if not ads_meta:
        sections.append("No ad data.\n")
    else:
        ad_dates = [_parse_iso(a.get("created_time")) for a in ads_meta]
        ad_counts = _bin_by_week(ad_dates)
        rows = _render_weekly_bins(ad_counts, audit_date)
        sections.append(md_table(["Week starting", "New ads"], rows))

    # === C. Ad-status changes per week (last 13 weeks) ===
    # ACTIVE → PAUSED transitions are buried in update_ad_run_status events; just count those.
    sections.append("\n### Ad-status updates per week (last 13 weeks)")
    if not activities:
        sections.append("No activity data.\n")
    else:
        status_dates: list[date] = []
        for a in activities:
            event_type = (a.get("event_type") or "").lower()
            if "run_status" in event_type and "ad_set" not in event_type:  # ad-level
                d = _parse_iso(a.get("event_time"))
                if d:
                    status_dates.append(d)
        status_counts = _bin_by_week(status_dates)
        rows = _render_weekly_bins(status_counts, audit_date)
        sections.append(md_table(["Week starting", "Ad-status updates"], rows))

    # === D. Bid + budget edits per active ad set per week (last 13 weeks) ===
    sections.append("\n### Bid + budget edits per active ad set per week (last 13 weeks)")
    if not activities:
        sections.append("No activity data.\n")
    else:
        edits_per_week: defaultdict[date, int] = defaultdict(int)
        edits_per_adset_per_week: defaultdict[tuple[date, str], int] = defaultdict(int)
        for a in activities:
            event_type = (a.get("event_type") or "").lower()
            if "bid" not in event_type and "budget" not in event_type:
                continue
            d = _parse_iso(a.get("event_time"))
            if not d:
                continue
            wk = _week_start(d)
            edits_per_week[wk] += 1
            obj_id = a.get("object_id")
            if obj_id:
                edits_per_adset_per_week[(wk, obj_id)] += 1
        active_adsets = sum(1 for x in account_map.get("data", {}).get("adsets_meta", [])
                            if x.get("effective_status") == "ACTIVE")
        rows = []
        today_week = _week_start(audit_date)
        for i in range(13, -1, -1):
            wk = today_week - timedelta(weeks=i)
            total = edits_per_week.get(wk, 0)
            distinct_adsets_edited = sum(1 for (w, _o) in edits_per_adset_per_week if w == wk)
            avg_per_active = (total / active_adsets) if active_adsets else 0
            rows.append([
                wk.isoformat(),
                str(total),
                str(distinct_adsets_edited),
                f"{avg_per_active:.2f}",
            ])
        sections.append(md_table(
            ["Week starting", "Total edits", "Distinct ad sets edited", "Per active ad set"],
            rows,
        ))
        sections.append(
            "\n*Per active ad set* uses the current count of ACTIVE ad sets as the denominator. "
            "A healthy cadence is < 1 edit per ad set per week (per Meta best practice; high cadence "
            "triggers re-learning loops). 0 weeks recently = either healthy or post-handoff drop.\n"
        )

    return "\n".join(sections) + "\n"
