"""CPA movement attribution (shift-share decomposition).

Answers: of the blended primary-event CPA change from the best eligible month
to the latest eligible month, how much is each of four orthogonal sources:

  - within-ad efficiency change (ads that delivered in both months)
  - mix shift / reallocation  (spend moving toward less-efficient ads)
  - ad entry (ads with spend only in the comparison month)
  - ad exit (ads with spend only in the baseline month)

This is the Foster-Haltiwanger-Krizan dynamic productivity decomposition applied
to ad efficiency (events per spend). Ads are matched by ad_id across the two
periods, so it needs no naming convention and works for any optimization event.
Requires per-ad MONTHLY history (account_map.data.insights_per_ad_monthly); on a
pull without it, emits a graceful note.
"""
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from _shared import get_event_value, get_purchase_value, get_purchases, purchase_type  # noqa: E402
from sections._helpers import md_table, fmt_money, DASH  # noqa: E402
from sections._funnel import get_funnel_spec, value_mode  # noqa: E402

HEADER = "## CPA movement attribution (within-ad change, spend mix, entry and exit)"


def _per_ad_by_month(rows, event):
    """{month: {ad_id: {"spend":..,"ev":..}}} from per-ad monthly rows."""
    out = defaultdict(lambda: defaultdict(lambda: {"spend": 0.0, "ev": 0.0}))
    for r in rows:
        m = (r.get("date_start") or r.get("month") or "")[:7]
        ad = r.get("ad_id")
        if not m or not ad:
            continue
        cell = out[m][ad]
        cell["spend"] += float(r.get("spend") or 0)
        cell["ev"] += get_event_value(r, event) if event else 0.0
    # An ad with no spend in a month has no efficiency to compare. Keep
    # zero-spend rows for ads that did spend elsewhere in the same month.
    return {month: {ad: cell for ad, cell in ads.items() if cell["spend"] > 0}
            for month, ads in out.items()}


def _blended_cpa(month_map):
    s = sum(c["spend"] for c in month_map.values())
    e = sum(c["ev"] for c in month_map.values())
    return (s / e) if e else None, s, e


