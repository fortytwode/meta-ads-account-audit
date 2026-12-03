"""Offline regression examples for creative and delivery reporting."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import creative_summary
from sections import attribution, breakdowns, creative, creative_mix, graduation, reach_frequency, video_attention


TRIAL = "start_trial_total"


def ad(ad_id, month, spend=100, impressions=1000, plays=400):
    return {"ad_id": ad_id, "ad_name": ad_id, "month": month,
            "spend": spend, "impressions": impressions,
            "actions": [{"action_type": "video_view", "value": plays}],
            "conversions": [{"action_type": TRIAL, "value": 40}]}


def test_missing_or_paused_latest_month_does_not_shift_creative_comparison():
    months = ["2026-07", "2026-08", "2026-09", "2026-10"]
    rows = [ad("video", month) for month in months[:-1]]
    missing = creative_summary.build(rows, [], TRIAL, window_months=months, failed_months=["2026-10"])
    assert missing["video_recent_months"] == months[1:]
    assert missing["fatigue"] == []
    report = {"creative_summary": missing}
    assert "2026-10, leaving the video window incomplete" in video_attention.render(report)
    assert "| 2026-10 | - | - | - | - |" in creative_mix.render(report)
    paused = creative_summary.build(rows, [], TRIAL, window_months=months)
    assert paused["fatigue"] == []
    assert paused["video"][0]["spend"] == 200
    assert "| 2026-10 | 0 | 0 | 0 | 0 |" in creative_mix.render({"creative_summary": paused})


def test_recent_video_classification_uses_recent_impressions_only():
    rows = [ad("changed", "2026-07", impressions=100_000, plays=0),
            ad("changed", "2026-10", impressions=1000, plays=400),
            ad("delayed only", "2026-10", spend=0, impressions=0, plays=0)]
    summary = creative_summary.build(rows, [], TRIAL)
    assert summary["ads"] == 1
    assert summary["format_counts"]["Mixed or unclear"] == 1
    assert summary["video"][0]["hook"] == 0.4


def test_graduation_months_count_only_valid_test_to_scale_transitions():
    campaigns = [{"id": "test", "name": "Testing"}, {"id": "scale", "name": "Scaling"}]
    rows = [
        {"campaign_id": "test", "name": "forward", "created_time": "2026-07-14"},
        {"campaign_id": "scale", "name": "forward", "created_time": "2026-08-03"},
        {"campaign_id": "test", "name": "reverse", "created_time": "2026-08-28"},
        {"campaign_id": "scale", "name": "reverse", "created_time": "2026-08-01"},
        {"campaign_id": "scale", "name": "direct", "created_time": "2026-09-10"},
    ]
    report = graduation.render({"data": {"campaigns_meta": campaigns, "ads_meta": rows}})
    assert "2 concepts tested, 1 graduated" in report
    assert "| 2026-08 | 1 | 1 |" in report
    assert "| forward | 2026-07 | 2026-08 | 1mo |" in report
    assert "2026-09" not in report and "| reverse |" not in report


def test_trajectory_uses_first_spend_and_flags_failed_pulls():
    rows = [ad("alpha", "2026-06", spend=0, impressions=0), ad("alpha", "2026-07", spend=10),
            ad("beta", "2026-07", spend=20), ad("gamma", "2026-07", spend=30),
            ad("alpha", "2026-08", spend=100)]
    account = {"data": {"insights_per_ad_monthly": rows}}
    assert "| alpha | 2026-07 | 2026-08 | 1mo |" in graduation.render(account)
    account["creative_summary"] = {"failed_months": ["2026-06"]}
    assert "delivery history is incomplete for 2026-06" in graduation.render(account)


def test_reach_baseline_uses_median_of_even_number_of_months():
    rows = [{"month": f"2026-0{i}", "spend": spend, "reach": spend * 100, "frequency": 1, "cpm": 10}
            for i, spend in enumerate([40, 10, 100, 1000], start=1)]
    report = reach_frequency.render({"data": {"reach_monthly": {"account": rows}}})
    assert "From 2026-01 to 2026-04" in report


def test_naming_mix_uses_one_spend_denominator():
    rows = [{"ad_name": "Video", "spend": 60}, {"ad_name": "Untitled", "spend": 40}]
    report = creative.render({"data": {"insights_per_ad_30d": rows},
                              "naming_convention": {"ads": {"confidence": "medium"}}})
    assert "| Video | 1 | $60 | 60.0% |" in report
    assert "| (no format detected) | 1 | $40 | 40.0% |" in report


def test_breakdown_zeros_do_not_imply_account_zeros_when_account_pull_failed():
    report = breakdowns.render({"funnel_spec": {"primary_event": TRIAL, "primary_label": "trial"},
                                "data": {"reach_monthly": {"error": "unavailable"},
                                         "breakdowns": {"platform": [{"month": "2026-10", "spend": 200}]}}})
    assert "Meta returned no trials on this breakdown." in report
    assert "No trials were recorded" not in report


def test_attribution_partial_fields_do_not_generate_full_spend_cpa():
    rows = [{"spend": 100, "conversions": [{"action_type": TRIAL, "value": 5, "1d_click": 2, "7d_click": 4}]},
            {"spend": 200, "conversions": [{"action_type": TRIAL, "value": 12, "7d_click": 10}]}]
    report = attribution.render({"funnel_spec": {"primary_event": TRIAL, "primary_label": "trial"},
                                 "data": {"attribution_windows": rows,
                                          "insights_per_adset_30d": [{"adset_id": "a", "spend": 300}]}})
    assert "| 1-day click | 2 (partial) | - |" in report
    assert "| 7-day click | 14 | $21 |" in report
    assert "| Unknown setting | 1 | $300 | 100% |" in report
    assert "within a day" not in report


def test_breakdown_withholds_cpa_and_roas_independently_on_partial_coverage():
    def row(platform, events=None, value=None, purchases=0, month="2026-10"):
        actions = [{"action_type": "omni_purchase", "value": purchases}]
        if events is not None:
            actions.append({"action_type": TRIAL, "value": events})
        return {"month": month, "publisher_platform": platform, "spend": 100, "actions": actions,
                "action_values": [] if value is None else [{"action_type": "omni_purchase", "value": value}]}

    rows = [row("event-gap", 40, 100, 40), row("event-gap", None, 100, 40, "2026-11"),
            row("value-gap", 40, 100, 40), row("value-gap", 40, None, 40, "2026-11"),
            row("zero", 0, 0, 40), row("low", 3, 300, 3)]
    report = breakdowns.render({
        "funnel_spec": {"primary_event": TRIAL, "primary_label": "trial"},
        "data": {"insights_lifetime_monthly": [row("account", 83, 600, 123)],
                 "breakdowns": {"platform": rows}},
    })
    assert "| event-gap | $200 | 33% | - | 40 (partial) | - | 1.00 |" in report
    assert "| value-gap | $200 | 33% | - | 80 | $2.50 | - |" in report
    assert "| zero | $100 | 17% | - | 0 | - | 0.00 |" in report
    assert "| low | $100 | 17% | - | 3 (low volume) | - | - |" in report


def test_video_delivery_proxies_distinguish_omission_from_explicit_zero():
    rows = [
        dict(ad("unknown", "2026-10"), actions=[]),
        ad("static", "2026-10", plays=0),
        ad("hold omitted", "2026-10"),
        dict(ad("hold zero", "2026-10"),
             video_thruplay_watched_actions=[{"action_type": "video_view", "value": 0}]),
        dict(ad("partial video", "2026-09"), actions=[]),
        ad("partial video", "2026-10", plays=400),
    ]
    summary = creative_summary.build(rows, [], TRIAL)
    assert summary["format_counts"] == {"Video": 2, "Static": 1, "Mixed or unclear": 2}
    assert {row["name"]: row["hold"] for row in summary["video"]} == {"hold omitted": None, "hold zero": 0}
    report = video_attention.render({"creative_summary": summary})
    assert "| hold omitted | $100 | 40.0% | - |" in report
    assert "| hold zero | $100 | 40.0% | 0.0% |" in report
