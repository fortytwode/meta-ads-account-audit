from _shared import currency_offset
from sections import budget_concentration, lifetime_view, regime_shifts, sub_noise_inventory


def test_meta_budget_offsets():
    for code in ("IDR", "CRC", "JPY", "KRW"):
        assert budget_concentration._minor_to_unit(10000, currency_offset(code)) == 10000
    assert budget_concentration._minor_to_unit(10000, currency_offset("USD")) == 100


def test_abo_budget_is_per_ad_set_and_track():
    campaign = {"id": "c", "objective": "SALES", "effective_status": "ACTIVE"}
    adsets = [{"id": goal, "campaign_id": "c", "optimization_goal": goal,
               "effective_status": "ACTIVE", "daily_budget": budget}
              for goal, budget in (("VALUE", "2000"), ("LEADS", "8000"))]
    table = budget_concentration.render({"data": {"campaigns_meta": [campaign], "adsets_meta": adsets}})
    assert "| SALES:VALUE:- | 1 | $20 |" in table
    assert "| SALES:LEADS:- | 1 | $80 |" in table


def test_lifetime_trials_do_not_sum_overlapping_aliases():
    actions = [{"action_type": name, "value": "10"} for name in ("start_trial_total", "start_trial")]
    row = {"month": "2026-01", "spend": 100, "actions": actions}
    table = lifetime_view.render({"data": {"insights_lifetime_monthly": [row]}})
    assert "| 2026-01 | $100 | - | - | - | 10 | - |" in table


def test_young_ad_set_and_unknown_event():
    adset = {"id": "a", "created_time": "2026-11-30", "effective_status": "ACTIVE",
             "campaign_id": "c", "optimization_goal": "VALUE"}
    objective = {"objective": "SALES", "optimization_goal": "VALUE", "primary_event": "purchase"}
    row = {"adset_id": "a", "spend": 100, "actions": [{"action_type": "purchase", "value": "5"}]}
    account = {"audit_date": "2026-12-01", "data": {"adsets_meta": [adset],
               "campaigns_meta": [{"id": "c", "objective": "SALES"}], "insights_per_adset_30d": [row]},
               "objectives": [objective]}
    assert "No assessed active ad set fell below" in sub_noise_inventory.render(account)
    objective["primary_event"] = None
    assert "1 active ad-set rows could not be assessed" in sub_noise_inventory.render(account)
    assert "steady-state" not in regime_shifts.render({})
