"""Change-point / anomaly detection on monthly time series.

Two detectors:
  1. detect_zscore: rolling z-score against trailing baseline (catches sustained shifts)
  2. detect_threshold_changes: simple MoM delta > threshold (catches step changes)

Returns flat list of anomaly dicts. Empty list = no anomalies.
"""
import statistics
import logging
from typing import Any

from _shared import get_event_value, purchase_value_entry

logger = logging.getLogger(__name__)


def _series_for_metric(monthly_rows: list[dict], metric_key: str, primary_event_name: str | None = None, primary_event_array: str | None = None, value_type: str | None = None) -> list[tuple[str, float]]:
    """Extract a (month, value) series for a named metric.

    Supported metric_keys:
      'spend', 'primary_cpa', 'primary_event_count'
    """
    out: list[tuple[str, float]] = []
    for r in monthly_rows:
        month = r.get("month") or r.get("date_start", "")[:7]
        if not month:
            continue
        spend = float(r.get("spend", 0) or 0)
        if metric_key == "spend":
            out.append((month, spend))
        elif metric_key in ("purchase_value", "roas"):
            _, value = purchase_value_entry(r, value_type)
            if value is not None and (metric_key == "purchase_value" or spend > 0):
                out.append((month, value if metric_key == "purchase_value" else value / spend))
        elif metric_key == "primary_event_count":
            # Meta reports the same event under actions or conversions depending on the account.
            v = get_event_value(r, primary_event_name) if primary_event_name else 0.0
            out.append((month, v))
        elif metric_key == "primary_cpa":
            # Meta reports the same event under actions or conversions depending on the account.
            v = get_event_value(r, primary_event_name) if primary_event_name else 0.0
            if v > 0:
                out.append((month, spend / v))
    out.sort(key=lambda x: x[0])
    return out


def detect_zscore(
    series: list[tuple[str, float]],
    metric_key: str,
    z_threshold: float = 2.0,
    n_consecutive: int = 3,
    min_baseline: int = 6,
) -> list[dict]:
    """Walk the series; flag windows of n_consecutive points with |z| >= z_threshold vs trailing baseline."""
    anomalies: list[dict] = []
    n = len(series)
    if n < min_baseline + n_consecutive:
        return []
    i = min_baseline
    while i < n:
        # Baseline = points [i-min_baseline, i)
        baseline_vals = [v for _, v in series[i - min_baseline:i] if v > 0]
        if len(baseline_vals) < min_baseline // 2:
            i += 1
            continue
        baseline_mean = statistics.mean(baseline_vals)
        try:
            baseline_std = statistics.stdev(baseline_vals)
        except statistics.StatisticsError:
            i += 1
            continue
        if baseline_std == 0:
            i += 1
            continue
        # Check next n_consecutive points
        window = series[i:i + n_consecutive]
        if len(window) < n_consecutive:
            break
        zs = [(window[k][1] - baseline_mean) / baseline_std for k in range(n_consecutive)]
        if all(abs(z) >= z_threshold for z in zs) and all((z > 0) == (zs[0] > 0) for z in zs):
            # Sustained anomaly in the same direction
            start_month = window[0][0]
            end_month = window[-1][0]
            anomaly_mean = statistics.mean(v for _, v in window)
            magnitude_pct = ((anomaly_mean - baseline_mean) / baseline_mean * 100) if baseline_mean > 0 else 0.0
            anomalies.append({
                "metric": metric_key,
                "method": "zscore",
                "start_month": start_month,
                "end_month": end_month,
                "magnitude_pct": round(magnitude_pct, 1),
                "direction": "up" if zs[0] > 0 else "down",
                "baseline_value": round(baseline_mean, 2),
                "anomaly_value": round(anomaly_mean, 2),
                "z_score_avg": round(statistics.mean(zs), 2),
            })
            i += n_consecutive  # skip past this window
        else:
            i += 1
    return anomalies


