"""Per-objective trailing 12-month MoM tables.

Granularity: aggregates `insights_per_objective_monthly` (which is per-CAMPAIGN per-month
rows tagged with the campaign's objective) up to the OBJECTIVE level, not the full
optimization-track granularity. Per-track-granularity MoM is a Phase 3 enhancement
because it requires per-ADSET monthly data, which is heavier than what Phase 1 pulls.

Each table: trailing 12 months × {Spend, Δ%, Primary Events, Δ%, CPA, Δ%}.
"""
import logging
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from _shared import get_event_value, months_back_from, purchase_value_entry  # noqa: E402
from sections._funnel import value_mode  # noqa: E402
from sections._helpers import md_table, fmt_money, fmt_int, fmt_pct_delta, DASH  # noqa: E402

logger = logging.getLogger("account-audit.mom")


def _trailing_12_months(today: date) -> list[str]:
    """Return the twelve completed calendar months."""
    return [months_back_from(today, i).isoformat() for i in range(12, 0, -1)]

def _aggregate_to_objective_month(rows: list[dict], ptype: str | None = None) -> dict[tuple[str, str], dict]:
    """Roll up campaign-month rows to (objective, month) totals."""
    out: dict[tuple[str, str], dict] = defaultdict(lambda: {
        "spend": 0.0, "events": defaultdict(float),
        "value": 0.0, "value_types": set(), "missing_value_spend": 0.0,
    })
    for r in rows:
        obj = r.get("objective") or "UNKNOWN"
        month = (r.get("month") or r.get("date_start") or "")[:7]
        if not month:
            continue
        key = (obj, f"{month}-01")
        cell = out[key]
        try:
            spend = float(r.get("spend") or 0)
        except (TypeError, ValueError):
            spend = 0.0
        cell["spend"] += spend
        event_names = {a["action_type"] for array in ("actions", "conversions")
                       for a in r.get(array) or [] if a.get("action_type")}
        for event in event_names:
            out[key]["events"][event] += get_event_value(r, event)
        kind, value = purchase_value_entry(r, ptype)
        if value is not None:
            cell["value"] += value
            cell["value_types"].add(kind)
        elif spend > 0:
            cell["missing_value_spend"] += spend
    return out


# Legacy objective codes returned by the insights API can differ from the modern
# objective codes on campaign meta. Translate before track lookup. Common pairs:
LEGACY_TO_MODERN_OBJECTIVE = {
    "APP_INSTALLS": "OUTCOME_APP_PROMOTION",
    "CONVERSIONS": "OUTCOME_SALES",
    "PRODUCT_CATALOG_SALES": "OUTCOME_SALES",
    "LINK_CLICKS": "OUTCOME_TRAFFIC",
}


def _primary_for_objective(account_map: dict, objective: str, monthly_rows_for_obj: list[dict]) -> str | None:
    """Return the primary event for the dominant track within an objective.

    Strategy:
    1. Direct match against account_map.objectives (modern codes).
    2. Translate legacy objective code (e.g. APP_INSTALLS -> OUTCOME_APP_PROMOTION) and retry.
    3. Data-driven fallback: pick the most-volume conversion event present across the rows.
    """
    candidates = [o for o in account_map.get("objectives", [])
                  if o.get("objective") == objective and o.get("primary_event")]
    if not candidates:
        modern = LEGACY_TO_MODERN_OBJECTIVE.get(objective)
        if modern:
            candidates = [o for o in account_map.get("objectives", [])
                          if o.get("objective") == modern and o.get("primary_event")]
    if candidates:
        top = max(candidates, key=lambda x: x.get("total_spend_30d", 0))
        return top.get("primary_event")

    # Data-driven fallback: scan rows, find the conversion event with the most aggregate volume.
    from collections import Counter
    conv_totals: Counter = Counter()
    action_totals: Counter = Counter()
    for r in monthly_rows_for_obj:
        for c in r.get("conversions") or []:
            try:
                conv_totals[c["action_type"]] += float(c.get("value", 0))
            except (TypeError, ValueError, KeyError):
                continue
        for a in r.get("actions") or []:
            try:
                action_totals[a["action_type"]] += float(a.get("value", 0))
            except (TypeError, ValueError, KeyError):
                continue
    if conv_totals:
        top_event, _ = conv_totals.most_common(1)[0]
        return top_event
    if action_totals:
        # Bias toward "real" conversion-ish events (start_trial, complete_registration, install).
        # Filter out noisy view/click events.
        bias_events = [
            "mobile_app_install", "complete_registration", "start_trial",
            "subscribe", "purchase", "add_to_cart",
        ]
        for ev in bias_events:
            if ev in action_totals and action_totals[ev] > 0:
                return ev
    return None


