"""Revenue and ROAS: the value view of the account.

Only renders numbers when Meta reports purchase conversion value. ROAS here is
Meta-attributed purchase value divided by spend. Refunds, lifetime value and
anything that happens after the purchase are not in this data.

`facts()` is the single source other sections (TL;DR, recommendations,
hypotheses) read, so they can never disagree with the tables here.
"""
import math

from sections._helpers import md_table, fmt_money, fmt_pct, fmt_int, fmt_pct_delta, DASH
from sections._funnel import value_mode
from _shared import get_purchase_value, get_purchases

HEADER = "## Revenue and ROAS"
# How each lever reads mid-sentence.
LEVER_WORDS = {"Average order value": "average order value",
               "Conversion rate (purchases / link clicks)": "conversion rate", "Link CTR": "link CTR", "CPM": "CPM"}
LOW_VOLUME = 30
LEVERS = [("Average order value", "aov", True), ("Conversion rate (purchases / link clicks)", "cvr", True),
          ("Link CTR", "ctr", True), ("CPM", "cpm", False)]


def _f(v):
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def _x(v):
    return DASH if v is None else f"{v:.2f}"


def _next(mo):
    y, mth = int(mo[:4]), int(mo[5:7])
    return f"{y + (mth == 12)}-{(mth % 12) + 1:02d}"


def _month(r, ptype):
    spend, impr = _f(r.get("spend")), _f(r.get("impressions"))
    clicks = _f(r.get("inline_link_clicks"))
    value, purchases = get_purchase_value(r, ptype), get_purchases(r, ptype)
    return {"month": (r.get("month") or r.get("date_start") or "")[:7], "spend": spend, "value": value,
            "purchases": purchases, "impressions": impr, "clicks": clicks,
            "roas": value / spend if spend else None,
            "aov": value / purchases if purchases else None,
            "cvr": purchases / clicks if clicks else None,
            "ctr": clicks / impr if impr else None,
            "cpm": spend / impr * 1000 if impr else None}


def monthly_rows(account_map: dict, ptype) -> list[dict]:
    """Up to 12 months, starting where value reporting starts (earlier months are unknown, not zero)."""
    monthly = sorted((account_map.get("data") or {}).get("insights_lifetime_monthly") or [],
                     key=lambda r: r.get("month") or "")
    rows = [_month(r, ptype) for r in monthly][-12:]
    first_value = next((i for i, m in enumerate(rows) if m["value"] > 0), 0)
    return rows[first_value:]


