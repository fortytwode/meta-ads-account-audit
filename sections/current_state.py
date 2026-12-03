"""Per-track current state, Active vs 30d cumulative.

Active = adsets currently delivering (effective_status==ACTIVE).
30d cumulative = the numbers already in account_map['objectives'] (computed in Phase 1).

Active *spend* requires per-adset 30d insights filtered to ACTIVE adsets, that
join is implemented in Phase 3, so for now we show the count of currently-active
adsets per track but mark active spend as "n/a (Phase 3)".
"""
from collections import defaultdict
from sections._helpers import md_table, fmt_money, fmt_int, DASH
from sections._funnel import value_mode


def render(account_map: dict) -> str:
    objectives = account_map.get("objectives") or []
    adsets_meta = account_map.get("data", {}).get("adsets_meta") or []
    campaigns_meta = account_map.get("data", {}).get("campaigns_meta") or []
    currency = account_map.get("account_meta", {}).get("currency") or "USD"

    # Build adset -> track key map (same logic as auto_detect.detect_objectives)
    camp_obj = {c["id"]: c.get("objective", "UNKNOWN") for c in campaigns_meta}
    track_active_adsets: dict[tuple, set] = defaultdict(set)
    track_active_camps: dict[tuple, set] = defaultdict(set)
    for a in adsets_meta:
        if a.get("effective_status") != "ACTIVE":
            continue
        og = a.get("optimization_goal") or "UNKNOWN"
        po = a.get("promoted_object") or {}
        custom_event = po.get("custom_event_type") if isinstance(po, dict) else None
        cid = a.get("campaign_id")
        obj = camp_obj.get(cid, "UNKNOWN")
        key = (obj, og, custom_event)
        track_active_adsets[key].add(a["id"])
        if cid:
            track_active_camps[key].add(cid)

    header = "## Per-track current state"
    intro = (
        "Each optimization track (a unique `objective × optimization_goal × custom_event_type`) "
        "is shown side-by-side with two columns: **Active** = adsets currently delivering "
        "(effective_status=ACTIVE). **30d cumulative** = total spend and primary events over "
        "the trailing 30-day window, including paused adsets that ran during the window. "
        "Active spend column is computed in Phase 3 (requires per-adset 30d filter)."
    )
    if not objectives:
        return f"{header}\n\n{intro}\n\nNo optimization tracks detected.\n"

    show_value = value_mode(account_map)["on"]
    rows = []
    for o in objectives:
        key = (o["objective"], o["optimization_goal"], o.get("custom_event_type"))
        n_active_adsets = len(track_active_adsets.get(key, set()))
        n_active_camps = len(track_active_camps.get(key, set()))
        primary_event = o.get("primary_event") or "(unknown)"
        rows.append([
            o["track_id"],
            primary_event,
            f"{n_active_adsets} adsets / {n_active_camps} camps",
            "n/a (Phase 3)",
            f"{o.get('active_adsets_30d', 0)} adsets / {o.get('active_campaigns_30d', 0)} camps",
            fmt_money(o.get("total_spend_30d"), currency),
            fmt_int(o.get("primary_event_count_30d") or 0),
            fmt_money(o.get("blended_cpa_30d"), currency) if o.get("blended_cpa_30d") else DASH,
        ] + ([fmt_money(o.get("purchase_value_30d"), currency) if o.get("purchase_value_30d") is not None else DASH,
              f"{o['roas_30d']:.2f}" if o.get("roas_30d") is not None else DASH] if show_value else []))

    table = md_table(
        [
            "Track",
            "Primary event",
            "Active (now)",
            "Active spend (30d)",
            "30d delivering",
            "30d spend",
            "30d events",
            "30d CPA",
        ] + (["30d purchase value", "30d ROAS"] if show_value else []),
        rows,
    )
    return f"{header}\n\n{intro}\n\n{table}\n"
