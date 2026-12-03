"""Entry point for the account-structure-audit skill.

Phase 1: pulls all data, runs auto-detection + anomaly detection,
writes account_map_<client>_<date>.json.
assemble.py turns the saved map into a Markdown audit.
"""
import json
import logging
import sys
from datetime import date
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

# Make this dir importable when run as script
sys.path.insert(0, str(Path(__file__).parent))

from _artifacts import atomic_artifact_writer, validate_label  # noqa: E402
from _shared import load_credentials, months_back_from, scrub  # noqa: E402
import pull_data  # noqa: E402
import auto_detect  # noqa: E402
import anomaly_detector  # noqa: E402
import creative_summary  # noqa: E402

logger = logging.getLogger("account-audit")

OUTPUT_DIR = Path(__file__).parent / "output"


# Meta rejects a start date older than 37 months to the day. Because this audit
# pulls completed calendar months from month-start boundaries, 36 months is the
# maximum safe completed-month window.
META_INSIGHTS_MONTH_CAP = 36


def _lifetime_month_window(account_meta: dict, fallback: int = 24, *, today: date | None = None) -> tuple[int, int]:
    """Return (months_to_pull, account_age_months) for monthly account insights."""
    created_time = account_meta.get("created_time")
    if not created_time:
        months = fallback
        return min(months, META_INSIGHTS_MONTH_CAP), months
    try:
        created = datetime.strptime(created_time[:10], "%Y-%m-%d").date()
    except ValueError:
        months = fallback
        return min(months, META_INSIGHTS_MONTH_CAP), months
    today = today or date.today()
    months = (today.year - created.year) * 12 + (today.month - created.month)
    account_age_months = max(months, 1)
    return min(account_age_months, META_INSIGHTS_MONTH_CAP), account_age_months


