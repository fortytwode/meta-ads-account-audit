"""Offline regression tests for Meta requests and reporting periods."""
import json
from datetime import date, timedelta

import pytest

import _shared
import anomaly_detector
import pull_data


class Response:
    status_code = 200

    def __init__(self, body):
        self.body = body

    def json(self):
        return self.body


def test_paging_keeps_token_out_of_urls_and_rejects_partial_results(monkeypatch):
    url = "https://graph.facebook.com/account/ads"
    pages = [{"data": [1], "paging": {"next": url + "?after=abc&access_token=dummy"}},
             {"data": [2]}]
    calls = []

    def get(url, params, headers, timeout):
        assert "dummy" not in url and "access_token" not in (params or {})
        assert headers == {"Authorization": "Bearer dummy"}
        calls.append(url)
        return Response(pages[len(calls) - 1])

    monkeypatch.setattr(_shared.requests, "get", get)
    assert _shared.paginate(url, {"access_token": "dummy"}, max_pages=2) == [1, 2]
    assert calls[-1] == url + "?after=abc"
    calls.clear()
    with pytest.raises(RuntimeError, match="incomplete"):
        _shared.paginate(url, {"access_token": "dummy"}, max_pages=1)


def test_metadata_failure_redacts_token(monkeypatch):
    response = Response({"error": {"code": 190, "message": "Bad token fake-token"}})
    response.status_code = 403
    monkeypatch.setattr(_shared.requests, "get", lambda *a, **k: response)
    with pytest.raises(RuntimeError, match="403") as exc:
        pull_data.pull_account_meta("act_123", "fake-token")
    assert "fake-token" not in str(exc.value)


def test_day_windows_cover_exactly_the_completed_days(monkeypatch):
    ranges = []

    def collect(url, params, **kwargs):
        window = json.loads(params["time_range"])
        ranges.append(tuple(date.fromisoformat(window[key]) for key in ("since", "until")))
        return []

    monkeypatch.setattr(pull_data, "paginate", collect)
    boundary = date(2026, 12, 1)
    for pull in (pull_data.pull_per_campaign_insights, pull_data.pull_per_adset_insights,
                 pull_data.pull_per_ad_insights, pull_data.pull_structure_daily):
        ranges.clear()
        pull("act_123", "fake", days=32, today=boundary)
        days = [start + timedelta(days=n) for start, end in ranges
                for n in range((end - start).days + 1)]
        assert days == [boundary - timedelta(days=n) for n in range(32, 0, -1)]


def test_missing_cpa_cannot_trigger_a_monthly_change():
    rows = [{"month": f"2026-0{i}", "spend": "100", "actions": [
        {"action_type": "purchase", "value": str(events)}]}
        for i, events in enumerate([10, 0, 100], 1)]
    series = anomaly_detector._series_for_metric(rows, "primary_cpa", "purchase")
    assert series == [("2026-01", 10), ("2026-03", 1)]
    assert not any(a["metric"] == "primary_cpa" for a in anomaly_detector.detect(rows, "purchase"))


def test_purchase_count_in_conversions_array():
    row = {"conversions": [{"action_type": "omni_purchase", "value": "5"}]}
    assert _shared.get_purchases(row, "omni_purchase") == 5


def test_current_active_spend_excludes_paused_adsets():
    from sections.current_state import render

    track = {"objective": "SALES", "optimization_goal": "VALUE", "track_id": "sales",
             "total_spend_30d": 100}
    data = {"campaigns_meta": [{"id": "c", "objective": "SALES"}],
            "adsets_meta": [{"id": key, "campaign_id": "c", "optimization_goal": "VALUE",
                             "effective_status": status} for key, status in (("a", "ACTIVE"), ("b", "PAUSED"))],
            "insights_per_adset_30d": [{"adset_id": "a", "spend": "25"},
                                       {"adset_id": "b", "spend": "75"}]}
    assert "1 adsets / 1 camps | $25 |" in render({"data": data, "objectives": [track]})
