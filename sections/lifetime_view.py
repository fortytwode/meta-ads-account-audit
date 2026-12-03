"""Account-level lifetime view: monthly spend / primary CPA / funnel ratios.

Reads account_map['data']['insights_lifetime_monthly']. Picks the top-spend track's
primary event as the "primary event" for the CPA column.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from _shared import get_action, get_conversion, get_event_value, get_purchase_value  # noqa: E402
from sections._funnel import value_mode  # noqa: E402
from sections._helpers import md_table, fmt_money, fmt_int, fmt_ratio, DASH  # noqa: E402

INSTALL_EVENT_NAMES = ["mobile_app_install", "app_install"]
FIRST_OPEN_EVENT_NAMES = ["omni_activate_app"]
REGISTRATION_EVENT_NAMES = ["complete_registration"]
TRIAL_EVENT_NAMES = ["start_trial_total", "start_trial"]
SUB_EVENT_NAMES = ["subscribe_total", "subscribe"]


def _first_present(actions_or_conv: list, names: list[str]) -> float:
    """Return the first present value from a list of candidate event names."""
    for n in names:
        # Try both arrays, some events may live in either depending on Meta version.
        v = get_action(actions_or_conv, n)
        if v:
            return v
    return 0.0


def _primary_event_for_top_track(account_map: dict) -> tuple[str | None, str | None, str]:
    """Return (event_name, array, label) for the top-spend track with a known primary event."""
    for o in account_map.get("objectives", []):
        if o.get("primary_event"):
            return o["primary_event"], o["primary_event_array"], o["track_id"]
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
    # Months before value reporting started are unknown, not zero.
    first_value_month = min(
        (r.get("month") or r.get("date_start", "")[:7] for r in monthly
         if get_purchase_value(r, vm["purchase_type"]) > 0), default="9999")
    rows = []
    sorted_monthly = sorted(monthly, key=lambda r: r.get("month") or r.get("date_start", ""))
    for r in sorted_monthly:
        month = r.get("month") or (r.get("date_start", "")[:7])
        spend = float(r.get("spend") or 0)
        actions = r.get("actions", []) or []
        conv = r.get("conversions", []) or []
        installs = _first_present(actions, INSTALL_EVENT_NAMES)
        first_open = _first_present(actions, FIRST_OPEN_EVENT_NAMES)
        regs = _first_present(actions, REGISTRATION_EVENT_NAMES)
        trials = sum(get_conversion(conv, n) for n in TRIAL_EVENT_NAMES if get_conversion(conv, n) > 0)
        if not trials:
            trials = sum(get_action(actions, n) for n in TRIAL_EVENT_NAMES if get_action(actions, n) > 0)
        subs = sum(get_conversion(conv, n) for n in SUB_EVENT_NAMES if get_conversion(conv, n) > 0)
        # Primary CPA
        # Meta reports the same event under actions or conversions depending on the account.
        pe_count = get_event_value(r, primary_event) if primary_event else 0
        primary_cpa = fmt_money(spend / pe_count, currency) if pe_count > 0 else DASH

        rows.append([
            month,
            fmt_money(spend, currency),
            fmt_int(installs) if installs else DASH,
            fmt_int(first_open) if first_open else DASH,
            fmt_int(regs) if regs else DASH,
            fmt_int(trials) if trials else DASH,
            fmt_int(subs) if subs else DASH,
            primary_cpa,
            fmt_ratio(first_open, installs) if installs > 0 else DASH,
            fmt_ratio(regs, first_open) if first_open > 0 else DASH,
            fmt_ratio(trials, regs) if regs > 0 else DASH,
            fmt_ratio(subs, trials) if trials > 0 else DASH,
        ] + ([fmt_money(get_purchase_value(r, vm["purchase_type"]), currency),
              f"{get_purchase_value(r, vm['purchase_type']) / spend:.2f}" if spend else DASH]
             if vm["on"] and month >= first_value_month else [DASH, DASH] if vm["on"] else []))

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
