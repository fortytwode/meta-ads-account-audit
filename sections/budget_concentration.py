"""Budget concentration: campaign-level daily-budget distribution + buffer analysis.

Catches fragmentation that velocity-bucket analysis misses. A cell can clear the
events/day floor today but sit *at* the floor with no buffer, one CPT drift away
from sub-noise. This section measures budget headroom per cell and per track.
"""
import statistics
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from _shared import currency_offset  # noqa: E402
from sections._helpers import md_table, fmt_money, DASH  # noqa: E402
from sections._funnel import value_mode  # noqa: E402


def _minor_to_unit(v, offset: int = 100):
    """Convert a Meta budget minor-unit integer to major units using the currency offset.

    offset is 100 for normal currencies, 1 for zero-decimal currencies (JPY, KRW, ...).
    """
    if v is None:
        return None
    try:
        n = int(v)
        return n / offset if n else None
    except (TypeError, ValueError):
        return None


def _per_campaign_effective_budget(camp_meta: dict, adsets_in_camp: list, offset: int = 100) -> float | None:
    """Return the campaign's effective daily budget, or None if not derivable.

    CBO: campaign daily_budget.
    ABO: sum of adset daily_budgets.
    Lifetime budgets: not converted (returned None), they need a window.
    """
    camp_db = _minor_to_unit(camp_meta.get("daily_budget"), offset)
    if camp_db:
        return camp_db
    adset_dbs = [_minor_to_unit(a.get("daily_budget"), offset) for a in adsets_in_camp]
    if adset_dbs and all(b is not None for b in adset_dbs):
        return sum(adset_dbs)
    return None


