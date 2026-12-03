"""Offline examples for ROAS reporting and recommendations."""
from _shared import get_purchases, purchase_type, purchase_value_entry
from sections import cpa_attribution, funnel_decomposition, hypotheses, roas, synthesis
from sections._funnel import value_mode


OMNI = "omni_purchase"
PIXEL = "offsite_conversion.fb_pixel_purchase"


def action(kind, value):
    return {"action_type": kind, "value": value}


def month(when, spend, value, purchases=40, kind=OMNI, **extra):
    return {
        "month": when, "spend": spend, "impressions": 10000, "inline_link_clicks": 500,
        "action_values": [action(kind, value)] if value is not None else [],
        "actions": [action(kind, purchases)], **extra,
    }


def account(rows, **data):
    return {"data": {"insights_lifetime_monthly": rows, **data}}


def test_value_aliases_use_one_field_and_a_matching_count():
    omni = month("2026-01", 100, 200)
    omni["action_values"] += [action(PIXEL, 120)]
    pixel = month("2026-02", 100, 90, 12, kind=PIXEL)
    ptype = purchase_type([omni, pixel])
    assert ptype == OMNI
    assert purchase_value_entry(omni, ptype) == (OMNI, 200)
    assert purchase_value_entry(pixel, ptype) == (PIXEL, 90)
    assert get_purchases(pixel, ptype) == 12
    omni["actions"] = [action(PIXEL, 12)]
    assert get_purchases(omni, ptype) == 0
    omni["action_values"][0]["value"] = "0"
    assert purchase_value_entry(omni, ptype) == (OMNI, 0)
    omni["action_values"][0]["value"] = "unavailable"
    assert purchase_value_entry(omni, ptype) == (PIXEL, 120)


def test_repeated_low_reported_roas_is_screened_in_without_conflating_value_gaps():
    rows = [month("2026-01", 1000, 60), month("2026-02", 1000, 70), month("2026-03", 1600, None)]
    audit = account(rows)
    assert value_mode(audit)["on"]
    assert roas.facts(audit)["recent_roas"] is None
    assert roas.facts(audit)["marginal"] is None
    assert "| 2026-03 | $1,600 | - | - |" in roas.render(audit)


def test_alias_change_and_low_volume_do_not_support_latest_roas_diagnosis():
    rows = [month("2026-01", 100, 300), month("2026-02", 200, 200, kind=PIXEL)]
    rf = roas.facts(account(rows))
    assert rf["marginal"] is None
    assert rf["decomposition"] is None
    rows[1] = month("2026-02", 200, 200, purchases=5)
    assert roas.facts(account(rows))["decomposition"]["low_volume"]
    assert "Investigate average order value" not in synthesis.render_top(account(rows))


def test_equal_roas_with_offsetting_levers_has_no_directional_driver():
    rows = [month("2026-01", 100, 200, purchases=30), month("2026-02", 100, 200, purchases=60)]
    assert roas.facts(account(rows))["decomposition"]["driver"] is None


def test_observed_value_per_added_spend_does_not_decide_incremental_return():
    rows = [month("2026-01", 1000, 3000), month("2026-02", 2000, 3200)]
    audit = account(rows)
    report = synthesis.render_top(audit)
    assert "+0.20 per unit of added spend" in report
    assert "Investigate the purchase-value shortfall" in report
    assert "Hold further budget increases" not in report
    ledger = hypotheses.render(audit)
    assert "existing budget. | Pending |" in ledger


def test_incomplete_campaign_pull_is_a_campaign_set_and_cannot_trigger_scaling():
    rows = [month("2026-02", 1000, 800)]
    campaigns = [month("2026-02", 80, 320, campaign_name="High reported return"),
                 month("2026-02", 720, 480, campaign_name="Remaining rows")]
    audit = account(rows, reach_monthly={"campaign": campaigns})
    assert "ROAS across the campaign rows in 2026-02: 1.00." in roas.render(audit)
    assert "candidate for a controlled budget test" not in synthesis.render_top(audit)
    rows[0]["spend"] = 800
    assert "candidate for a controlled budget test" in synthesis.render_top(audit)