def run_phase_1(client_id: str) -> Path:
    """Pull all data, auto-detect, run anomaly detection, write Account Map JSON."""
    validate_label(client_id)
    token, ad_account_id = load_credentials(client_id)
    logger.info("Resolved ad_account_id=%s", ad_account_id)

    # === Pulls ===
    logger.info("[1/12] account meta")
    account_meta = pull_data.pull_account_meta(ad_account_id, token)
    timezone = account_meta.get("timezone_name")
    try:
        today = datetime.now(ZoneInfo(timezone or "UTC")).date()
    except ZoneInfoNotFoundError:
        raise ValueError(f"Unknown Meta account time zone: {timezone}") from None
    if not timezone:
        logger.warning("Account time zone unavailable; using UTC for reporting periods")
    audit_date = today.isoformat()
    logger.info("Starting audit for %s (account date=%s)", client_id, audit_date)
    lifetime_months, account_age_months = _lifetime_month_window(account_meta, today=today)
    if account_age_months > lifetime_months:
        logger.info(
            "[2/12] lifetime monthly account insights (%dmo, Meta API max; account age %dmo)",
            lifetime_months,
            account_age_months,
        )
    else:
        logger.info("[2/12] lifetime monthly account insights (%dmo, account age)", lifetime_months)
    insights_lifetime_monthly = pull_data.pull_lifetime_monthly_account(
        ad_account_id,
        token,
        months=lifetime_months,
        today=today,
    )
    logger.info("  -> %d monthly rows", len(insights_lifetime_monthly))
    logger.info("[3/12] per-objective monthly insights (12mo)")
    insights_per_objective_monthly = pull_data.pull_per_objective_monthly(ad_account_id, token, months=12, today=today)
    logger.info("  -> %d campaign-month rows", len(insights_per_objective_monthly))
    logger.info("[4/12] campaigns meta")
    campaigns_meta = pull_data.pull_campaigns_meta(ad_account_id, token)
    logger.info("  -> %d campaigns", len(campaigns_meta))
    logger.info("[5/12] per-campaign 90d insights")
    insights_per_campaign = pull_data.pull_per_campaign_insights(ad_account_id, token, days=90, today=today)
    logger.info("  -> %d rows", len(insights_per_campaign))
    logger.info("[6/12] adsets meta")
    adsets_meta = pull_data.pull_adsets_meta(ad_account_id, token)
    logger.info("  -> %d adsets", len(adsets_meta))
    logger.info("[7/12] per-adset 90d insights")
    insights_per_adset = pull_data.pull_per_adset_insights(ad_account_id, token, days=90, today=today)
    logger.info("  -> %d rows", len(insights_per_adset))
    logger.info("[8/12] ads meta")
    ads_meta = pull_data.pull_ads_meta(ad_account_id, token)
    logger.info("  -> %d ads", len(ads_meta))
    logger.info("[9/12] per-ad 30d insights")
    insights_per_ad = pull_data.pull_per_ad_insights(ad_account_id, token, days=30, today=today)
    logger.info("  -> %d rows", len(insights_per_ad))
    logger.info("[10/12] daily structure insights (120d)")
    structure_daily = pull_data.pull_structure_daily(ad_account_id, token, days=120, today=today)
    logger.info("  -> %d daily adset rows", len(structure_daily))
    logger.info("[11/12] activities skipped (Meta endpoint unstable for this account)")
    activities = []
    logger.info("  -> %d events", len(activities))
    logger.info("[12/12] per-ad monthly insights (12mo)")
    insights_per_ad_monthly = pull_data.pull_per_ad_monthly(ad_account_id, token, months=12, today=today)
    logger.info("  -> %d ad-month rows", len(insights_per_ad_monthly))
    per_ad_monthly_full = insights_per_ad_monthly  # every ad that delivered; summarized below

    # Reach, frequency and the audience / delivery breakdowns. Each is optional:
    # if Meta rejects one for this account, record why and carry on.
    logger.info("[+] reach and frequency by month (6mo, account + campaign)")
    try:
        reach_monthly = pull_data.pull_reach_monthly(ad_account_id, token, months=6, today=today)
    except Exception as e:  # noqa: BLE001
        logger.warning("reach pull failed: %s", scrub(e))
        reach_monthly = {"error": scrub(e)[:300]}
    logger.info("[+] results by attribution window (3mo)")
    try:
        attribution_windows = pull_data.pull_attribution_windows(ad_account_id, token, months=3, today=today)
    except Exception as e:  # noqa: BLE001
        logger.warning("attribution-window pull failed: %s", scrub(e))
        attribution_windows = {"error": scrub(e)[:300]}
    breakdowns = {}
    for name, spec in pull_data.BREAKDOWNS.items():
        logger.info("[+] breakdown: %s (3mo)", name)
        try:
            breakdowns[name] = pull_data.pull_breakdown_monthly(ad_account_id, token, spec, months=3, today=today)
        except Exception as e:  # noqa: BLE001
            logger.warning("breakdown %s failed: %s", name, scrub(e))
            breakdowns[name] = {"error": scrub(e)[:300]}
    # Material gate: keep only ads that matter, to bound stored size on large accounts.
    # An ad is material if its 12mo spend is >= 0.5% of account spend; cap at top 300 by spend.
    from collections import defaultdict as _dd
    _spend_by_ad: dict = _dd(float)
    for _r in insights_per_ad_monthly:
        _spend_by_ad[_r.get("ad_id")] += float(_r.get("spend") or 0)
    _total = sum(_spend_by_ad.values())
    _ranked = sorted(_spend_by_ad, key=lambda a: -_spend_by_ad[a])
    _material = {a for a, sp in _spend_by_ad.items() if _total and sp >= 0.005 * _total}
    # Floor to the top 100 ads by spend so the set never empties on accounts with
    # many evenly-funded ads (where no single ad clears 0.5%); cap at 300 for scale.
    if len(_material) < 100:
        _material |= set(_ranked[:100])
    if len(_material) > 300:
        _material = set(_ranked[:300])
    insights_per_ad_monthly = [r for r in insights_per_ad_monthly if r.get("ad_id") in _material]
    logger.info("  -> %d ad-month rows after material gate (%d material ads)", len(insights_per_ad_monthly), len(_material))

    # === Auto-detect ===
    logger.info("Auto-detecting optimization tracks (objective x optimization_goal x custom_event_type)")
    # Use 30d per-adset insights for accurate per-track aggregation (no campaign-level spend ambiguity)
    insights_per_adset_30d = pull_data.pull_per_adset_insights(ad_account_id, token, days=30, today=today)
    objectives = auto_detect.detect_objectives(campaigns_meta, insights_per_adset_30d, adsets_meta)
    logger.info("  -> %d optimization tracks: %s", len(objectives), [o["track_id"] for o in objectives])

    logger.info("Auto-detecting naming convention from ad names")
    ad_names = [a.get("name", "") for a in ads_meta if a.get("name")]
    camp_names = [c.get("name", "") for c in campaigns_meta if c.get("name")]
    naming_ad = auto_detect.detect_naming_convention(ad_names)
    naming_camp = auto_detect.detect_naming_convention(camp_names)
    logger.info("  -> ad-names confidence=%s match_rate=%.2f", naming_ad["confidence"], naming_ad["match_rate"])
    logger.info("  -> camp-names confidence=%s match_rate=%.2f", naming_camp["confidence"], naming_camp["match_rate"])

    logger.info("Auto-detecting lifecycle stages")
    lifecycle_stages = auto_detect.detect_lifecycle_stages(campaigns_meta)
    logger.info("  -> stages found: %s", list(lifecycle_stages.keys()))

    logger.info("Deriving velocity threshold")
    primary = next((o for o in objectives if o.get("primary_event")), None)
    velocity_threshold = auto_detect.derive_velocity_threshold(
        insights_per_adset,
        primary["primary_event"] if primary else None,
        primary["primary_event_array"] if primary else None,
        currency=account_meta.get("currency") or "USD",
    )
    logger.info("  -> %s", velocity_threshold)

    logger.info("Summarizing creative volume, format mix, freshness and video attention")
    # Same event every other section reads: the first track that has a known one.
    summary_event = primary["primary_event"] if primary else None
    creative_months = [
        months_back_from(today, i).isoformat()[:7]
        for i in range(min(lifetime_months, 12), 0, -1)
    ]
    creative_summary_data = creative_summary.build(
        per_ad_monthly_full, ads_meta, summary_event,
        window_months=creative_months, failed_months=pull_data.FAILED_AD_MONTHS,
    )

    window = auto_detect.derive_window(
        audit_date,
        account_meta.get("created_time"),
        max_months=lifetime_months,
    )
    window["account_age_months"] = account_age_months
    window["meta_insights_month_cap"] = META_INSIGHTS_MONTH_CAP
    window["truncated_by_meta_insights_cap"] = account_age_months > lifetime_months
    logger.info("Window: %s", window)

    # === Anomaly detection ===
    logger.info("Running anomaly detection on lifetime monthly series")
    from sections._funnel import value_mode as _value_mode  # noqa: E402
    _vm = _value_mode({"data": {"insights_lifetime_monthly": insights_lifetime_monthly}})
    value_type = _vm["purchase_type"] if _vm["on"] else None
    logger.info("  -> audited on %s", "ROAS and cost per event" if value_type else "cost per event")
    anomalies = []
    if primary:
        anomalies = anomaly_detector.detect(
            insights_lifetime_monthly,
            primary_event_name=primary["primary_event"],
            primary_event_array=primary["primary_event_array"],
            value_type=value_type,
        )
    else:
        anomalies = anomaly_detector.detect(insights_lifetime_monthly, value_type=value_type)
    logger.info("  -> %d anomalies", len(anomalies))

    # === Compose Account Map ===
    account_map = {
        "client_id": client_id,
        "ad_account_id": ad_account_id,
        "audit_date": audit_date,
        "account_meta": {
            "name": account_meta.get("name"),
            "currency": account_meta.get("currency"),
            "timezone": account_meta.get("timezone_name"),
            "account_status": account_meta.get("account_status"),
            "created_time": account_meta.get("created_time"),
        },
        "window": window,
        "objectives": objectives,
        "naming_convention": {
            "ads": naming_ad,
            "campaigns": naming_camp,
        },
        "lifecycle_stages": lifecycle_stages,
        "velocity_threshold": velocity_threshold,
        "anomalies": anomalies,
        "data": {
            "insights_lifetime_monthly": insights_lifetime_monthly,
            "insights_per_objective_monthly": insights_per_objective_monthly,
            "campaigns_meta": campaigns_meta,
            "insights_per_campaign_90d": insights_per_campaign,
            "adsets_meta": adsets_meta,
            "insights_per_adset_90d": insights_per_adset,
            "insights_per_adset_30d": insights_per_adset_30d,
            "ads_meta": ads_meta,
            "insights_per_ad_30d": insights_per_ad,
            "structure_daily_120d": structure_daily,
            "insights_per_ad_monthly": insights_per_ad_monthly,
            "activities_24mo": activities,
            "reach_monthly": reach_monthly,
            "breakdowns": breakdowns,
            "attribution_windows": attribution_windows,
        },
        "creative_summary": creative_summary_data,
    }
    # Detected funnel spec: the single source sections read for the optimization
    # event, funnel chain, and currency (so no section hardcodes "trial"/"install").
    from sections._funnel import funnel_spec as _funnel_spec  # noqa: E402
    account_map["funnel_spec"] = _funnel_spec(account_map)

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    out_path = OUTPUT_DIR / f"account_map_{client_id}_{audit_date}.json"
    with atomic_artifact_writer(out_path) as stream:
        json.dump(account_map, stream, indent=2, default=str)
    logger.info("Wrote %s (%d bytes)", out_path, out_path.stat().st_size)
    return out_path


def main():
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )
    if len(sys.argv) < 2:
        print("Usage: python3 run.py <client_id>")
        print("  e.g.: python3 run.py <client_id>")
        sys.exit(1)
    client_id = sys.argv[1]
    try:
        out = run_phase_1(client_id)
    except ValueError as exc:
        sys.exit(str(exc))
    print(f"\nDone: {out}")


if __name__ == "__main__":
    main()
