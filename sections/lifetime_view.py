"""Account-level lifetime view: monthly spend / primary CPA / funnel ratios.

Reads account_map['data']['insights_lifetime_monthly']. Picks the top-spend track's
primary event as the "primary event" for the CPA column.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from _shared import get_event_value, purchase_value_entry  # noqa: E402
from sections._funnel import value_mode  # noqa: E402
from sections._helpers import md_table, fmt_money, fmt_int, fmt_ratio, DASH  # noqa: E402

INSTALL_EVENT_NAMES = ["mobile_app_install", "app_install"]
FIRST_OPEN_EVENT_NAMES = ["omni_activate_app"]
REGISTRATION_EVENT_NAMES = ["complete_registration"]
TRIAL_EVENT_NAMES = ["start_trial_total", "start_trial"]
SUB_EVENT_NAMES = ["subscribe_total", "subscribe"]


def _event_count(row, aliases):
    """Select one reported alias; Meta may return the same total under two names."""
    for name in aliases:
        for array in ("conversions", "actions"):
            for action in row.get(array) or []:
                if action.get("action_type") == name and action.get("value") is not None:
                    try:
                        return float(action["value"])
                    except (TypeError, ValueError):
                        continue
    return None


def _primary_event_for_top_track(account_map: dict) -> tuple[str | None, str | None, str]:
    """Return (event_name, array, label) for the top-spend track with a known primary event."""
    for o in account_map.get("objectives", []):
        if o.get("primary_event"):
            return o["primary_event"], o.get("primary_event_array"), o.get("track_id", "unknown")
    return None, None, "(none)"


def render(account_map: dict) -> str:
    monthly = account_map.get("data", {}).get("insights_lifetime_monthly") or []
    currency = account_map.get("account_meta", {}).get("currency") or "USD"
    primary_event, primary_array, track_label = _primary_event_for_top_track(account_map)

    header = "## Account-level lifetime view"
    if not monthly:
        return f"{header}\n\nLifetime data unavailable.\n"

    intro_parts = [
        f"Monthly account-level totals across the account-age window "
        f"({len(monthly)} completed months pulled).",
    ]
    window = account_map.get("window", {}) or {}
    if window.get("truncated_by_meta_insights_cap"):
        intro_parts.append(
            f"Meta Insights rejected older months; this view uses the maximum API-available "
            f"{window.get('lifetime_months', len(monthly))}-month window "
            f"from an account age of {window.get('account_age_months', '?')} months."
        )
    if primary_event:
        intro_parts.append(
            f"Primary CPA column uses **{primary_event}** "
            f"(top-spend track: `{track_label}`)."
        )
    intro = " ".join(intro_parts)

    vm = value_mode(account_map)
    rows = []
    sorted_monthly = sorted(monthly, key=lambda r: r.get("month") or r.get("date_start", ""))
    for r in sorted_monthly:
        month = r.get("month") or (r.get("date_start", "")[:7])
        spend = float(r.get("spend") or 0)
        installs = _event_count(r, INSTALL_EVENT_NAMES)
        first_open = _event_count(r, FIRST_OPEN_EVENT_NAMES)
        regs = _event_count(r, REGISTRATION_EVENT_NAMES)
        trials = _event_count(r, TRIAL_EVENT_NAMES)
        subs = _event_count(r, SUB_EVENT_NAMES)
        _, revenue = purchase_value_entry(r, vm["purchase_type"])
        # Primary CPA
        # Meta reports the same event under actions or conversions depending on the account.
        pe_count = get_event_value(r, primary_event) if primary_event else 0
        primary_cpa = fmt_money(spend / pe_count, currency) if pe_count > 0 else DASH

        rows.append([
            month,
            fmt_money(spend, currency),
            fmt_int(installs),
            fmt_int(first_open),
            fmt_int(regs),
            fmt_int(trials),
            fmt_int(subs),
            primary_cpa,
            fmt_ratio(first_open, installs),
            fmt_ratio(regs, first_open),
            fmt_ratio(trials, regs),
            fmt_ratio(subs, trials),
        ] + ([fmt_money(revenue, currency), fmt_ratio(revenue, spend, as_pct=False)] if vm["on"] else []))

    table = md_table(
        [
            "Month",
            "Spend",
            "Installs",
            "FO",
            "Reg",
            "Trials",
            "Subs",
            "Primary CPA",
            "FO/Install",
            "Reg/FO",
            "Trial/Reg",
            "Sub/Trial",
        ] + (["Purchase value", "ROAS"] if vm["on"] else []),
        rows,
    )
    return f"{header}\n\n{intro}\n\n{table}\n"