def render(account_map: dict) -> str:
    rows = account_map.get("data", {}).get("insights_per_objective_monthly") or []
    currency = account_map.get("account_meta", {}).get("currency") or "USD"
    audit_date = account_map.get("audit_date")
    if audit_date:
        today = date.fromisoformat(audit_date)
    else:
        today = date.today()

    header = "## Per-objective trailing 12-month MoM"
    if not rows:
        return f"{header}\n\nMonthly per-objective data unavailable.\n"

    note = (
        "*Granularity note*: aggregated at **objective level**, not the full "
        "`(objective × optimization_goal × custom_event_type)` track granularity. "
        "Track-level MoM is a Phase 3 enhancement.\n"
    )

    vm = value_mode(account_map)
    show_value = vm["on"]
    by_om = _aggregate_to_objective_month(rows, vm["purchase_type"] if show_value else None)
    objectives_present = sorted({k[0] for k in by_om.keys()})
    months = _trailing_12_months(today)

    sections = [header, "", note]
    if show_value:
        sections.append("Partial purchase-value totals exclude rows with no value field. ROAS requires reported "
                        "value on all rows with spend. ROAS changes compare months using the same single purchase type.")
    # Pre-group rows by objective for the data-driven fallback
    rows_by_obj: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        rows_by_obj[r.get("objective") or "UNKNOWN"].append(r)

    for obj in objectives_present:
        primary_event = _primary_for_objective(account_map, obj, rows_by_obj.get(obj, []))
        sections.append(f"\n### {obj}")
        if primary_event:
            sections.append(f"Primary event: `{primary_event}`\n")
        else:
            sections.append("Primary event: (unknown for this objective)\n")

        table_rows = []
        prev_spend, prev_events, prev_cpa, prev_roas, prev_value_types = None, None, None, None, set()
        for m in months:
            d = by_om.get((obj, m))
            if not d:
                table_rows.append([m[:7], DASH, DASH, DASH, DASH, DASH, DASH] + ([DASH, DASH, DASH] if show_value else []))
                prev_spend, prev_events, prev_cpa, prev_roas, prev_value_types = None, None, None, None, set()
                continue
            spend = d["spend"]
            events = d["events"].get(primary_event, 0) if primary_event else None
            cpa = spend / events if events else None
            table_rows.append([
                m[:7],
                fmt_money(spend, currency),
                fmt_pct_delta(prev_spend, spend),
                fmt_int(events) if events else DASH,
                fmt_pct_delta(prev_events, events),
                fmt_money(cpa, currency) if cpa else DASH,
                fmt_pct_delta(prev_cpa, cpa) if (prev_cpa is not None and cpa is not None) else DASH,
            ])
            if show_value:
                value_types = d["value_types"]
                partial = d["missing_value_spend"] > 0
                value = d["value"] if value_types else None
                roas = value / spend if value is not None and spend and not partial else None
                table_rows[-1] += [
                    fmt_money(value, currency) + (" (partial)" if partial else "") if value is not None else DASH,
                    f"{roas:.2f}" if roas is not None else DASH,
                    fmt_pct_delta(prev_roas, roas) if len(value_types) == 1 and value_types == prev_value_types else DASH,
                ]
                prev_roas, prev_value_types = roas, value_types
            prev_spend, prev_events, prev_cpa = spend, events, cpa
        sections.append(md_table(
            ["Month", "Spend", "Δ Spend", "Primary events", "Δ Events", "CPA", "Δ CPA"]
            + (["Purchase value", "ROAS", "Δ ROAS"] if show_value else []),
            table_rows,
        ))
    return "\n".join(sections) + "\n"
