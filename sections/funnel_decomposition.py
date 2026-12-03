"""Funnel-efficiency decomposition over time.

Decomposes the monthly CPA of the account's DETECTED primary conversion event
into its multiplicative factors:

    primary_CPA = (CPM / 1000) x (1 / CTR) x (1 / install_rate) x (1 / install_to_event)

so a rising CPA (and a dropping graduation bar) can be attributed to a specific
funnel step (media cost, click-through, click->install, or install->conversion)
instead of guessed. Applies to app-promotion funnels with a post-install
conversion event (trial / subscription / purchase / registration). Web funnels
with no install step fall back to a not-applicable note.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from sections._helpers import md_table, fmt_money, DASH  # noqa: E402
from sections._funnel import INSTALL_EVENTS, get_funnel_spec  # noqa: E402

CLICK_EVENTS = ["link_click"]


def _sum_events(items, names):
    total = 0.0
    for it in items or []:
        if it.get("action_type") in names:
            total += float(it.get("value") or 0)
    return total


def _monthly(account_map, event):
    rows = []
    for r in account_map.get("data", {}).get("insights_lifetime_monthly") or []:
        actions = r.get("actions") or []
        conv = r.get("conversions") or []
        rows.append({
            "m": (r.get("date_start") or r.get("month") or "")[:7],
            "spend": float(r.get("spend") or 0),
            "impr": float(r.get("impressions") or 0),
            "clk": _sum_events(actions, CLICK_EVENTS),
            "inst": _sum_events(actions, INSTALL_EVENTS),
            "tr": _sum_events(conv, [event]) or _sum_events(actions, [event]),
        })
    return rows


def _factors(r):
    cpm = 1000 * r["spend"] / r["impr"] if r["impr"] else 0
    ctr = r["clk"] / r["impr"] if r["impr"] else 0
    instr = r["inst"] / r["clk"] if r["clk"] else 0
    i2t = r["tr"] / r["inst"] if r["inst"] else 0
    tcpa = r["spend"] / r["tr"] if r["tr"] else 0
    return cpm, ctr, instr, i2t, tcpa


def _render_cpa(account_map):
    spec = get_funnel_spec(account_map)
    pe = spec.get("primary_event")
    label = spec.get("primary_label") or "conversion"
    rank = spec.get("primary_rank") or 0
    title = f"## Funnel-efficiency decomposition (why {label} CPA moves)"

    # Needs a post-install conversion event (rank >= 2) and an install step.
    if not pe or rank < 2:
        return f"{title}\n\nNo post-install conversion event detected; decomposition not applicable.\n"
    if not spec.get("has_installs"):
        return f"{title}\n\nAccount has no app-install events (web funnel); the install-based decomposition is not applicable.\n"

    rows = [r for r in _monthly(account_map, pe) if r["spend"] > 0 and r["impr"] > 0]
    if len(rows) < 3:
        return f"{title}\n\nNot enough monthly history for a decomposition.\n"
    currency = account_map.get("account_meta", {}).get("currency") or "USD"

    disp = []
    for r in rows:
        cpm, ctr, instr, i2t, tcpa = _factors(r)
        disp.append([r["m"], fmt_money(cpm, currency), f"{ctr*100:.2f}%",
                     f"{instr*100:.1f}%", f"{i2t*100:.1f}%",
                     fmt_money(tcpa, currency) if tcpa else DASH])
    table = md_table(["Month", "CPM", "CTR", "Install rate (clk->inst)", f"Install->{label}", f"{label.capitalize()} CPA"], disp)

    # Diagnosis: baseline = best (lowest) CPA among material-spend months; recent = latest.
    max_spend = max(r["spend"] for r in rows)
    material = [r for r in rows if r["spend"] >= 0.10 * max_spend and r["tr"] > 0]
    if len(material) < 2:
        return f"{title}\n\n{table}\n\nNot enough material-spend months to diagnose a trend.\n"
    recent = material[-1]
    baseline = min(material, key=lambda r: r["spend"] / r["tr"])
    if baseline["m"] == recent["m"]:
        return f"{title}\n\n{table}\n\n{label.capitalize()} CPA is at or near its best at scale ({recent['m']}); no degradation to attribute.\n"

    bcpm, bctr, binstr, bi2t, btcpa = _factors(baseline)
    rcpm, rctr, rinstr, ri2t, rtcpa = _factors(recent)

    def safe(a, b):
        return (a / b) if b else 0.0

    contrib = {
        "CPM": safe(rcpm, bcpm),
        "CTR": safe(bctr, rctr),                 # inverse: lower CTR raises CPA
        "Install rate": safe(binstr, rinstr),    # inverse
        f"Install->{label}": safe(bi2t, ri2t),   # inverse
    }
    overall = safe(rtcpa, btcpa)
    drivers = sorted(contrib.items(), key=lambda x: (-x[1], x[0]))
    top = [k for k, v in drivers if v >= 1.10]
    cpm_word = "rose" if contrib["CPM"] >= 1.05 else ("fell" if contrib["CPM"] <= 0.95 else "held roughly flat")

    lines = [
        f"{label.capitalize()} CPA moved from {fmt_money(btcpa, currency)} ({baseline['m']}, best at scale) "
        f"to {fmt_money(rtcpa, currency)} ({recent['m']}), x{overall:.2f}.",
        f"Multiplicative contribution to that change (>1.0 pushed {label} CPA up; product approximates the overall move):",
    ]
    bullets = [f"- {k}: x{v:.2f}" for k, v in drivers]
    if top:
        lines.append(f"Dominant driver(s): {', '.join(top)}. Media cost (CPM) {cpm_word}.")
        if top == ["CPM"]:
            lines.append(f"Read: rising {label} CPA is an auction/media-cost issue, not a creative one.")
        else:
            lines.append(f"Read: rising {label} CPA is driven by top-of-funnel creative efficiency "
                         "(CTR = hook strength; install rate = ad-to-store-page intent), not media cost. "
                         "This is a creative/message lever and gates the graduation bar.")
    else:
        lines.append("No single dominant driver (all factors within +/-10%).")
    return f"{title}\n\n{table}\n\n" + "\n".join(lines) + "\n\n" + "\n".join(bullets) + "\n"


def render(account_map):
    out = _render_cpa(account_map)
    from sections._funnel import value_mode
    if value_mode(account_map)["on"]:
        out += ("\nThis account reports purchase value, so the matching decomposition for ROAS (average order "
                "value, conversion rate, link CTR and CPM) is under **Revenue and ROAS: What moved ROAS**.\n")
    return out
