"""Detected funnel spec: the single source every section reads for the account's
optimization event, its funnel chain, friendly labels, and currency.

Pure function over account_map so it works on already-cached maps; run.py also
persists the result into account_map["funnel_spec"] on fresh pulls. Sections must
read the DETECTED primary event from here, never hardcode "trial"/"install"/etc.,
so the skill generalizes to purchase / subscribe / install / registration funnels.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from _shared import currency_symbol, currency_offset, get_event_value, purchase_type, get_purchase_value, get_purchases  # noqa: E402

# Cheap-to-expensive known conversion-event hierarchy. Lower index = cheaper/earlier
# in the funnel. Events not listed (custom OTHER events) get no rank and graduation /
# decomposition logic degrades gracefully rather than guessing.
EVENT_RANK = {
    "mobile_app_install": 1, "app_install": 1,
    "complete_registration": 2,
    "start_trial_total": 3, "start_trial": 3,
    "subscribe_total": 4, "subscribe": 4,
    "omni_purchase": 5, "purchase": 5, "offsite_conversion.fb_pixel_purchase": 5,
    "app_custom_event.fb_mobile_purchase": 5, "onsite_web_purchase": 5, "onsite_web_app_purchase": 5,
}

# Friendly singular noun per event, for human-readable labels in output.
EVENT_LABEL = {
    "mobile_app_install": "install", "app_install": "install",
    "complete_registration": "registration",
    "start_trial_total": "trial", "start_trial": "trial",
    "subscribe_total": "subscription", "subscribe": "subscription",
    "omni_purchase": "purchase", "purchase": "purchase",
    "offsite_conversion.fb_pixel_purchase": "purchase",
    "app_custom_event.fb_mobile_purchase": "purchase", "onsite_web_purchase": "purchase",
    "onsite_web_app_purchase": "purchase",
}

INSTALL_EVENTS = ["mobile_app_install", "app_install"]
TRIAL_EVENTS = ["start_trial_total", "start_trial"]
SUB_EVENTS = ["subscribe_total", "subscribe"]


def event_label(event: str | None) -> str:
    """Friendly singular noun for an event name (falls back to the raw name / 'conversion')."""
    return EVENT_LABEL.get(event or "", event or "conversion")


def event_rank(event: str | None) -> int:
    return EVENT_RANK.get(event or "", 0)


def funnel_spec(account_map: dict) -> dict:
    """Compute the funnel spec from account_map. Cheap, pure, no I/O."""
    objectives = account_map.get("objectives") or []
    currency = account_map.get("account_meta", {}).get("currency") or "USD"

    # Primary = top-spend track with a known primary event (objectives are spend-sorted).
    primary_event, primary_array, primary_track = None, None, "(none)"
    for o in objectives:
        if o.get("primary_event"):
            primary_event = o["primary_event"]
            primary_array = o.get("primary_event_array")
            primary_track = o.get("track_id", "(none)")
            break

    # Distinct known conversion events present across tracks, ordered cheapest-first.
    conv, seen = [], set()
    for o in sorted(objectives, key=lambda x: event_rank(x.get("primary_event")) or 99):
        pe = o.get("primary_event")
        if pe and pe not in seen and event_rank(pe):
            conv.append({"event": pe, "array": o.get("primary_event_array"), "rank": event_rank(pe), "label": event_label(pe)})
            seen.add(pe)

    # Does this account have app installs at all? (web/purchase accounts may not.)
    has_installs = False
    for r in account_map.get("data", {}).get("insights_lifetime_monthly") or []:
        if any(get_event_value(r, e) > 0 for e in INSTALL_EVENTS):
            has_installs = True
            break

    return {
        "primary_event": primary_event,
        "primary_event_array": primary_array,
        "primary_track_id": primary_track,
        "primary_label": event_label(primary_event),
        "primary_rank": event_rank(primary_event),
        "conversion_events": conv,
        "has_installs": has_installs,
        "currency": currency,
        "currency_symbol": currency_symbol(currency),
        "currency_offset": currency_offset(currency),
    }


def get_funnel_spec(account_map: dict) -> dict:
    """Persisted spec if present (fresh pulls), else compute it (cached maps)."""
    return account_map.get("funnel_spec") or funnel_spec(account_map)


def value_mode(account_map: dict) -> dict:
    """Enable descriptive ROAS for material or repeated, paired purchase value.

    The spend ratio screens isolated small signals. Repeated value with matching
    purchases can still be valid when reported ROAS is below that threshold.
    Neither rule establishes reporting completeness.
    """
    monthly = sorted((account_map.get("data") or {}).get("insights_lifetime_monthly") or [],
                     key=lambda r: r.get("month") or r.get("date_start") or "")
    recent = [r for r in monthly if float(r.get("spend") or 0) > 0][-6:]
    ptype = purchase_type(recent)
    spend = sum(float(r.get("spend") or 0) for r in recent)
    positive = [(r, get_purchase_value(r, ptype)) for r in recent]
    value = sum(v for r, v in positive)
    months_with_value = sum(v > 0 for r, v in positive)
    paired_months = sum(v > 0 and get_purchases(r, ptype) > 0 for r, v in positive)
    on = bool(ptype and spend and (value >= 0.10 * spend or paired_months >= 2))
    return {"on": on, "purchase_type": ptype, "spend": spend, "value": value,
            "months": len(recent), "months_with_value": months_with_value}
