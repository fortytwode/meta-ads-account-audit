"""Sub-noise inventory, currently-active ad sets below the velocity threshold.

Each row gets an auto-label from regex over the parent campaign name. Top 25 by
30d spend; overflow noted.
"""
from datetime import date, timedelta
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from _shared import get_event_value, purchase_value_entry  # noqa: E402
from sections._funnel import value_mode  # noqa: E402
from sections._helpers import md_table, fmt_money, fmt_int, DASH  # noqa: E402

MAX_ROWS = 25

# Auto-label rules: ordered, first match wins. Pattern matched case-insensitive against
# the parent campaign name.
# Generic, account-agnostic lifecycle keywords only. Do NOT add account-specific
# vocabulary (e.g. a vertical's audience terms) here: it does not generalize and
# mislabels other accounts. Non-matches fall through to "(unlabeled, investigate)".
LABEL_RULES: list[tuple[re.Pattern, str]] = [
    (re.compile(r"\binstall\b", re.I), "install-opt cheap test"),
    (re.compile(r"\b(winning|crea\b)", re.I), "older winning-creatives wave"),
    (re.compile(r"\bpurchase\b", re.I), "purchase-opt experiment"),
    (re.compile(r"\bw2w\b", re.I), "web-to-web sales experiment"),
    (re.compile(r"\b(test|testing)\b", re.I), "explicit test campaign"),
    (re.compile(r"\b(qt|qualified)\b", re.I), "qualified-trial experiment"),
    (re.compile(r"\b(prospect|prospecting)\b", re.I), "prospecting"),
    (re.compile(r"\b(retarget|retargeting|rt|remarketing)\b", re.I), "retargeting"),
]


def _auto_label(campaign_name: str) -> str:
    for pat, label in LABEL_RULES:
        if pat.search(campaign_name or ""):
            return label
    return "(unlabeled, investigate)"


