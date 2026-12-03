"""Historical deep-dive, per-anomaly per-campaign breakdown.

For each anomaly in the lifetime view, drill into that month's spend at the
campaign level. Ranks by |magnitude_pct|, caps at 3. If the anomaly is older
than the 12-month per-campaign-monthly window, emits a note and skips.
"""
import logging
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from _shared import get_action, get_conversion, get_event_value, get_purchase_value, purchase_type  # noqa: E402
from sections._funnel import value_mode  # noqa: E402
from sections._helpers import md_table, fmt_money, fmt_int, fmt_pct, DASH  # noqa: E402

logger = logging.getLogger("account-audit.deep_dive")

MAX_DEEP_DIVES = 3
TOP_CAMPAIGNS_PER_DIVE = 10


def _candidate_event_for_objective(objective: str, account_map: dict) -> tuple[str | None, str | None]:
    """Borrow the dominant primary-event mapping from the objective layer."""
    candidates = [o for o in account_map.get("objectives", [])
                  if o.get("objective") == objective and o.get("primary_event")]
    if not candidates:
        from sections.mom import LEGACY_TO_MODERN_OBJECTIVE
        modern = LEGACY_TO_MODERN_OBJECTIVE.get(objective)
        if modern:
            candidates = [o for o in account_map.get("objectives", [])
                          if o.get("objective") == modern and o.get("primary_event")]
    if not candidates:
        return None, None
    top = max(candidates, key=lambda x: x.get("total_spend_30d", 0))
    return top.get("primary_event"), top.get("primary_event_array")


def render(account_map: dict) -> str:
    anomalies = account_map.get("anomalies") or []
    rows = account_map.get("data", {}).get("insights_per_objective_monthly") or []
    currency = account_map.get("account_meta", {}).get("currency") or "USD"

    header = "## Historical anomaly deep-dives"
    if not anomalies:
        return f"{header}\n\nNo anomalies detected. Nothing to deep-dive.\n"

    # Window of available per-campaign data: from the earliest month present in rows
    months_in_data = {(r.get("month") or "")[:7] for r in rows if r.get("month")}
    if months_in_data:
        earliest = min(months_in_data)
        latest = max(months_in_data)
        window_str = f"available range: {earliest} → {latest}"
    else:
        earliest = None
        window_str = "no per-campaign monthly data"

    n_total = len({(a.get("start_month"), a.get("metric")) for a in anomalies})
    shown = min(MAX_DEEP_DIVES, n_total)
    more = f" ({n_total - shown} more in the Regime shifts table above)" if n_total > shown else ""
    intro = (
        f"Top {shown} of {n_total} detected regime shifts (ranked by |magnitude|) get a per-campaign "
        f"breakdown for the anomaly month{more}. Per-campaign data {window_str}."
    )

    # Pick top N anomalies by absolute magnitude. De-dup by (start_month, metric).
    seen = set()
    ranked = []
    for a in sorted(anomalies, key=lambda x: -abs(x.get("magnitude_pct") or 0)):
        key = (a.get("start_month"), a.get("metric"))
        if key in seen:
            continue
        seen.add(key)
        ranked.append(a)
        if len(ranked) >= MAX_DEEP_DIVES:
            break

    # Pre-bucket per-campaign rows by month
    by_month: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        m = (r.get("month") or "")[:7]
        if m:
            by_month[m].append(r)

    sections = [header, "", intro]
    show_value = value_mode(account_map)["on"]
    ptype = purchase_type(rows) if show_value else None
    # Months before value reporting started are unknown, not zero.
    first_value_month = min(((r.get("month") or "")[:7] for r in rows if get_purchase_value(r, ptype) > 0),
                            default="9999")
    for i, a in enumerate(ranked, 1):
        start_month_full = a.get("start_month") or ""
        m = start_month_full[:7]
        metric = a.get("metric", "?")
        direction = a.get("direction", "?")
        magnitude = a.get("magnitude_pct")
        baseline = a.get("baseline_value")
        anomaly_v = a.get("anomaly_value")
        method = a.get("method", "?")
        title = (
            f"\n### {i}. {metric}: {direction} {fmt_pct(magnitude)} in {m} "
            f"({method})"
        )
        sections.append(title)
        try:
            transition = f"baseline {baseline:,.2f} → anomaly {anomaly_v:,.2f}"
        except (TypeError, ValueError):
            transition = ""
        if transition:
            sections.append(transition + "\n")

        # Within-window check
        if earliest and m < earliest:
            logger.info("anomaly %s out of per-campaign window (earliest=%s); skipping breakdown", m, earliest)
            sections.append(f"_Out of per-campaign-monthly window (older than {earliest}). Breakdown not available._\n")
            continue

        rows_in_month = by_month.get(m, [])
        if not rows_in_month:
            sections.append(f"_No per-campaign rows found for {m}._\n")
            continue

        # Compute spend + primary event per campaign in that month
        per_camp_summary = []
        for r in rows_in_month:
            cn = r.get("campaign_name") or r.get("campaign_id") or "?"
            obj = r.get("objective") or "?"
            spend = float(r.get("spend") or 0)
            pe, pa = _candidate_event_for_objective(obj, account_map)
            pe_count = get_event_value(r, pe) if pe else 0
            cpa = spend / pe_count if pe_count > 0 else None
            per_camp_summary.append({
                "name": cn, "objective": obj, "spend": spend,
                "primary_event": pe, "primary_event_count": pe_count, "cpa": cpa,
                "value": get_purchase_value(r, ptype),
            })
        per_camp_summary.sort(key=lambda x: -x["spend"])
        top_n = per_camp_summary[:TOP_CAMPAIGNS_PER_DIVE]
        rest_count = len(per_camp_summary) - len(top_n)
        rest_spend = sum(c["spend"] for c in per_camp_summary[len(top_n):])

        table_rows = []
        for c in top_n:
            primary_label = c["primary_event"] or "(unknown)"
            table_rows.append([
                c["name"][:60],
                c["objective"],
                fmt_money(c["spend"], currency),
                fmt_int(c["primary_event_count"]) if c["primary_event_count"] else DASH,
                fmt_money(c["cpa"], currency) if c["cpa"] else DASH,
            ] + ([fmt_money(c["value"], currency), f"{c['value'] / c['spend']:.2f}" if c["spend"] else DASH]
                 if show_value and ptype and m >= first_value_month else [DASH, DASH] if show_value else []))
        if rest_count > 0:
            table_rows.append([
                f"_… plus {rest_count} more campaigns_",
                "",
                fmt_money(rest_spend, currency),
                DASH, DASH,
            ] + ([DASH, DASH] if show_value else []))

        table = md_table(
            ["Campaign", "Objective", "Spend", "Primary events", "CPA"] + (["Purchase value", "ROAS"] if show_value else []),
            table_rows,
        )
        sections.append(table)

    return "\n".join(sections) + "\n"
