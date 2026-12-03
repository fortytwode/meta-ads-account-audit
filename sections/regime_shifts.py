"""Regime shifts detected, anomaly list as a table.

Pure formatter over account_map['anomalies'].
"""
from sections._helpers import md_table, fmt_pct, DASH


def render(account_map: dict) -> str:
    anomalies = account_map.get("anomalies") or []
    currency = account_map.get("account_meta", {}).get("currency") or "USD"
    header = "## Regime shifts detected (lifetime view)"
    if not anomalies:
        body = (
            "No regime shifts detected across the lifetime window. "
            "This can also occur with too few comparable months. Metrics monitored: "
            "(spend, primary event count, primary CPA, and purchase value and ROAS when reported)."
        )
        return f"{header}\n\n{body}\n"

    intro = (
        f"{len(anomalies)} regime shift(s) detected across spend, primary event count, "
        "and primary CPA, plus purchase value and ROAS when the account reports value. Z-score detector flags sustained shifts (|z| ≥ 2 for 3+ months) "
        "vs the trailing 6-month baseline. Threshold-change detector flags a month-over-month "
        "delta beyond a per-account adaptive bar (≥50% floor, raised for high-volatility series).\n"
    )

    rows = []
    for a in sorted(anomalies, key=lambda x: (x.get("start_month", ""), x.get("metric", ""))):
        metric = a.get("metric", "?")
        method = a.get("method", "?")
        start = a.get("start_month", "?")
        end = a.get("end_month", "?")
        window = start if start == end else f"{start} → {end}"
        direction = a.get("direction", "?")
        magnitude = a.get("magnitude_pct")
        baseline = a.get("baseline_value")
        anomaly_v = a.get("anomaly_value")
        # Format baseline -> anomaly
        try:
            b_str = f"{baseline:,.2f}" if isinstance(baseline, (int, float)) else DASH
            a_str = f"{anomaly_v:,.2f}" if isinstance(anomaly_v, (int, float)) else DASH
            transition = f"{b_str} → {a_str}"
        except (TypeError, ValueError):
            transition = DASH
        rows.append([
            metric,
            method,
            window,
            direction,
            fmt_pct(magnitude),
            transition,
        ])

    table = md_table(
        ["Metric", "Method", "Window", "Direction", "Magnitude", "Baseline → Anomaly"],
        rows,
    )
    return f"{header}\n\n{intro}\n{table}\n"
