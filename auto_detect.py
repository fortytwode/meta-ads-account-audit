"""Auto-detection of account characterization from raw Meta data.

No business logic about "what's good"; only "what's there."
"""
import re
import statistics
from collections import Counter, defaultdict
from typing import Any

from _shared import get_action, get_conversion, get_event_value, currency_symbol, purchase_type, purchase_value_entry, get_purchases


# Conversion event candidates we look for (in priority order per array).
# Subscription apps typically optimize on one of these.
TRIAL_EVENT_NAMES = ["start_trial_total", "start_trial"]
SUB_EVENT_NAMES = ["subscribe_total", "subscribe"]
PURCHASE_EVENT_NAMES = ["omni_purchase", "purchase", "offsite_conversion.fb_pixel_purchase"]
INSTALL_EVENT_NAMES = ["mobile_app_install", "app_install"]
REGISTRATION_EVENT_NAMES = ["complete_registration"]
FIRST_OPEN_EVENT_NAMES = ["omni_activate_app", "app_install"]


# Map (optimization_goal, custom_event_type) -> primary event field on insights row
# These are what Meta is OPTIMIZING ON. They are the canonical "primary event", not whatever has the most volume.
# When custom_event_type is OTHER (or unrecognized), we can't safely guess what event
# is actually firing, Meta lets advertisers define arbitrary custom events. We mark
# primary_event=None for those tracks and let downstream phases ask the team or skip.
PRIMARY_EVENT_BY_OPT: dict[tuple[str, str | None], tuple[str, str]] = {
    ("APP_INSTALLS", None): ("mobile_app_install", "actions"),
    ("OFFSITE_CONVERSIONS", "START_TRIAL"): ("start_trial_total", "conversions"),
    ("OFFSITE_CONVERSIONS", "COMPLETE_REGISTRATION"): ("complete_registration", "actions"),
    ("OFFSITE_CONVERSIONS", "PURCHASE"): ("omni_purchase", "conversions"),
    ("OFFSITE_CONVERSIONS", "SUBSCRIBE"): ("subscribe_total", "conversions"),
    ("OFFSITE_CONVERSIONS", "INITIATED_CHECKOUT"): ("initiate_checkout", "actions"),
    ("VALUE", "PURCHASE"): ("omni_purchase", "conversions"),
    ("LINK_CLICKS", None): ("link_click", "actions"),
    ("LANDING_PAGE_VIEWS", None): ("landing_page_view", "actions"),
    # OTHER and unknown combos: deliberately not mapped. primary_event=None signals "unknown".
}


def _track_id(objective: str, opt_goal: str, custom_event: str | None) -> str:
    """Build a track identifier."""
    parts = [objective or "UNKNOWN", opt_goal or "UNKNOWN"]
    if custom_event:
        parts.append(custom_event)
    return ":".join(parts)