def render(account_map: dict) -> str:
    adsets_meta = account_map.get("data", {}).get("adsets_meta") or []
    insights_30d = account_map.get("data", {}).get("insights_per_adset_30d") or []
    campaigns_meta = account_map.get("data", {}).get("campaigns_meta") or []
    objectives = account_map.get("objectives") or []
    velocity = account_map.get("velocity_threshold") or {}
    currency = account_map.get("account_meta", {}).get("currency") or "USD"

    header = "## Sub-noise inventory"
    if not adsets_meta or not insights_30d:
        return f"{header}\n\nInsufficient data (no adsets meta or 30d insights).\n"

    floor = velocity.get("events_per_day_floor", 0.5)
    target = velocity.get("meaningful_scope_target", 3.0)

    # Map campaign id → campaign meta
    camp_meta_by_id = {c["id"]: c for c in campaigns_meta}

    # Build adset → track lookup so we can pick the right primary event for each adset
    adset_to_primary: dict[str, tuple[str | None, str | None]] = {}
    objective_track_lookup = {(o["objective"], o["optimization_goal"], o.get("custom_event_type")): o
                              for o in objectives}
    for a in adsets_meta:
        og = a.get("optimization_goal") or "UNKNOWN"
        po = a.get("promoted_object") or {}
        custom_event = po.get("custom_event_type") if isinstance(po, dict) else None
        cid = a.get("campaign_id")
        camp = camp_meta_by_id.get(cid, {})
        obj = camp.get("objective", "UNKNOWN")
        track = objective_track_lookup.get((obj, og, custom_event))
        if track:
            adset_to_primary[a["id"]] = (track.get("primary_event"), track.get("primary_event_array"))
        else:
            adset_to_primary[a["id"]] = (None, None)

    # Compute trials/day per active adset
    adset_meta_by_id = {a["id"]: a for a in adsets_meta}
    vm = value_mode(account_map)
    show_value = vm["on"]
    ptype = vm["purchase_type"] if show_value else None
    candidates = []
    unassessed = 0
    for r in insights_30d:
        adset_id = r.get("adset_id")
        meta = adset_meta_by_id.get(adset_id)
        if not meta or meta.get("effective_status") != "ACTIVE":
            continue
        spend = float(r.get("spend") or 0)
        pe, _pa = adset_to_primary.get(adset_id, (None, None))
        if pe is None:
            unassessed += 1
            # Track has unknown primary event (e.g. OTHER custom_event_type).
            # We can't compute events/day for it; skip rather than false-positive.
            continue
        events = get_event_value(r, pe)
        days = 30
        if account_map.get("audit_date") and meta.get("created_time"):
            # Bound exposure by the ad set's age and the actual insight period.
            end = (date.fromisoformat(r["date_stop"][:10]) if r.get("date_stop") else
                   date.fromisoformat(account_map["audit_date"]) - timedelta(days=1))
            since = (date.fromisoformat(r["date_start"][:10]) if r.get("date_start") else
                     end - timedelta(days=29))
            first = max(since, date.fromisoformat(meta["created_time"][:10]))
            days = (end - first).days + 1
        if days <= 0:
            unassessed += 1
            continue
        events_per_day = events / days
        if events_per_day >= floor:
            continue  # not sub-noise
        candidates.append({
            "adset_id": adset_id,
            "adset_name": meta.get("name"),
            "campaign_id": meta.get("campaign_id"),
            "campaign_name": (camp_meta_by_id.get(meta.get("campaign_id"), {}) or {}).get("name", "?"),
            "objective": (camp_meta_by_id.get(meta.get("campaign_id"), {}) or {}).get("objective", "?"),
            "primary_event": pe,
            "spend_30d": spend,
            "events_30d": events,
            "events_per_day": events_per_day,
            "value_30d": purchase_value_entry(r, ptype)[1],
        })

    coverage = (f" {unassessed} active ad-set rows could not be assessed." if unassessed else "")
    if not candidates:
        return f"{header}\n\nNo assessed active ad set fell below {floor} primary events per calendar day.{coverage}\n"

    # Sort by 30d spend, cap to MAX_ROWS
    candidates.sort(key=lambda x: -x["spend_30d"])
    visible = candidates[:MAX_ROWS]
    overflow = len(candidates) - len(visible)
    overflow_spend = sum(c["spend_30d"] for c in candidates[len(visible):])

    median_cpa_str = fmt_money(velocity.get("median_cpa"), currency) if velocity.get("median_cpa") is not None else "?"
    intro = (
        f"{len(candidates)} currently-active ad set(s) below the meaningful-scope floor of "
        f"{floor} events/day (median active CPA {median_cpa_str}; "
        f"target {target}/day). Top {len(visible)} shown below by 30d spend.{coverage} "
        "Velocity uses calendar days in the window since creation, including paused days."
    )

    rows = []
    for c in visible:
        rows.append([
            c["adset_name"][:50] if c["adset_name"] else c["adset_id"],
            c["campaign_name"][:50],
            c["objective"],
            fmt_money(c["spend_30d"], currency),
            fmt_int(c["events_30d"]) if c["events_30d"] else DASH,
            f"{c['events_per_day']:.2f}",
            ] + ([f"{c['value_30d'] / c['spend_30d']:.2f}" if c["spend_30d"] and c["value_30d"] is not None else DASH] if show_value else [])
              + [_auto_label(c["campaign_name"])])
    if overflow > 0:
        rows.append([
            f"_… plus {overflow} more sub-noise ad sets_", "", "",
            fmt_money(overflow_spend, currency),
            DASH, DASH] + ([DASH] if show_value else []) + ["(see raw data)"])

    table = md_table(
        ["Ad set", "Parent campaign", "Objective", "30d spend", "30d events", "Events/day"]
        + (["30d ROAS"] if show_value else []) + ["Auto-label (review)"],
        rows,
    )

    suggestion = (
        "\n*For human review*: mark each row **kill / keep / investigate**. "
        "Items labeled 'install-opt cheap test' may be working as designed if the install→trial "
        "graduation pipeline is intentional. Confirm with team before killing."
    )
    return f"{header}\n\n{intro}\n\n{table}\n{suggestion}\n"