def _render_cpa(account_map):
    spec = get_funnel_spec(account_map)
    pe = spec.get("primary_event")
    label = spec.get("primary_label") or "conversion"
    currency = account_map.get("account_meta", {}).get("currency") or "USD"
    rows = account_map.get("data", {}).get("insights_per_ad_monthly") or []

    if not pe:
        return f"{HEADER}\n\nNo known primary conversion event detected; attribution not applicable.\n"
    if not rows:
        return (f"{HEADER}\n\nPer-ad monthly history is not in this data pull. "
                "Re-run `python3 run.py <client>` to enable the CPA shift-share decomposition.\n")

    by_month = _per_ad_by_month(rows, pe)
    # Materiality per month: months with spend >= 10% of the max monthly spend and >0 events.
    month_spend = {m: sum(c["spend"] for c in mm.values()) for m, mm in by_month.items()}
    month_ev = {m: sum(c["ev"] for c in mm.values()) for m, mm in by_month.items()}
    failed = set((account_map.get("creative_summary") or {}).get("failed_months") or [])
    max_spend = max((v for m, v in month_spend.items() if m not in failed), default=0)
    material_months = sorted(m for m in by_month if m not in failed
                             and month_spend[m] >= 0.10 * max_spend and month_ev[m] > 0)
    if len(material_months) < 2:
        return f"{HEADER}\n\nNot enough material monthly history for an attribution.\n"

    recent = material_months[-1]
    # Baseline = best (lowest) blended CPA month at scale, excluding the recent month.
    def cpa_of(m):
        c, _s, _e = _blended_cpa(by_month[m])
        return c if c else float("inf")
    baseline = min([m for m in material_months if m != recent], key=cpa_of)

    cpa0, S0, E0ev = _blended_cpa(by_month[baseline])
    cpa1, S1, _ = _blended_cpa(by_month[recent])
    if not cpa0 or not cpa1 or not S0 or not S1:
        return f"{HEADER}\n\nInsufficient spend/events in the baseline or recent month to attribute.\n"

    # Efficiency e = events per spend; aggregate Eff = total events / total spend.
    Eff0 = E0ev / S0

    m0, m1 = by_month[baseline], by_month[recent]
    ads = set(m0) | set(m1)
    within = between = cross = entry = exit_ = 0.0
    n_common = n_entry = n_exit = 0
    for ad in ads:
        s0, e0 = m0.get(ad, {}).get("spend", 0.0), m0.get(ad, {}).get("ev", 0.0)
        s1, e1 = m1.get(ad, {}).get("spend", 0.0), m1.get(ad, {}).get("ev", 0.0)
        w0, w1 = (s0 / S0), (s1 / S1)
        ei0 = (e0 / s0) if s0 else 0.0
        ei1 = (e1 / s1) if s1 else 0.0
        if s0 > 0 and s1 > 0:
            n_common += 1
            within += w0 * (ei1 - ei0)
            between += (w1 - w0) * (ei0 - Eff0)
            cross += (w1 - w0) * (ei1 - ei0)
        elif s1 > 0:  # entry
            n_entry += 1
            entry += w1 * (ei1 - Eff0)
        elif s0 > 0:  # exit
            n_exit += 1
            exit_ += w0 * (ei0 - Eff0)
    # FHK identity: dEff = within + between + cross + entry - exit_
    reallocation = between + cross  # combine the two reallocation terms for readability

    # For CPA = 1 / efficiency, the exact conversion factor is
    # -1 / (Eff0 * Eff1). This also preserves offsets when blended CPA is flat.
    dCPA = cpa1 - cpa0
    scale = -cpa0 * cpa1
    comp_cpa = {
        "Within-ad efficiency change": within * scale,
        "Mix shift and its interaction with within-ad change": reallocation * scale,
        "Ad entry": entry * scale,
        "Ad exit": (-exit_) * scale,
    }

    arrow = "up" if dCPA > 0 else ("down" if dCPA < 0 else "flat")
    lines = [
        f"Blended {label} CPA moved from {fmt_money(cpa0, currency)} ({baseline}, best at scale) "
        f"to {fmt_money(cpa1, currency)} ({recent}), {arrow} {fmt_money(abs(dCPA), currency)}. "
        f"Matched on ad_id across {n_common} continuing ads, {n_entry} entering and {n_exit} exiting. "
        "Ads without spend in a comparison month are excluded from that month.",
        "Each source's contribution to that change (positive pushed CPA up, negative pulled it down):",
    ]
    latest_spend_month = max([m for m in by_month if month_spend[m] > 0] + list(failed))
    if recent != latest_spend_month:
        lines.insert(1, f"The latest month with spend ({latest_spend_month}) did not qualify for the comparison.")
    # Sort by absolute CPA impact, descending.
    ordered = sorted(comp_cpa.items(), key=lambda kv: (-abs(kv[1]), kv[0]))
    body_rows = [[k, ("+" if v >= 0 else "-") + fmt_money(abs(v), currency)] for k, v in ordered]
    table = md_table(["Source", "Contribution to CPA change"], body_rows)

    # Headline read: the dominant source (only meaningful when CPA actually moved up).
    if dCPA > 0:
        top_k = max(comp_cpa, key=comp_cpa.get)
        lines.append(f"Largest contribution to the increase: **{top_k}**.")
    elif dCPA < 0:
        lines.append("Blended CPA improved over the window; no degradation to attribute.")

    return f"{HEADER}\n\n" + "\n".join(lines) + "\n\n" + table + "\n"