def detect_objectives(
    camp_meta: list,
    per_adset_insights_30d: list,
    adsets_meta: list,
) -> list[dict]:
    """Detect optimization tracks: split each Meta objective by (optimization_goal, custom_event_type).

    The truth about "what Meta is optimizing on" lives in adset.optimization_goal +
    adset.promoted_object.custom_event_type, not in which event has the most volume.
    Spend and primary-event counts are computed from PER-ADSET insights so we don't
    have to split campaign-level spend ambiguously when one campaign mixes tracks.

    Returns one record per (objective, optimization_goal, custom_event_type) track.
    """
    # 1. Map each adset to its track key
    camp_obj = {c["id"]: c.get("objective", "UNKNOWN") for c in camp_meta}
    adset_to_track: dict[str, tuple[str, str, str | None]] = {}
    for a in adsets_meta:
        og = a.get("optimization_goal") or "UNKNOWN"
        po = a.get("promoted_object") or {}
        custom_event = po.get("custom_event_type") if isinstance(po, dict) else None
        cid = a.get("campaign_id")
        obj = camp_obj.get(cid) or "UNKNOWN"
        adset_to_track[a["id"]] = (obj, og, custom_event)

    by_track: dict[tuple[str, str, str | None], dict] = defaultdict(lambda: {
        "spend": 0.0, "primary_event_count": 0.0, "value": 0.0, "purchases": 0.0,
        "campaign_ids": set(), "adset_ids": set(), "reported_value_rows": 0, "missing_value_spend": 0.0,
    })
    ptype = purchase_type(per_adset_insights_30d)

    # 2. Aggregate per-adset insights into tracks
    for r in per_adset_insights_30d:
        adset_id = r.get("adset_id")
        key = adset_to_track.get(adset_id, (camp_obj.get(r.get("campaign_id")) or "UNKNOWN", "UNKNOWN", None))
        b = by_track[key]
        spend = float(r.get("spend", 0) or 0)
        b["spend"] += spend
        if r.get("campaign_id"):
            b["campaign_ids"].add(r["campaign_id"])
        if adset_id:
            b["adset_ids"].add(adset_id)
        primary_event_field, _primary_array = PRIMARY_EVENT_BY_OPT.get((key[1], key[2]), (None, None))
        if primary_event_field:
            # Use get_event_value to look in both arrays, Meta returns the same event
            # in different arrays depending on account type (web vs app).
            b["primary_event_count"] += get_event_value(r, primary_event_field)
        _, value = purchase_value_entry(r, ptype)
        if value is not None:
            b["value"] += value
            b["reported_value_rows"] += 1
        elif spend > 0:
            b["missing_value_spend"] += spend
        b["purchases"] += get_purchases(r, ptype)

    # 3. Build output sorted by spend
    out = []
    for (obj, og, custom_event), b in sorted(by_track.items(), key=lambda x: -x[1]["spend"]):
        primary_event, primary_array = PRIMARY_EVENT_BY_OPT.get((og, custom_event), (None, None))
        cpa = b["spend"] / b["primary_event_count"] if b["primary_event_count"] > 0 else None
        out.append({
            "track_id": _track_id(obj, og, custom_event),
            "objective": obj,
            "optimization_goal": og,
            "custom_event_type": custom_event,
            "primary_event": primary_event,
            "primary_event_array": primary_array,
            "primary_event_count_30d": round(b["primary_event_count"], 1),
            "total_spend_30d": round(b["spend"], 2),
            "active_campaigns_30d": len(b["campaign_ids"]),
            "active_adsets_30d": len(b["adset_ids"]),
            "blended_cpa_30d": round(cpa, 2) if cpa else None,
            "purchase_value_30d": round(b["value"], 2) if b["reported_value_rows"] else None,
            "missing_purchase_value_spend_30d": round(b["missing_value_spend"], 2),
            "purchases_30d": round(b["purchases"], 1),
            "roas_30d": round(b["value"] / b["spend"], 2) if b["spend"] and b["reported_value_rows"] and not b["missing_value_spend"] else None,
        })
    return out