def detect_threshold_changes(
    series: list[tuple[str, float]],
    metric_key: str,
    change_threshold_pct: float = 0.5,
    adaptive: bool = True,
    k: float = 2.5,
) -> list[dict]:
    """Flag month-over-month changes beyond a per-account adaptive threshold.

    The bar is `max(change_threshold_pct, k * median |MoM|)` for this series:
    it never drops below the floor, but rises for high-volatility / scaling
    accounts so a normal growth month is not flagged as a regime shift. A stable
    account keeps the floor unchanged.
    """
    anomalies: list[dict] = []
    threshold = change_threshold_pct
    if adaptive:
        moms = [abs((series[i][1] - series[i - 1][1]) / series[i - 1][1])
                for i in range(1, len(series)) if series[i - 1][1] > 0]
        if moms:
            threshold = max(change_threshold_pct, k * statistics.median(moms))
    for i in range(1, len(series)):
        prev_m, prev_v = series[i - 1]
        cur_m, cur_v = series[i]
        if prev_v <= 0:
            continue
        change = (cur_v - prev_v) / prev_v
        if abs(change) >= threshold:
            anomalies.append({
                "metric": metric_key,
                "method": "threshold_change",
                "start_month": cur_m,
                "end_month": cur_m,
                "magnitude_pct": round(change * 100, 1),
                "direction": "up" if change > 0 else "down",
                "baseline_value": round(prev_v, 2),
                "anomaly_value": round(cur_v, 2),
            })
    return anomalies


def detect(
    monthly_rows: list[dict],
    primary_event_name: str | None = None,
    primary_event_array: str | None = None,
    z_threshold: float = 2.0,
    n_consecutive: int = 3,
    change_threshold_pct: float = 0.5,
    value_type: str | None = None,
) -> list[dict]:
    """Run both detectors on standard metrics and return a flat anomaly list.

    Pass value_type (a purchase action type) for accounts audited on ROAS: purchase
    value and ROAS are then monitored alongside spend, event count and CPA.
    """
    out: list[dict] = []
    metrics = ["spend", "primary_event_count", "primary_cpa"] + (["purchase_value", "roas"] if value_type else [])
    value_types = {
        (r.get("month") or r.get("date_start") or "")[:7]: purchase_value_entry(r, value_type)[0]
        for r in monthly_rows
    } if value_type else {}
    for metric_key in metrics:
        if metric_key in ("primary_event_count", "primary_cpa") and not primary_event_name:
            continue
        series = _series_for_metric(
            monthly_rows, metric_key, primary_event_name, primary_event_array, value_type
        )
        if metric_key in ("purchase_value", "roas"):
            # Start where value reporting starts: earlier zeros are missing data, not a regime.
            first = next((i for i, (_m, v) in enumerate(series) if v > 0), len(series))
            series = series[first:]
        # A gap between observations cannot establish a monthly change or a
        # sustained run. Keep each contiguous calendar period independent.
        period = []
        previous_index, previous_type = None, None
        for month, value in series:
            year, number = map(int, month[:7].split("-"))
            index = year * 12 + number
            kind = value_types.get(month[:7]) if metric_key in ("purchase_value", "roas") else None
            if period and (index != previous_index + 1 or kind != previous_type):
                out.extend(detect_zscore(period, metric_key, z_threshold, n_consecutive))
                out.extend(detect_threshold_changes(period, metric_key, change_threshold_pct))
                period = []
            period.append((month, value))
            previous_index, previous_type = index, kind
        out.extend(detect_zscore(period, metric_key, z_threshold, n_consecutive))
        out.extend(detect_threshold_changes(period, metric_key, change_threshold_pct))
    # Dedup by (metric, start_month, direction)
    seen = set()
    unique = []
    for a in sorted(out, key=lambda x: (x["start_month"], x["metric"])):
        key = (a["metric"], a["start_month"], a["direction"])
        if key in seen:
            continue
        seen.add(key)
        unique.append(a)
    return unique