def test_stale_creative_traps_do_not_trigger_spend_recommendations():
    audit = account([month("2026-02", 100, 200), month("2026-03", 100, 200)])
    audit["creative_summary"] = {"value": {"months": ["2026-01", "2026-02"],
                                          "spend_traps": [{"name": "Old ad", "purchases": 40}]}}
    assert not roas.facts(audit)["spend_traps"]
    audit["creative_summary"]["value"]["months"].append("2026-03")
    report = synthesis.render_top(audit)
    assert "Review the 1 ad(s)" in report
    assert "Cut or rework" not in report


def test_app_install_funnel_skips_mixed_objectives():
    audit = account([month("2026-02", 100, 200)])
    audit["funnel_spec"] = {"primary_event": OMNI, "primary_rank": 5, "has_installs": True}
    audit["objectives"] = [{"objective": "OUTCOME_SALES", "total_spend_30d": 80},
                           {"objective": "OUTCOME_APP_PROMOTION", "total_spend_30d": 20}]
    assert "cannot isolate the app funnel" in funnel_decomposition.render(audit)


def test_roas_shift_share_excludes_failed_months_with_partial_rows():
    rows = [month("2026-01", 100, 300, ad_id="a"),
            month("2026-02", 100, 100, ad_id="a"),
            month("2026-03", 100, 250, ad_id="a")]
    audit = account([], insights_per_ad_monthly=rows)
    audit["creative_summary"] = {"failed_months": ["2026-03"]}
    report = cpa_attribution._render_roas(audit)
    assert "to 1.00 (2026-02), down 2.00" in report
    assert "latest month with spend (2026-03) did not qualify" in report


def test_objective_rollup_keeps_alias_value_and_exposes_partial_coverage():
    from sections import mom

    campaign_rows = [
        month("2026-01", 100, 200, objective="SALES"),
        month("2026-01", 200, 90, kind=PIXEL, objective="SALES"),
        month("2026-02", 300, 290, objective="SALES"),
        month("2026-03", 360, 390, objective="SALES"),
        month("2026-03", 40, None, objective="SALES"),
    ]
    audit = account([month("2026-02", 300, 290)], insights_per_objective_monthly=campaign_rows)
    audit["audit_date"] = "2026-04-04"
    report = mom.render(audit)
    assert "| $290 | 0.97 | - |" in report
    assert report.count("| $290 | 0.97 | - |") == 2  # mixed types suppress the February change
    assert "| $390 (partial) | - | - |" in report


def test_value_anomalies_stop_at_missing_values_and_changes_in_scope():
    import anomaly_detector

    rows = [month(f"2026-{number:02}", 100, 200) for number in range(1, 10)]
    rows[3] = month("2026-04", 100, None)
    rows[6] = month("2026-07", 100, 20, kind=PIXEL)
    assert anomaly_detector.detect(rows, value_type=OMNI) == []
    assert ("2026-07", 0.2) in anomaly_detector._series_for_metric(rows, "roas", value_type=OMNI)
    rows[8] = month("2026-09", 100, 0)
    assert ("2026-09", 0.0) in anomaly_detector._series_for_metric(rows, "roas", value_type=OMNI)


def test_track_rollup_includes_missing_adset_metadata_in_spend():
    from auto_detect import detect_objectives

    rows = [month("2026-02", 500, 300, adset_id="known", campaign_id="c"),
            month("2026-02", 75, None, adset_id="known", campaign_id="c"),
            month("2026-02", 425, 900, kind=PIXEL, adset_id="missing", campaign_id="c")]
    tracks = detect_objectives([{"id": "c", "objective": "OUTCOME_SALES"}], rows,
                               [{"id": "known", "campaign_id": "c", "optimization_goal": "VALUE",
                                 "promoted_object": {"custom_event_type": "PURCHASE"}}])
    known, unknown = tracks
    assert sum(t["total_spend_30d"] for t in tracks) == 1000
    assert known["purchase_value_30d"] == 300
    assert known["missing_purchase_value_spend_30d"] == 75
    assert known["roas_30d"] is None
    assert unknown["track_id"] == "OUTCOME_SALES:UNKNOWN"
    assert unknown["purchase_value_30d"] == 900
    assert unknown["roas_30d"] == 2.12