# Naming-convention regex candidates.
# Order matters: more specific patterns first so they win over generic ones.
NAMING_PATTERNS: list[tuple[str, str]] = [
    ("ct_week_code", r"\bCT\d{1,2}-\d{2}(?:-\d{2})?\b"),
    ("creative_variant_code", r"\bP\d{3,5}\b"),
    ("iteration_version", r"\bV\d+\b"),
    ("creative_lifecycle", r"\b(NEW|ITR|WILD)\b"),
    ("format_upper", r"\b(VIDEO|STATIC|CAROUSEL|ANIMATION)\b"),
    ("asset_type", r"\b(UGC|TWEET|GRAPHIC|NONBRANDED|BRANDED|POSTIT)\b"),
    ("date_slash_short", r"\b(\d{1,2}/\d{1,2}(?:/\d{2,4})?)\b"),  # 04/13 or 4/13/26
    ("date_dash", r"\b(\d{4}-\d{2}-\d{2})\b"),
    ("date_dot", r"\b(\d{4}\.\d{2}\.\d{2})\b"),
    ("date_month_word", r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s*\d{1,2}\b"),
    ("country_code", r"\b(US|USA|CAN|CA|UK|GB|AU|IN|DE|FR|ES|IT|MX|BR)\b"),
    ("platform", r"\b(iOS|Android|Web|web|ios|android)\b"),
    ("format_ugc_aigc", r"\b(UGC|AIGC|Static|Video|Animation|Carousel|Lifestyle)\b"),
    ("bid_strategy_short", r"\b(VR|CAP|QT|CC|BC|LC|ABO|CBO|ASC|A\+)\b"),  # value-rules, cost-cap, qualified-trial, cost-cap, bid-cap, lowest-cost
    ("optimization_target", r"\b(Trial|Purchase|Install|Reg|Subscribe|Conversion)\b"),
    ("batch_or_id", r"#\d+\w*"),
    ("creator_first_name", r"\b([A-Z][a-z]{2,12})\b"),  # capitalized first names; noisy, last
]


def _detect_structured_creative_schema(names: list[str]) -> dict | None:
    """Detect long weekly-CT creative schemas (formal delimiter-based nomenclature).

    Some accounts use a formal creative nomenclature shaped like:
    UniqueCode_VariantCode_ConceptIdea_Angle_Keyword_Type_Format_Concept_...
    The parser below recognizes that shape without hardcoding the client name.
    """
    if not names:
        return None
    format_tokens = {"VIDEO", "STATIC", "CAROUSEL", "ANIMATION"}
    asset_tokens = {"UGC", "TWEET", "GRAPHIC", "NONBRANDED", "BRANDED", "POSTIT"}
    lifecycle_tokens = {"NEW", "ITR", "WILD"}
    parsed = []
    for nm in names:
        tokens = [t.strip() for t in re.split(r"_+", nm) if t.strip()]
        upper = [t.upper() for t in tokens]
        if len(tokens) < 7:
            continue
        has_ct = bool(re.match(r"^CT\d{1,2}-\d{2}(?:-\d{2})?$", tokens[0], re.I))
        has_variant = any(re.match(r"^P\d{3,5}$", t, re.I) for t in tokens[:4])
        format_idx = next((i for i, t in enumerate(upper) if t in format_tokens), None)
        if not (has_ct and has_variant and format_idx is not None):
            continue
        lifecycle = None
        if format_idx > 0 and upper[format_idx - 1] in lifecycle_tokens:
            lifecycle = upper[format_idx - 1]
        asset_type = None
        if format_idx + 1 < len(upper) and upper[format_idx + 1] in asset_tokens:
            asset_type = upper[format_idx + 1]
        parsed.append({
            "name": nm,
            "unique_code": tokens[0],
            "variant_code": next((t for t in tokens[:4] if re.match(r"^P\d{3,5}$", t, re.I)), None),
            "creative_lifecycle": lifecycle,
            "format": upper[format_idx],
            "asset_type": asset_type,
        })

    match_rate = len(parsed) / len(names)
    if match_rate < 0.30:
        return None
    field_rates = {
        "ct_week_code": round(sum(1 for p in parsed if p.get("unique_code")) / len(names), 2),
        "creative_variant_code": round(sum(1 for p in parsed if p.get("variant_code")) / len(names), 2),
        "creative_lifecycle": round(sum(1 for p in parsed if p.get("creative_lifecycle")) / len(names), 2),
        "format": round(sum(1 for p in parsed if p.get("format")) / len(names), 2),
        "asset_type": round(sum(1 for p in parsed if p.get("asset_type")) / len(names), 2),
    }
    return {
        "schema": "weekly_ct_long_creative_nomenclature",
        "schema_source": "detected from delimiter-separated test code, variant code, lifecycle, format, and asset-type tokens",
        "match_rate": round(match_rate, 2),
        "fields": {k: v for k, v in field_rates.items() if v >= 0.10},
        "examples": parsed[:5],
    }


def detect_naming_convention(ad_or_camp_names: list[str], min_confidence: float = 0.6) -> dict:
    """Try to fit known regex patterns to the names. Return confidence + per-field match rates."""
    if not ad_or_camp_names:
        return {"confidence": "low", "match_rate": 0.0, "fields": {}, "examples": [], "unmatched_examples": []}

    field_matches: dict[str, int] = {name: 0 for name, _ in NAMING_PATTERNS}
    per_name_field_count: list[int] = []  # how many fields matched per name

    for nm in ad_or_camp_names:
        count = 0
        for field_name, pat in NAMING_PATTERNS:
            if re.search(pat, nm):
                field_matches[field_name] += 1
                count += 1
        per_name_field_count.append(count)

    total = len(ad_or_camp_names)
    # "Confidence" = fraction of names that match >= 2 fields.
    multi_match = sum(1 for c in per_name_field_count if c >= 2)
    match_rate = multi_match / total
    field_pct = {fn: round(field_matches[fn] / total, 2) for fn in field_matches}
    # Discard fields matching <10% (probably noise).
    fields_used = {fn: pct for fn, pct in field_pct.items() if pct >= 0.10}
    examples = []
    for nm in ad_or_camp_names[:5]:
        parsed = {fn: re.search(pat, nm).group(0) for fn, pat in NAMING_PATTERNS if re.search(pat, nm)}
        examples.append({"name": nm, "parsed": parsed})
    unmatched = [nm for nm, c in zip(ad_or_camp_names, per_name_field_count) if c < 2][:10]
    structured_schema = _detect_structured_creative_schema(ad_or_camp_names)
    if structured_schema and structured_schema["match_rate"] >= 0.30:
        confidence = "high" if structured_schema["match_rate"] >= 0.60 else "medium"
        match_rate = structured_schema["match_rate"]
        fields_used.update(structured_schema["fields"])
        examples = structured_schema["examples"]
        unmatched = []
        for nm in ad_or_camp_names:
            tokens = [t.strip() for t in re.split(r"_+", nm) if t.strip()]
            upper = [t.upper() for t in tokens]
            is_structured = (
                len(tokens) >= 7
                and bool(re.match(r"^CT\d{1,2}-\d{2}(?:-\d{2})?$", tokens[0], re.I))
                and any(re.match(r"^P\d{3,5}$", t, re.I) for t in tokens[:4])
                and any(t in {"VIDEO", "STATIC", "CAROUSEL", "ANIMATION"} for t in upper)
            )
            if not is_structured:
                unmatched.append(nm)
            if len(unmatched) >= 10:
                break
    else:
        confidence = "high" if match_rate >= 0.75 else ("medium" if match_rate >= min_confidence else "low")
    return {
        "confidence": confidence,
        "match_rate": round(match_rate, 2),
        "fields": fields_used,
        "examples": examples,
        "unmatched_examples": unmatched,
        **({"structured_schema": structured_schema} if structured_schema else {}),
    }


# Lifecycle stage tags we look for in campaign names.
LIFECYCLE_KEYWORDS: dict[str, list[str]] = {
    "winning": ["winning"],
    "scale": ["scale"],
    "test": ["test", "testing"],
    "install": ["install"],
    "w2w": ["w2w", "web-to-web", "web to web"],
    "purchase": ["purchase"],
    "trial": ["trial"],
    "qualified_trial": ["qt", "qualified trial", "qualifiedtrial"],
    "appstack": ["appstack"],
}


def detect_lifecycle_stages(camp_meta: list) -> dict[str, list[str]]:
    """Bucket campaign IDs by lifecycle stage keywords found in their names."""
    out: dict[str, list[str]] = defaultdict(list)
    for c in camp_meta:
        name = (c.get("name") or "").lower()
        cid = c.get("id")
        for stage, keywords in LIFECYCLE_KEYWORDS.items():
            for kw in keywords:
                if kw in name:
                    out[stage].append(cid)
                    break
    return dict(out)


def derive_velocity_threshold(per_adset_insights: list, primary_event_name: str, primary_event_array: str,
                              currency: str = "USD") -> dict:
    """Compute a per-account 'meaningful scope' threshold in events/day.

    Heuristic: median active CPA for the primary event, then floor = ~3 events/day at that CPA.
    The threshold is described in spend AND events/day so the human can sanity-check.
    """
    cpas = []
    for a in per_adset_insights:
        spend = float(a.get("spend") or 0)
        if spend <= 0:
            continue
        events = get_event_value(a, primary_event_name) if primary_event_name else 0
        if events > 0:
            cpas.append(spend / events)
    if not cpas:
        return {"events_per_day_floor": 1.0, "median_cpa": None, "rationale": "no per-adset CPA available; default 1/day"}
    median_cpa = statistics.median(cpas)
    # Aim for 3 events/day per active ad set as the meaningful-scope threshold.
    # Velocity threshold = anything below this is "sub-noise" candidate.
    events_floor = 0.5  # absolute floor: <0.5 events/day = sub-noise regardless of CPA
    sym = currency_symbol(currency)
    cpa_str = f"{sym}{round(median_cpa, 2)}" if sym else f"{round(median_cpa, 2)} {currency}"
    return {
        "events_per_day_floor": events_floor,
        "meaningful_scope_target": 3.0,
        "median_cpa": round(median_cpa, 2),
        "rationale": f"sub-noise = <{events_floor} events/day; meaningful scope = >=3 events/day; median active CPA {cpa_str}",
    }


def derive_window(today: str, account_created_time: str | None, max_months: int = 24) -> dict:
    """Decide how far back to look for lifetime view."""
    from datetime import datetime
    today_d = datetime.strptime(today, "%Y-%m-%d").date()
    if account_created_time:
        try:
            created = datetime.strptime(account_created_time[:10], "%Y-%m-%d").date()
        except ValueError:
            created = None
    else:
        created = None
    if created:
        # months between
        months = (today_d.year - created.year) * 12 + (today_d.month - created.month)
        actual = min(months, max_months)
    else:
        actual = max_months
    return {"lifetime_months": max(actual, 1), "max_months_capped": max_months, "account_created": account_created_time}