def _render_roas(account_map) -> str:
    """The same shift-share on ROAS. Efficiency is value per spend, so the parts add up to the ROAS change directly."""
    title = "### ROAS movement attribution"
    rows = account_map.get("data", {}).get("insights_per_ad_monthly") or []
    ptype = value_mode(account_map)["purchase_type"] or purchase_type(rows)
    if not rows or not ptype:
        return f"{title}\n\nNo per-ad purchase value in this data pull, so ROAS movement cannot be attributed.\n"
    by_month = defaultdict(lambda: defaultdict(lambda: {"spend": 0.0, "val": 0.0, "purchases": 0.0}))
    for r in rows:
        m, ad = (r.get("date_start") or r.get("month") or "")[:7], r.get("ad_id")
        if not m or not ad:
            continue
        cell = by_month[m][ad]
        cell["spend"] += float(r.get("spend") or 0)
        cell["val"] += get_purchase_value(r, ptype)
        cell["purchases"] += get_purchases(r, ptype)
    by_month = {month: {ad: cell for ad, cell in ads.items() if cell["spend"] > 0}
                for month, ads in by_month.items()}
    purchases = {month: sum(c["purchases"] for c in ads.values()) for month, ads in by_month.items()}
    spend = {m: sum(c["spend"] for c in mm.values()) for m, mm in by_month.items()}
    value = {m: sum(c["val"] for c in mm.values()) for m, mm in by_month.items()}
    failed = set((account_map.get("creative_summary") or {}).get("failed_months") or [])
    max_spend = max((v for m, v in spend.items() if m not in failed), default=0)
    # Require material spend and at least 30 matching purchases.
    material = sorted(m for m in by_month if m not in failed
                      and spend[m] >= 0.10 * max_spend and value[m] > 0 and purchases[m] >= 30)
    if len(material) < 2:
        return (f"{title}\n\nNot enough months with real spend and at least 30 purchases to attribute a ROAS "
                "change.\n")
    recent = material[-1]
    baseline = max([m for m in material if m != recent], key=lambda m: value[m] / spend[m])
    S0, S1 = spend[baseline], spend[recent]
    R0, R1 = value[baseline] / S0, value[recent] / S1
    m0, m1 = by_month[baseline], by_month[recent]
    within = realloc = entry = exit_ = 0.0
    n_common = n_entry = n_exit = 0
    for ad in set(m0) | set(m1):
        s0, v0 = m0.get(ad, {}).get("spend", 0.0), m0.get(ad, {}).get("val", 0.0)
        s1, v1 = m1.get(ad, {}).get("spend", 0.0), m1.get(ad, {}).get("val", 0.0)
        w0, w1 = s0 / S0, s1 / S1
        r0, r1 = (v0 / s0 if s0 else 0.0), (v1 / s1 if s1 else 0.0)
        if s0 > 0 and s1 > 0:
            n_common += 1
            within += w0 * (r1 - r0)
            realloc += (w1 - w0) * (r0 - R0) + (w1 - w0) * (r1 - r0)
        elif s1 > 0:
            n_entry += 1
            entry += w1 * (r1 - R0)
        elif s0 > 0:
            n_exit += 1
            exit_ += w0 * (r0 - R0)
    comp = {
        "Within-ad change (same ads, different return)": within,
        "Mix shift and its interaction with within-ad change": realloc,
        "Ad entry": entry,
        "Ad exit": -exit_,
    }
    d = R1 - R0
    arrow = "down" if d < 0 else ("up" if d > 0 else "flat")
    lines = [
        f"ROAS moved from {R0:.2f} ({baseline}, best at scale) to {R1:.2f} ({recent}), {arrow} {abs(d):.2f}. "
        f"Matched on ad_id across {n_common} continuing ads, {n_entry} entering and {n_exit} exiting. "
        "Ads without spend in a comparison month are excluded from that month.",
        "Each source's contribution to that change, in ROAS points (negative pulled ROAS down):",
    ]
    latest_spend_month = max([m for m in by_month if spend[m] > 0] + list(failed))
    if recent != latest_spend_month:
        lines.insert(1, f"The latest month with spend ({latest_spend_month}) did not qualify for the comparison.")
    if n_common == 0:
        lines.append("The months had zero ad IDs in common. The entry term compares the full later ad mix "
                     "with the baseline ad mix.")
    ordered = sorted(comp.items(), key=lambda kv: (-abs(kv[1]), kv[0]))
    table = md_table(["Source", "Contribution to ROAS change"], [[k, "0.00" if abs(v) < 0.005 else f"{v:+.2f}"] for k, v in ordered])
    if d < 0:
        worst = min(comp, key=comp.get)
        lines.append(f"Largest contribution to the decline: **{worst}**.")
    else:
        lines.append("ROAS held or improved over the window; no decline to attribute.")
    return f"{title}\n\n" + "\n".join(lines) + "\n\n" + table + "\n"


def render(account_map):
    out = _render_cpa(account_map)
    if value_mode(account_map)["on"]:
        out += "\n" + _render_roas(account_map)
    return out