def render(account_map: dict) -> str:
    campaigns_meta = account_map.get("data", {}).get("campaigns_meta") or []
    adsets_meta = account_map.get("data", {}).get("adsets_meta") or []
    objectives = account_map.get("objectives") or []
    velocity = account_map.get("velocity_threshold") or {}
    currency = account_map.get("account_meta", {}).get("currency") or "USD"
    offset = currency_offset(currency)

    floor_events_per_day = velocity.get("events_per_day_floor", 0.5)
    target_events_per_day = velocity.get("meaningful_scope_target", 3.0)

    header = "## Budget concentration (per-campaign / per-cell headroom)"

    active_camps = [c for c in campaigns_meta if c.get("effective_status") == "ACTIVE"]
    if not active_camps:
        return f"{header}\n\nNo active campaigns. Section not applicable.\n"

    # Active adsets grouped by campaign
    active_camp_ids = {c["id"] for c in active_camps}
    adsets_by_camp = defaultdict(list)
    for a in adsets_meta:
        if a.get("effective_status") != "ACTIVE":
            continue
        cid = a.get("campaign_id")
        if cid in active_camp_ids:
            adsets_by_camp[cid].append(a)

    # Per-campaign budgets
    camp_budgets: list[tuple[dict, float, int]] = []  # (camp_meta, daily_budget, n_active_adsets)
    no_budget = []
    for c in active_camps:
        adsets = adsets_by_camp.get(c["id"], [])
        b = _per_campaign_effective_budget(c, adsets, offset)
        if b is not None:
            camp_budgets.append((c, b, len(adsets)))
        else:
            no_budget.append(c)

    if not camp_budgets:
        return f"{header}\n\nNo daily-budget data on active campaigns. (Lifetime-budget accounts not yet supported.)\n"

    budgets = [b for _, b, _ in camp_budgets]
    n_active = len(budgets)
    median_b = statistics.median(budgets)
    p25_b = sorted(budgets)[len(budgets) // 4] if len(budgets) >= 4 else min(budgets)
    p75_b = sorted(budgets)[len(budgets) * 3 // 4] if len(budgets) >= 4 else max(budgets)
    max_b = max(budgets)
    total_daily = sum(budgets)

    # 1-adset CBO majority detection
    one_adset_cbo = sum(
        1 for c, _b, n in camp_budgets
        if n == 1 and _minor_to_unit(c.get("daily_budget"), offset)
    )
    cbo_majority = one_adset_cbo / n_active if n_active else 0

    # Determine "meaningful-scope floor" in budget terms using account-median CPA
    median_cpa = velocity.get("median_cpa")
    if median_cpa and target_events_per_day:
        floor_budget = float(median_cpa) * target_events_per_day  # daily budget producing target events/day at median CPA
    else:
        floor_budget = None
    planned_target_tier = floor_budget * 1.5 if floor_budget else None  # generous "comfortable buffer" tier

    # Counts at tier
    if floor_budget:
        below_floor = sum(1 for b in budgets if b < floor_budget)
        below_2x = sum(1 for b in budgets if b < 2 * floor_budget)
        at_or_above_2x = sum(1 for b in budgets if b >= 2 * floor_budget)
    else:
        below_floor = below_2x = at_or_above_2x = None

    summary_rows = [
        ["Active campaigns", str(len(active_camps))],
        ["Campaigns with comparable daily budgets", str(n_active)],
        ["1-adset CBO majority", f"Yes ({one_adset_cbo} of {n_active}, {cbo_majority*100:.0f}%)" if cbo_majority >= 0.5 else f"No ({one_adset_cbo} of {n_active})"],
        ["Sum of comparable daily budgets", fmt_money(total_daily, currency) + "/day"],
        ["Median per-campaign daily budget", fmt_money(median_b, currency) + "/day"],
        ["P25 / P75", f"{fmt_money(p25_b, currency)} / {fmt_money(p75_b, currency)}"],
        ["Max per-campaign daily budget", fmt_money(max_b, currency) + "/day"],
    ]
    if floor_budget:
        summary_rows.extend([
            [
                f"Meaningful-scope floor (median CPA × {target_events_per_day:g})",
                fmt_money(floor_budget, currency) + "/day",
            ],
            [
                f"Campaigns BELOW the floor",
                f"{below_floor} of {n_active}" + (f" ({below_floor/n_active*100:.0f}%)" if n_active else ""),
            ],
            [
                f"Campaigns BELOW 2x floor (no buffer)",
                f"{below_2x} of {n_active}" + (f" ({below_2x/n_active*100:.0f}%)" if n_active else ""),
            ],
            [
                f"Campaigns AT OR ABOVE 2x floor (comfortable)",
                f"{at_or_above_2x} of {n_active}" + (f" ({at_or_above_2x/n_active*100:.0f}%)" if n_active else ""),
            ],
        ])
    if no_budget:
        summary_rows.append([
            f"Campaigns with no daily budget (lifetime / inherited)",
            f"{len(no_budget)} of {len(active_camps)}",
        ])

    summary_table = md_table(["Item", "Value"], summary_rows)

    # Per-track table: median budget × CPA → implied events/day
    track_lookup = {(o["objective"], o["optimization_goal"], o.get("custom_event_type")): o for o in objectives}

    # Group budgets by track
    by_track_budgets: dict[tuple, list[float]] = defaultdict(list)
    for c in active_camps:
        adsets = adsets_by_camp.get(c["id"], [])
        for adset in adsets:
            campaign_budget = _minor_to_unit(c.get("daily_budget"), offset)
            if campaign_budget is not None:
                cell_budget = campaign_budget / len(adsets)
            else:
                cell_budget = _minor_to_unit(adset.get("daily_budget"), offset)
            if cell_budget is None:
                continue
            po = adset.get("promoted_object") or {}
            key = (c.get("objective") or "UNKNOWN", adset.get("optimization_goal") or "UNKNOWN",
                   po.get("custom_event_type") if isinstance(po, dict) else None)
            by_track_budgets[key].append(cell_budget)

    show_value = value_mode(account_map)["on"]
    track_rows = []
    for key, bs in sorted(by_track_budgets.items(), key=lambda x: -sum(x[1])):
        track = track_lookup.get(key)
        track_id = ":".join([key[0], key[1], (key[2] or "-")])
        med_track = statistics.median(bs)
        track_cpa = track.get("blended_cpa_30d") if track else None
        if track_cpa:
            implied = med_track / track_cpa
            buffer_label = (
                "comfortable" if implied >= target_events_per_day * 1.5 else
                "at floor" if implied >= target_events_per_day * 0.9 else
                "below floor" if implied >= floor_events_per_day else
                "sub-noise"
            )
            implied_str = f"{implied:.1f}/day"
        else:
            implied_str = "-"
            buffer_label = "primary event unmapped"
        track_rows.append([
            track_id,
            str(len(bs)),
            fmt_money(med_track, currency),
            fmt_money(track_cpa, currency) if track_cpa else DASH,
            implied_str,
            buffer_label,
        ] + ([f"{track['roas_30d']:.2f}" if track and track.get("roas_30d") is not None else DASH] if show_value else []))

    track_table = md_table(
        ["Track", "Budgeted active ad sets", "Median budget per ad set", "Track CPA (30d)", "Implied events/day", "Buffer vs target"]
        + (["Track ROAS (30d)"] if show_value else []),
        track_rows,
    )

    # Headline call
    if floor_budget and below_2x is not None:
        headline = (
            f"**Fragmentation flag**: {below_2x} of {n_active} active campaigns "
            f"sit below 2x the meaningful-scope floor ({fmt_money(floor_budget, currency)}/day at median CPA)."
            if below_2x / n_active >= 0.5
            else
            f"Most active campaigns ({at_or_above_2x} of {n_active}) sit at or above 2x the meaningful-scope floor "
            f"({fmt_money(floor_budget, currency)}/day at median CPA). Reasonable headroom."
        )
    else:
        headline = "Floor-vs-budget comparison unavailable (median CPA missing)."

    return f"{header}\n\n{headline}\n\n{summary_table}\n\n### Per-track buffer analysis\n\nShared campaign budgets are shown as an equal-share estimate per active ad set. Actual allocation can differ.\n\n{track_table}\n"