def decomposition(rows: list[dict]):
    """(base, last, moves, biggest) for the ROAS change, or None. moves are signed log effects on ROAS."""
    rows_spend = [m for m in rows if m["spend"] > 0]
    full = [m for m in rows_spend if all(m[k] for k in ("roas", "aov", "cvr", "ctr", "cpm"))]
    if len(full) < 2:
        return None
    spends = sorted(m["spend"] for m in full)
    median = spends[len(spends) // 2]
    base = next((m for m in full[:-1] if m["spend"] >= median * 0.5), None)
    if not base:
        return None
    last = full[-1]
    moves = {name: math.log(last[k] / base[k]) * (1 if up else -1) for name, k, up in LEVERS}
    biggest = max(moves, key=lambda n: abs(moves[n]))
    # The driver is the largest lever pushing the SAME way ROAS moved. The biggest
    # lever overall can point the other way (CTR down while ROAS still rose).
    fell = last["roas"] < base["roas"]
    same_way = {n: v for n, v in moves.items() if (v < 0) == fell and abs(v) > 0.005}
    driver = (min(same_way, key=same_way.get) if fell else max(same_way, key=same_way.get)) if same_way else None
    return {"base": base, "last": last, "moves": moves, "biggest": biggest, "fell": fell, "driver": driver,
            "latest_dropped": rows_spend[-1]["month"] if last is not rows_spend[-1] else None}


def campaign_rows(account_map: dict, ptype):
    """Latest-month campaigns with spend share, revenue share, ROAS and a note. Returns (month, acct_roas, rows)."""
    reach = (account_map.get("data") or {}).get("reach_monthly") or {}
    camp = (reach.get("campaign") or []) if isinstance(reach, dict) else []
    if not camp:
        return None
    last_month = max(r.get("month") or "" for r in camp)
    cr = [dict(_month(r, ptype), name=r.get("campaign_name") or "") for r in camp
          if r.get("month") == last_month and _f(r.get("spend")) > 0]
    S, V = sum(c["spend"] for c in cr), sum(c["value"] for c in cr)
    if not (S and V):
        return None
    acct = V / S
    P = sum(c["purchases"] for c in cr)
    cost_per_purchase = S / P if P else None
    cr.sort(key=lambda c: -c["spend"])
    for c in cr:
        c["share"], c["value_share"], c["note"] = c["spend"] / S, c["value"] / V, ""
        if not c["purchases"]:
            # No purchases: only call it out once it has spent several purchases' worth.
            big = cost_per_purchase and c["spend"] >= 3 * cost_per_purchase and c["share"] >= 0.1
            c["note"] = "large spend, no purchases" if big else "low volume"
        elif c["purchases"] < LOW_VOLUME:
            c["note"] = "low volume"
        elif c["share"] >= 0.1 and c["roas"] < acct * 0.7:
            c["note"] = "large spend, below-account ROAS"
        elif c["roas"] > acct * 1.3 and c["share"] < 0.15:
            c["note"] = "above-account ROAS, small budget"
    return last_month, acct, cr


def facts(account_map: dict) -> dict:
    """Everything the summary sections need about ROAS. {"on": False} for cost-per-event accounts."""
    vm = value_mode(account_map)
    if not vm["on"]:
        return {"on": False}
    ptype = vm["purchase_type"]
    rows = monthly_rows(account_map, ptype)
    with_spend = [m for m in rows if m["spend"] > 0]

    def roas_of(ms):
        s = sum(m["spend"] for m in ms)
        return sum(m["value"] for m in ms) / s if s else None

    recent, prior = with_spend[-3:], with_spend[-6:-3]
    if len(prior) < 3:
        prior = []          # not a full three months to compare with
    out = {"on": True, "purchase_type": ptype, "recent_months": [m["month"] for m in recent],
           "recent_roas": roas_of(recent), "prior_roas": roas_of(prior) if prior else None,
           "prior_months": [m["month"] for m in prior],
           "recent_purchases": sum(m["purchases"] for m in recent), "decomposition": decomposition(rows),
           "campaigns": campaign_rows(account_map, ptype), "marginal": None}
    # A budget increase worth a headline: at least 20% more spend, and it must be the
    # latest month pair (an increase from many months ago is not a current finding).
    if len(with_spend) >= 2:
        prev, m = with_spend[-2], with_spend[-1]
        if _next(prev["month"]) == m["month"] and m["spend"] >= prev["spend"] * 1.20:
            dv, ds = m["value"] - prev["value"], m["spend"] - prev["spend"]
            out["marginal"] = {"month": m["month"], "prev": prev["month"], "value": dv / ds, "average": m["roas"],
                               "revenue_fell": dv < 0,
                               "low_volume": min(m["purchases"], prev["purchases"]) < LOW_VOLUME}
    out["spend_traps"] = ((account_map.get("creative_summary") or {}).get("value") or {}).get("spend_traps") or []
    return out


def render(account_map: dict) -> str:
    vm = value_mode(account_map)
    ptype = vm["purchase_type"]
    currency = (account_map.get("account_meta") or {}).get("currency") or "USD"
    if not vm["on"]:
        if vm["value"] > 0:
            return (f"{HEADER}\n\nMeta reports {fmt_money(vm['value'], currency)} of purchase value against "
                    f"{fmt_money(vm['spend'], currency)} of spend over the latest {vm['months']} months with spend. "
                    "That is under 10% of spend, which is too little to audit on ROAS: either purchase value is not "
                    "being sent to Meta for most purchases, or returns in this window are very low. This account is "
                    "audited on cost per event. If you sell at different price points, check value reporting "
                    "first.\n")
        return (f"{HEADER}\n\nMeta reports no purchase conversion value for this account, so it is audited on cost "
                "per event only. If you sell at different price points, check that purchase value is being sent "
                "to Meta.\n")
    rows = monthly_rows(account_map, ptype)
    out = [HEADER, "",
           f"Purchase value as Meta attributes it (`{ptype}`), divided by spend. Refunds and lifetime value are "
           "not in this data. Each ad set is counted on its own attribution setting, as in Ads Manager: see "
           "Attribution for the settings in use and the same results under each window.", ""]
    if vm["months_with_value"] < 2:
        out += ["Purchase value appears in only one month so far, so there is no trend to read yet.", ""]
    if any(m["value"] > 0 and not m["purchases"] for m in rows):
        out += ["Meta reports purchase value without a matching purchase count in some months, so average order "
                "value and conversion rate cannot be computed for them.", ""]

    # Trend with marginal ROAS (only between consecutive calendar months)
    table, prev = [], None
    for m in rows:
        marg = DASH
        if prev and prev["spend"] > 0 and _next(prev["month"]) == m["month"] and m["spend"] > prev["spend"] * 1.05:
            dv, ds = m["value"] - prev["value"], m["spend"] - prev["spend"]
            marg = _x(dv / ds) if dv > 0 else "revenue fell" if dv < 0 else "no added revenue"
            if min(m["purchases"], prev["purchases"]) < LOW_VOLUME:
                marg += " (low volume)"
        low = " (low volume)" if m["purchases"] < LOW_VOLUME else ""
        table.append([m["month"], fmt_money(m["spend"], currency), fmt_money(m["value"], currency),
                      (_x(m["roas"]) + low) if m["roas"] is not None else DASH, fmt_int(m["purchases"]),
                      fmt_money(m["aov"], currency) if m["aov"] else DASH, marg])
        prev = m
    out += ["### ROAS by month", "",
            md_table(["Month", "Spend", "Purchase value", "ROAS", "Purchases", "Average order value",
                      "Marginal ROAS vs prior month"], table), "",
            "Marginal ROAS is added purchase value divided by added spend, shown when spend rose more than 5% on "
            f"the month before. It is what the extra budget returned. Months with fewer than {LOW_VOLUME} purchases "
            "are marked low volume.", ""]

    d = decomposition(rows)
    if d:
        base, last = d["base"], d["last"]
        fmts = {"aov": lambda v: fmt_money(v, currency), "cvr": lambda v: fmt_pct(v * 100, 2),
                "ctr": lambda v: fmt_pct(v * 100, 2), "cpm": lambda v: fmt_money(v, currency)}
        trows = []
        for name, k, _up in LEVERS:
            e = d["moves"][name]
            trows.append([name, fmts[k](base[k]), fmts[k](last[k]), fmt_pct_delta(base[k], last[k]),
                          "lifts ROAS" if e > 0.005 else "drags ROAS" if e < -0.005 else "flat"])
        trows.append(["**ROAS**", _x(base["roas"]), _x(last["roas"]), fmt_pct_delta(base["roas"], last["roas"]), ""])
        out += [f"### What moved ROAS ({base['month']} to {last['month']})", "",
                md_table(["Lever", base["month"], last["month"], "Change", "Effect"], trows), "",
                "ROAS = average order value x conversion rate x link CTR x 1000 / CPM, so the four levers "
                f"account for the whole change. The largest was **{d['biggest']}**"
                + (" (it helped)." if d["moves"][d["biggest"]] > 0 else " (it hurt)."), "",
                f"{base['month']} is the earliest month in this table with at least half the median spend. "
                "If that is many months back, part of the change is seasonal.", ""]
        if d["latest_dropped"]:
            out += [f"The latest month ({d['latest_dropped']}) has no purchases, so the comparison ends at "
                    f"{last['month']}.", ""]
        if last["purchases"] < LOW_VOLUME or base["purchases"] < LOW_VOLUME:
            out += [f"One of these months has fewer than {LOW_VOLUME} purchases: treat the split as directional.", ""]

    cc = campaign_rows(account_map, ptype)
    if cc:
        last_month, acct, cr = cc
        trows = [[c["name"][:55], fmt_money(c["spend"], currency), fmt_pct(c["share"] * 100, 0),
                  fmt_pct(c["value_share"] * 100, 0), _x(c["roas"]), fmt_int(c["purchases"]), c["note"]]
                 for c in cr[:8]]
        out += [f"### Where spend sits vs where revenue comes from ({last_month})", "",
                f"Account ROAS in {last_month}: {_x(acct)}.", "",
                md_table(["Campaign", "Spend", "Share of spend", "Share of revenue", "ROAS", "Purchases", ""],
                         trows), "",
                "iOS app campaigns can report little or no purchase value to Meta. A low ROAS on an iOS "
                "campaign may be a reporting gap, not a weak campaign.", ""]

    v = (account_map.get("creative_summary") or {}).get("value")
    if v and v.get("value"):
        mo = v["months"]
        out += [f"### Creative: spend vs revenue ({mo[0]} to {mo[-1]})", "",
                md_table(["Tier", "# ads", "Share of spend", "Share of revenue"],
                         [[c["tier"], c["ads"],
                           fmt_pct(c["spend_share"] * 100, 0) if c["spend_share"] is not None else DASH,
                           fmt_pct(c["value_share"] * 100, 0) if c["value_share"] is not None else DASH]
                          for c in v["concentration"]]), ""]
        frows = [[f, fmt_money(x["spend"], currency), fmt_money(x["value"], currency),
                  _x(x["value"] / x["spend"]) if x["spend"] else DASH]
                 for f, x in v["by_format"].items() if x["spend"]]
        out += [md_table(["Format", "Spend", "Purchase value", "ROAS"], frows), ""]
        if v.get("spend_traps"):
            out += [f"Ads holding at least 2% of spend at under half the ROAS of these ads over this window "
                    f"({_x(v.get('window_roas'))}), with enough spend or purchases to trust the read:", "",
                    md_table(["Ad", "Spend", "Purchases", "ROAS"],
                             [[tr["name"][:55], fmt_money(tr["spend"], currency), fmt_int(tr["purchases"]),
                               _x(tr["roas"])] for tr in v["spend_traps"]]), ""]
    return "\n".join(out) + "\n"
