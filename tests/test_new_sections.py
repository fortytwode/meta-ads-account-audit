"""Offline tests for the reach, creative, video and breakdown sections.

No network and no credentials: a small invented account is built in memory.
    python -m pytest tests -q
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import creative_summary  # noqa: E402
from sections import reach_frequency, creative_mix, video_attention, breakdowns  # noqa: E402

EVENT = "start_trial_total"


def ad_row(ad, month, spend, impr, clicks, trials, plays=0, thru=0):
    return {"ad_id": ad, "ad_name": f"ad {ad}", "campaign_name": "c1", "month": month, "spend": spend,
            "impressions": impr, "inline_link_clicks": clicks,
            "actions": [{"action_type": "video_view", "value": plays}],
            "conversions": [{"action_type": EVENT, "value": trials}],
            "video_thruplay_watched_actions": [{"action_type": "video_view", "value": thru}] if thru else []}


def account():
    months = ["2026-08", "2026-09", "2026-10"]
    rows = []
    for i, mo in enumerate(months):
        rows.append(ad_row("v1", mo, 1000, 100000, 1000, [50, 40, 32][i], plays=40000, thru=8000))  # CPA rises
        rows.append(ad_row("s1", mo, 500, 80000, 600, 30))
    rows.append(ad_row("v2", "2026-10", 100, 30000, 300, 10, plays=9000, thru=900))
    rows.append(ad_row("m1", "2026-10", 50, 20000, 100, 5, plays=200))  # 1% plays -> mixed
    ads_meta = [{"id": "v1", "created_time": "2026-07-15T00:00:00"}, {"id": "s1", "created_time": "2026-08-02T00:00:00"},
                {"id": "v2", "created_time": "2026-10-05T00:00:00"}]  # m1 has no creation date
    cs = creative_summary.build(rows, ads_meta, EVENT)
    conv = lambda n: [{"action_type": EVENT, "value": n}]  # noqa: E731
    reach = {"account": [
        {"month": "2026-08", "spend": 1500, "reach": 100000, "frequency": 1.5, "cpm": 10, "conversions": conv(80)},
        {"month": "2026-10", "spend": 3000, "reach": 110000, "frequency": 2.4, "cpm": 11, "conversions": conv(77)}],
        "campaign": [{"campaign_id": "1", "campaign_name": "c1", "month": "2026-10", "spend": 3000,
                      "reach": 110000, "frequency": 2.4}]}
    bd = {"age_gender": [{"month": "2026-10", "age": "25-34", "gender": "female", "spend": 900, "impressions": 90000,
                          "inline_link_clicks": 900, "conversions": conv(40)},
                         {"month": "2026-10", "age": "35-44", "gender": "male", "spend": 100, "impressions": 9000,
                          "inline_link_clicks": 50, "conversions": conv(3)}],
          "country": {"error": "not permitted"},
          "placement": [],
          "platform": [{"month": "2026-10", "publisher_platform": "facebook", "spend": 1000, "impressions": 1000}],
          "device": [{"month": "2026-10", "impression_device": "iphone", "spend": 700, "impressions": 70000,
                      "inline_link_clicks": 700}]}
    return {"account_meta": {"currency": "USD"}, "creative_summary": cs,
            "funnel_spec": {"primary_event": EVENT, "primary_label": "trial", "currency": "USD"},
            "data": {"reach_monthly": reach, "breakdowns": bd}}, cs


def test_format_classification():
    assert creative_summary.classify_format(1000, 400) == "Video"
    assert creative_summary.classify_format(1000, 0) == "Static"
    assert creative_summary.classify_format(1000, 10) == "Mixed or unclear"


def test_summary_counts_launches_and_cohorts():
    _, cs = account()
    assert cs["format_counts"] == {"Video": 2, "Static": 1, "Mixed or unclear": 1}
    assert cs["launches"]["2026-10"]["Video"] == 1            # v2
    assert cs["launches"]["2026-08"]["Static"] == 1           # s1
    assert cs["launched_before_window"] == 1                  # v1, created in July
    oct_ = cs["cohorts"]["2026-10"]
    assert oct_["this_month"] == 150 and oct_["1_2_months"] == 500 and oct_["3_plus_months"] == 1000
    assert cs["cohorts"]["2026-08"]["this_month"] == 500      # s1; v1 is one month old
    assert abs(sum(oct_.values()) - 1650) < 0.01


def test_fatigue_flags_rising_cpa_with_volume():
    _, cs = account()
    by = {a["name"]: a for a in cs["fatigue"]}
    assert by["ad v1"]["flagged"] is True      # 20 -> 25 -> 31 with 30+ trials each month
    assert by["ad s1"]["flagged"] is False     # flat


def test_video_rates():
    _, cs = account()
    v1 = next(v for v in cs["video"] if v["name"] == "ad v1")
    assert round(v1["hook"], 2) == 0.40 and round(v1["hold"], 2) == 0.20


def test_sections_render_and_caveats():
    am, _ = account()
    r = reach_frequency.render(am)
    assert "largest of the three moves behind it was frequency" in r and "cannot be added" in r
    c = creative_mix.render(am)
    assert "New ads launched per month" in c and "FLAG" in c and "Mixed (spend)" in c
    v = video_attention.render(am)
    assert "40.0%" in v and "20.0%" in v
    b = breakdowns.render(am)
    assert "(low volume)" in b                       # 3 trials
    assert "Not available: not permitted" in b       # country failed, others still render
    assert "This is not zero results." in b          # device has spend, no trials, account has 77
    assert "40 of the account's" not in b            # age/gender reports 43 of 77 -> partial caveat instead
    assert "43 of the account's 77 trials" in b
    assert "—" not in (r + c + v + b)


def test_missing_data_does_not_crash():
    am = {"account_meta": {}, "data": {}, "funnel_spec": {}}
    for mod in (reach_frequency, creative_mix, video_attention, breakdowns):
        assert mod.render(am).startswith("## ")


def test_errors_never_carry_the_token(monkeypatch):
    import requests
    import _shared

    class Resp:
        status_code = 403
        def json(self):
            return {"error": {"code": 200, "message": "no permission access_token=SECRET123"}}

    monkeypatch.setattr(_shared.requests, "get", lambda *a, **k: Resp())
    try:
        _shared.paginate("https://graph.facebook.com/x", {"access_token": "SECRET123"})
    except RuntimeError as e:
        assert "SECRET123" not in str(e) and "403" in str(e)
    else:
        raise AssertionError("expected an error")

    def boom(*a, **k):
        raise requests.exceptions.ConnectionError("https://graph.facebook.com/x?access_token=SECRET123")
    monkeypatch.setattr(_shared.requests, "get", boom)
    monkeypatch.setattr(_shared.time, "sleep", lambda s: None)
    try:
        _shared.paginate("https://graph.facebook.com/x", {"access_token": "SECRET123"})
    except RuntimeError as e:
        assert "SECRET123" not in str(e)
    else:
        raise AssertionError("expected an error")


def test_rate_limit_400_is_retried(monkeypatch):
    import _shared
    calls = []

    class Throttled:
        status_code = 400
        def json(self):
            return {"error": {"code": 17, "message": "User request limit reached"}}

    class Ok:
        status_code = 200
        def json(self):
            return {"data": [{"a": 1}]}

    def get(*a, **k):
        calls.append(1)
        return Throttled() if len(calls) < 3 else Ok()
    monkeypatch.setattr(_shared.requests, "get", get)
    monkeypatch.setattr(_shared.time, "sleep", lambda s: None)
    assert _shared.paginate("u", {}) == [{"a": 1}] and len(calls) == 3


def test_fatigue_ignores_ads_not_running_now_and_gap_months_exist():
    rows = [ad_row("old", mo, 1000, 100000, 1000, t) for mo, t in (("2026-01", 50), ("2026-02", 40), ("2026-03", 32))]
    rows += [ad_row("new", "2026-06", 500, 50000, 500, 30)]
    cs = creative_summary.build(rows, [{"id": "gap", "created_time": "2026-04-10T00:00:00"}], EVENT)
    assert cs["months"] == ["2026-01", "2026-02", "2026-03", "2026-04", "2026-05", "2026-06"]
    assert cs["fatigue"] == []          # "old" stopped in March, so it is not fatiguing in June


def _value_month(month, spend, value, purchases, clicks, impressions):
    return {"month": month, "spend": spend, "impressions": impressions, "inline_link_clicks": clicks,
            "actions": [{"action_type": "omni_purchase", "value": purchases},
                        {"action_type": "purchase", "value": purchases}],
            "action_values": [{"action_type": "omni_purchase", "value": value},
                              {"action_type": "purchase", "value": value}]}


def test_roas_section_math_and_no_double_count():
    from sections import roas
    monthly = [_value_month("2026-08", 1000, 3000, 50, 2000, 100000),    # ROAS 3.00, AOV 60
               _value_month("2026-09", 2000, 4000, 80, 4000, 200000)]    # ROAS 2.00, AOV 50, marginal 1.00
    am = {"account_meta": {"currency": "USD"}, "data": {"insights_lifetime_monthly": monthly}}
    r = roas.render(am)
    assert "| 2026-08 | $1,000 | $3,000 | 3.00 | 50 | $60 | - |" in r   # omni_purchase used alone, not added to purchase
    assert "| 2026-09 | $2,000 | $4,000 | 2.00 | 80 | $50 | 1.00 |" in r
    assert "largest was **Conversion rate (purchases / link clicks)** (it hurt)" in r
    assert "—" not in r


def test_roas_section_without_value_says_so():
    from sections import roas
    am = {"account_meta": {}, "data": {"insights_lifetime_monthly": [{"month": "2026-08", "spend": 100}]}}
    assert "audited on cost" in roas.render(am)


def test_value_concentration_and_spend_traps():
    def row(ad, spend, value, purchases):
        r = ad_row(ad, "2026-10", spend, 100000, 1000, purchases)
        r["actions"] = [{"action_type": "purchase", "value": purchases}]
        r["action_values"] = [{"action_type": "purchase", "value": value}]
        return r
    cs = creative_summary.build([row("big", 1000, 500, 40), row("good", 500, 2500, 50), row("ok", 500, 2000, 40)], [], EVENT)
    v = cs["value"]
    assert v["purchase_type"] == "purchase" and v["spend"] == 2000 and v["value"] == 5000
    top1 = v["concentration"][0]
    assert top1["tier"] == "Top 1" and round(top1["spend_share"], 2) == 0.50 and round(top1["value_share"], 2) == 0.10
    assert [t["name"] for t in v["spend_traps"]] == ["ad big"]       # ROAS 0.5 vs 2.5, on 40 purchases


def test_roas_edge_cases_from_review():
    from sections import roas
    from sections._funnel import value_mode
    # One strong month of value is a value account, not "too little".
    one = [_value_month("2026-08", 10000, 0, 0, 2000, 100000), _value_month("2026-09", 10000, 50000, 100, 4000, 200000)]
    one[0]["action_values"], one[0]["actions"] = [], []
    am = {"account_meta": {"currency": "USD"}, "data": {"insights_lifetime_monthly": one}}
    assert value_mode(am)["on"] is True
    r = roas.render(am)
    assert "too little" not in r and "only one month so far" in r
    assert "| 2026-08 |" not in r                       # months before value existed are not shown as zero
    # Revenue falling while spend rises is said plainly; a gap month gets no marginal figure.
    fell = [_value_month("2026-06", 1000, 3000, 50, 2000, 100000), _value_month("2026-08", 2000, 6000, 90, 2000, 100000),
            _value_month("2026-09", 3000, 5000, 80, 4000, 200000)]
    r = roas.render({"account_meta": {"currency": "USD"}, "data": {"insights_lifetime_monthly": fell}})
    assert "| 2026-08 | $2,000 | $6,000 | 3.00 | 90 | $67 | - |" in r
    assert "revenue fell" in r
    # A small ad with no purchases is not a spend trap; a pipe in a name does not split a column.
    def row(ad, spend, value, purchases):
        x = ad_row(ad, "2026-10", spend, 100000, 1000, purchases)
        x["actions"] = [{"action_type": "purchase", "value": purchases}]
        x["action_values"] = [{"action_type": "purchase", "value": value}]
        return x
    cs = creative_summary.build([row("tiny", 160, 0, 0), row("main", 5000, 20000, 50)], [], EVENT)
    assert cs["value"]["spend_traps"] == []
    from sections._helpers import md_table
    assert md_table(["a", "b"], [["x | y", 1]]).splitlines()[2] == "| x \\| y | 1 |"


def test_stray_value_does_not_make_a_roas_account():
    from sections import roas
    from sections._funnel import value_mode
    monthly = [_value_month("2026-08", 1000, 0, 20, 2000, 100000), _value_month("2026-09", 2000, 62, 30, 4000, 200000)]
    monthly[0]["action_values"] = []
    am = {"account_meta": {"currency": "USD"}, "data": {"insights_lifetime_monthly": monthly}}
    assert value_mode(am)["on"] is False
    r = roas.render(am)
    assert "too little to audit on ROAS" in r and "ROAS by month" not in r


def test_roas_regime_shift_is_detected_and_pre_value_months_ignored():
    import anomaly_detector
    months = [f"2026-{m:02d}" for m in range(1, 11)]
    rows = []
    for i, mo in enumerate(months):
        r = _value_month(mo, 1000, 3000 if 2 <= i < 9 else (900 if i == 9 else 0), 30, 2000, 100000)
        if i < 2:
            r["action_values"] = []          # value reporting had not started yet
        rows.append(r)
    found = anomaly_detector.detect(rows, value_type="omni_purchase")
    roas = [a for a in found if a["metric"] == "roas"]
    assert [(a["start_month"], a["direction"]) for a in roas] == [("2026-10", "down")]   # 3.00 -> 0.90
    assert not any(a["metric"] in ("roas", "purchase_value") and a["start_month"] == "2026-03" for a in found)
    assert not any(a["metric"] == "roas" for a in anomaly_detector.detect(rows))          # off without value mode


def test_events_found_in_either_meta_array():
    import anomaly_detector
    rows = [{"month": f"2026-{m:02d}", "spend": 1000, "actions": [{"action_type": "omni_purchase", "value": n}]}
            for m, n in zip(range(1, 5), (50, 50, 50, 10))]
    found = anomaly_detector.detect(rows, primary_event_name="omni_purchase", primary_event_array="conversions")
    assert any(a["metric"] == "primary_cpa" and a["start_month"] == "2026-04" for a in found)


def test_roas_attribution_parts_add_up():
    import re
    from sections import cpa_attribution
    def row(ad, month, spend, value):
        return {"ad_id": ad, "month": month, "spend": spend,
                "actions": [{"action_type": "purchase", "value": 40}],
                "action_values": [{"action_type": "purchase", "value": value}]}
    rows = [row("a", "2026-09", 1000, 4000), row("b", "2026-09", 1000, 2000),      # ROAS 3.00
            row("a", "2026-10", 1500, 3000), row("c", "2026-10", 500, 500)]        # ROAS 1.75: a decays, b paused, c new
    out = cpa_attribution._render_roas({"data": {"insights_per_ad_monthly": rows}})
    assert "ROAS moved from 3.00 (2026-09, best at scale) to 1.75 (2026-10), down 1.25" in out
    parts = [float(x) for x in re.findall(r"\| ([+-]?\d+\.\d\d) \|", out)]
    assert len(parts) == 4 and abs(sum(parts) - (-1.25)) < 0.02


def test_summary_sections_lead_with_roas_only_for_value_accounts():
    from sections import synthesis, hypotheses, current_state, lifetime_view
    monthly = [_value_month("2026-07", 1000, 3000, 50, 2000, 100000), _value_month("2026-08", 1000, 3000, 50, 2000, 100000),
               _value_month("2026-09", 2000, 3200, 55, 4000, 200000)]
    am = {"account_meta": {"currency": "USD"}, "objectives": [], "anomalies": [],
          "data": {"insights_lifetime_monthly": monthly}}
    top = synthesis.render_top(am)
    assert top.index("**ROAS 2.30**") < top.index("Naming convention")       # 9200 / 4000, first bullet
    assert "purchase value changed by +0.20 per unit of added spend" in top       # 200 more revenue on 1000 more spend
    assert "Investigate the purchase-value shortfall" in top
    h = hypotheses.render(am)
    assert "| H1 | The ROAS fall from 3.00 (2026-07) to 1.60 (2026-09)" in h and "Use a controlled test to estimate incremental return." in h
    assert "Purchase value" in lifetime_view.render(am)
    # Same account without value: nothing about ROAS anywhere in these sections.
    for r in monthly:
        r["action_values"] = []
    for text in (synthesis.render_top(am), hypotheses.render(am), lifetime_view.render(am), current_state.render(am)):
        assert "ROAS" not in text


def test_driver_matches_direction_of_roas():
    from sections import roas, synthesis, hypotheses
    # Order value and conversion rate up, CTR down the most, ROAS still up: CTR must not be named the driver.
    monthly = [_value_month("2026-08", 1000, 2000, 40, 4000, 100000),     # ROAS 2.00, AOV 50, CVR 1.0%, CTR 4.0%
               _value_month("2026-09", 1000, 2640, 44, 2000, 100000)]     # ROAS 2.64, AOV 60, CVR 2.2%, CTR 2.0%
    am = {"account_meta": {"currency": "USD"}, "objectives": [], "anomalies": [],
          "data": {"insights_lifetime_monthly": monthly}}
    d = roas.facts(am)["decomposition"]
    assert d["fell"] is False and d["driver"] == "Conversion rate (purchases / link clicks)"
    top, h = synthesis.render_top(am), hypotheses.render(am)
    assert "ROAS fell" not in top and "refresh creative" not in top
    assert "ROAS rise from 2.00 (2026-08) to 2.64 (2026-09) has conversion rate as its largest same-direction factor" in h
    assert "three months before" not in top and "it was" not in top       # only two months: no prior window


def test_paused_month_is_not_a_roas_collapse():
    import anomaly_detector
    rows = [_value_month(f"2026-{m:02d}", 1000, 2000, 40, 2000, 100000) for m in range(1, 9)]
    rows[4]["spend"], rows[4]["action_values"], rows[4]["actions"] = 0, [], []
    found = anomaly_detector.detect(rows, value_type="omni_purchase")
    assert not any(a["metric"] == "roas" for a in found)


def test_attribution_section_settings_and_windows():
    from sections import attribution
    def adset(i, spec):
        return {"id": i, "attribution_spec": spec}
    click7 = [{"event_type": "CLICK_THROUGH", "window_days": 7}, {"event_type": "VIEW_THROUGH", "window_days": 1}]
    click1 = [{"event_type": "CLICK_THROUGH", "window_days": 1}]
    win = [{"spend": 1000, "date_start": "2026-09-01", "date_stop": "2026-11-30",
            "conversions": [{"action_type": EVENT, "value": "120", "1d_click": "60", "7d_click": "100", "1d_view": "20"}]}]
    am = {"account_meta": {"currency": "USD"},
          "funnel_spec": {"primary_event": EVENT, "primary_label": "trial", "currency": "USD"},
          "data": {"adsets_meta": [adset("a", click7), adset("b", click1)],
                   "insights_per_adset_30d": [{"adset_id": "a", "spend": 700}, {"adset_id": "b", "spend": 300}],
                   "attribution_windows": win}}
    out = attribution.render(am)
    assert "| 7-day click, 1-day view | 1 | $700 | 70% |" in out and "| 1-day click | 1 | $300 | 30% |" in out
    assert "**Mixed settings.**" in out and attribution.is_mixed(am)
    assert "| 1-day click | 60 | $17 |" in out and "| 7-day click | 100 | $10 |" in out and "| 1-day view | 20 | $50 |" in out
    assert "60% of 7-day-click trials happen within a day" in out and "1-day view reports 20%" in out
    am["data"]["insights_per_adset_30d"] = [{"adset_id": "a", "spend": 950}, {"adset_id": "b", "spend": 50}]
    assert not attribution.is_mixed(am) and "Largest reported setting by spend: 7-day click, 1-day view" in attribution.render(am)
    assert attribution.render({"account_meta": {}, "data": {}}).startswith("## Attribution")   # old maps still render
