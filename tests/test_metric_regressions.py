"""Offline regression fixtures for audit metric reporting."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import creative_summary
from sections import attribution, cpa_attribution, creative_mix, funnel_decomposition, mom, roas

TRIAL = "start_trial_total"
PURCHASE = "omni_purchase"


def action(event, value, **windows):
    return {"action_type": event, "value": value, **windows}


def ad_row(ad, month, spend, trials):
    return {"ad_id": ad, "ad_name": ad, "date_start": f"{month}-01", "spend": spend,
            "impressions": 1000 if spend else 0, "conversions": [action(TRIAL, trials)]}


def test_cpa_attribution_keeps_offsets_when_blended_cpa_holds_flat():
    rows = [ad_row("continuing", "2026-09", 50, 5), ad_row("old", "2026-09", 50, 5),
            ad_row("continuing", "2026-10", 50, 2), ad_row("entry", "2026-10", 50, 8),
            ad_row("old", "2026-10", 0, 100)]
    result = cpa_attribution.render({"funnel_spec": {"primary_event": TRIAL},
                                     "data": {"insights_per_ad_monthly": rows}})
    assert "to $10 (2026-10), flat $0" in result
    assert "| Within-ad efficiency change | +$3.00 |" in result
    assert "| Ad entry | -$3.00 |" in result


def test_roas_attribution_keeps_delayed_value_for_ads_with_monthly_spend():
    jan = dict(ad_row("a", "2026-01", 100, 0), actions=[action(PURCHASE, 30)],
               action_values=[action(PURCHASE, 200)])
    feb = dict(ad_row("a", "2026-02", 100, 0), actions=[action(PURCHASE, 30)],
               action_values=[action(PURCHASE, 100)])
    delayed = dict(ad_row("a", "2026-02", 0, 0), action_values=[action(PURCHASE, 30)])
    excluded = dict(ad_row("b", "2026-02", 0, 0), action_values=[action(PURCHASE, 40)])
    latest = ad_row("a", "2026-03", 100, 0)
    report = cpa_attribution._render_roas({"data": {"insights_per_ad_monthly":
                                                    [jan, feb, delayed, excluded, latest]}})
    assert "to 1.30 (2026-02), down 0.70" in report
    assert "latest month with spend (2026-03) did not qualify" in report


def test_attribution_combines_arrays_and_counts_unknown_spend():
    rows = [
        {"spend": 100, "date_start": "2026-08-01", "date_stop": "2026-08-31",
         "conversions": [action(TRIAL, 5, **{"7d_click": 4})],
         "actions": [action(TRIAL, 5, **{"1d_click": 0, "7d_click": 4})]},
        {"spend": 200, "date_start": "2026-09-01", "date_stop": "2026-09-30",
         "actions": [action(TRIAL, 12, **{"7d_click": 10})]},
    ]
    adsets = [{"adset_id": "known", "spend": 10}, {"adset_id": "known", "spend": 15},
              {"adset_id": "missing", "spend": 75}]
    report = attribution.render({
        "funnel_spec": {"primary_event": TRIAL, "primary_label": "trial"},
        "data": {"attribution_windows": rows, "insights_per_adset_30d": adsets,
                 "adsets_meta": [{"id": "known", "attribution_spec": []}]},
    })
    assert "Results by window (2026-08 to 2026-09)" in report
    assert "| 1-day click | 0 (partial) | - |" in report
    assert "| 7-day click | 14 | $21 |" in report
    assert "| Unknown setting | 1 | $75 | 75% |" in report
    assert "| not set (Meta default) | 1 | $25 | 25% |" in report


def test_mom_deduplicates_per_row_and_uses_completed_calendar_months():
    obj = {"objective": "OUTCOME_APP_PROMOTION", "primary_event": TRIAL}
    rows = [
        {"month": "2025-12", "spend": 120, "actions": [action(TRIAL, 4)], **obj},
        {"date_start": "2025-12-01", "spend": 80, "conversions": [action(TRIAL, 6)],
         "actions": [action(TRIAL, 6)], **obj},
        {"month": "2026-02", "spend": 100, "actions": [action(TRIAL, 5)], **obj},
    ]
    report = mom.render({"audit_date": "2026-03-21", "objectives": [obj],
                         "data": {"insights_per_objective_monthly": rows}})
    assert "| 2025-12 | $200 | - | 10 | - | $20 | - |" in report
    assert "| 2026-02 | $100 | - | 5 | - | $20 | - |" in report
    assert "| 2025-03 |" in report and "| 2026-03 |" not in report


def test_funnel_does_not_invent_factor_for_missing_clicks():
    rows = [ad_row("a", "2026-03", 100, 10), ad_row("a", "2026-01", 100, 20),
            ad_row("a", "2026-02", 100, 15)]
    for row in rows:
        row["actions"] = [action("mobile_app_install", 40)]
    rows[1]["inline_link_clicks"] = 100
    rows[2]["inline_link_clicks"] = 100
    report = funnel_decomposition.render({
        "funnel_spec": {"primary_event": TRIAL, "primary_rank": 3, "has_installs": True},
        "data": {"insights_lifetime_monthly": rows},
    })
    assert "comparison from 2026-01 to 2026-03" in report
    assert "Step contributions cannot be calculated." in report
    assert "Dominant driver" not in report


def test_recent_creative_fatigue_excludes_conversion_only_rows():
    rows = [ad_row("a", month, spend, 40)
            for month, spend in (("2026-01", 150), ("2026-02", 0), ("2026-03", 250))]
    summary = creative_summary.build(rows, [], TRIAL)
    assert summary["months"] == ["2026-01", "2026-02", "2026-03"]
    assert summary["fatigue"] == []
    summary["failed_months"] = ["2026-02"]
    report = creative_mix.render({"creative_summary": summary})
    assert "| 2026-02 | - | - | - | - |" in report
    assert "failed pull left this comparison incomplete" in report


def test_flat_roas_and_missing_clicks_are_reported_accurately():
    jan = {"date_start": "2026-01-01", "spend": 100, "impressions": 1000, "inline_link_clicks": 100,
           "actions": [action(PURCHASE, 30)], "action_values": [action(PURCHASE, 200)]}
    feb = dict(jan, date_start="2026-02-01")
    mar = dict(jan, date_start="2026-03-01", inline_link_clicks=None)
    summary = {"value": {"months": ["2026-01", "2026-02"],
                         "spend_traps": [{"name": "misleading trap"}]},
               "failed_months": ["2026-03"]}
    account = {"data": {"insights_lifetime_monthly": [mar, feb, jan]}, "creative_summary": summary}
    assert roas.facts(account)["spend_traps"] == []
    report = roas.render(account)
    assert "All four levers were flat." in report
    assert "latest month (2026-03) has incomplete or zero inputs" in report
    assert "has no purchases" not in report


def test_old_campaign_pull_does_not_drive_current_roas_recommendations():
    prior = {"month": "2026-01", "spend": 100, "actions": [action(PURCHASE, 30)],
             "action_values": [action(PURCHASE, 200)]}
    latest = dict(prior, month="2026-02")
    campaign = dict(prior, campaign_name="Old campaign")
    account = {"data": {"insights_lifetime_monthly": [prior, latest],
                         "reach_monthly": {"campaign": [campaign]}}}
    assert roas.facts(account)["campaigns"] is None
    assert "Old campaign" not in roas.render(account)
