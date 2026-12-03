"""Revenue and ROAS: the value view of the account.

Only renders numbers when Meta reports purchase conversion value. ROAS here is
Meta-attributed purchase value divided by spend. Refunds, lifetime value and
anything that happens after the purchase are not in this data.
"""
import math

from sections._helpers import md_table, fmt_money, fmt_pct, fmt_int, fmt_pct_delta, DASH
from _shared import get_purchase_value, get_purchases
from sections._funnel import value_mode

HEADER = "## Revenue and ROAS"
LOW_VOLUME = 30


def _f(v):
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def _x(v):
    return DASH if v is None else f"{v:.2f}"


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


def render(account_map: dict) -> str:
    data = account_map.get("data") or {}
    monthly = sorted(data.get("insights_lifetime_monthly") or [], key=lambda r: r.get("month") or "")
    vm = value_mode(account_map)
    ptype = vm["purchase_type"]
    currency = (account_map.get("account_meta") or {}).get("currency") or "USD"
    if not vm["on"]:
        if vm["value"] > 0:
            return (f"{HEADER}\n\nMeta reports {fmt_money(vm['value'], currency)} of purchase value against "
                    f"{fmt_money(vm['spend'], currency)} of spend over the latest {vm['months']} months with spend. "
                    "That is too little to audit on ROAS: purchase value is probably not being sent to Meta for most "
                    "purchases. This account is audited on cost per event. If you sell at different price points, "
                    "fix value reporting first.\n")
        return (f"{HEADER}\n\nMeta reports no purchase conversion value for this account, so it is audited on cost "
                "per event only. If you sell at different price points, check that purchase value is being sent "
                "to Meta.\n")
    rows = [_month(r, ptype) for r in monthly][-12:]
    out = [HEADER, "",
           f"Purchase value as Meta attributes it (`{ptype}`), divided by spend. Refunds and lifetime value are "
           "not in this data.", ""]

    # Trend with marginal ROAS
    table, prev = [], None
    for m in rows:
        marg = DASH
        if prev and m["spend"] > prev["spend"] * 1.05:
            dv, ds = m["value"] - prev["value"], m["spend"] - prev["spend"]
            marg = _x(dv / ds) if dv > 0 else "no added revenue"
        low = " (low volume)" if 0 < m["purchases"] < LOW_VOLUME else ""
        table.append([m["month"], fmt_money(m["spend"], currency), fmt_money(m["value"], currency),
                      _x(m["roas"]) + (low if m["roas"] is not None else ""), fmt_int(m["purchases"]),
                      fmt_money(m["aov"], currency) if m["aov"] else DASH, marg])
        prev = m
    out += ["### ROAS by month", "",
            md_table(["Month", "Spend", "Purchase value", "ROAS", "Purchases", "Average order value",
                      "Marginal ROAS vs prior month"], table), "",
            "Marginal ROAS is added purchase value divided by added spend, shown when spend rose more than 5%. "
            "It is what the extra budget returned.", ""]

    # Decomposition: earliest month with material spend vs the latest
    rows_spend = [m for m in rows if m["spend"] > 0]
    full = [m for m in rows_spend if all(m[k] for k in ("roas", "aov", "cvr", "ctr", "cpm"))]
    if len(full) >= 2:
        spends = sorted(m["spend"] for m in full)
        median = spends[len(spends) // 2]
        base = next((m for m in full[:-1] if m["spend"] >= median * 0.5), None)
        last = full[-1]
        if base:
            levers = [("Average order value", "aov", True, lambda v: fmt_money(v, currency)),
                      ("Conversion rate (purchases / link clicks)", "cvr", True, lambda v: fmt_pct(v * 100, 2)),
                      ("Link CTR", "ctr", True, lambda v: fmt_pct(v * 100, 2)),
                      ("CPM", "cpm", False, lambda v: fmt_money(v, currency))]
            trows, moves = [], {}
            for name, k, up_is_good, fmt in levers:
                effect = math.log(last[k] / base[k]) * (1 if up_is_good else -1)
                moves[name] = effect
                trows.append([name, fmt(base[k]), fmt(last[k]), fmt_pct_delta(base[k], last[k]),
                              "lifts ROAS" if effect > 0.005 else "drags ROAS" if effect < -0.005 else "flat"])
            trows.append(["**ROAS**", _x(base["roas"]), _x(last["roas"]), fmt_pct_delta(base["roas"], last["roas"]), ""])
            biggest = max(moves, key=lambda n: abs(moves[n]))
            out += [f"### What moved ROAS ({base['month']} to {last['month']})", "",
                    md_table(["Lever", base["month"], last["month"], "Change", "Effect"], trows), "",
                    "ROAS = average order value x conversion rate x link CTR x 1000 / CPM, so the four levers "
                    f"account for the whole change. The largest was **{biggest}**"
                    + (" (it helped)." if moves[biggest] > 0 else " (it hurt)."), ""]
            if last["purchases"] < LOW_VOLUME or base["purchases"] < LOW_VOLUME:
                out += [f"One of these months has fewer than {LOW_VOLUME} purchases: treat the split as directional.", ""]

    # Campaigns: spend share vs revenue share, latest complete month
    reach = data.get("reach_monthly") or {}
    camp = reach.get("campaign") or [] if isinstance(reach, dict) else []
    if camp:
        last_month = max(r.get("month") or "" for r in camp)
        cr = [dict(_month(r, ptype), name=r.get("campaign_name") or "") for r in camp
              if r.get("month") == last_month and _f(r.get("spend")) > 0]
        S, V = sum(c["spend"] for c in cr), sum(c["value"] for c in cr)
        if S and V:
            acct = V / S
            cr.sort(key=lambda c: -c["spend"])
            trows = []
            for c in cr[:8]:
                note = ""
                if c["purchases"] and c["purchases"] < LOW_VOLUME:
                    note = "low volume"
                elif c["roas"] and c["spend"] / S >= 0.1 and c["roas"] < acct * 0.7:
                    note = "large spend, below-account ROAS"
                elif c["roas"] and c["roas"] > acct * 1.3 and c["spend"] / S < 0.15:
                    note = "above-account ROAS, small budget"
                trows.append([c["name"][:55], fmt_money(c["spend"], currency), fmt_pct(c["spend"] / S * 100, 0),
                              fmt_pct(c["value"] / V * 100, 0), _x(c["roas"]), fmt_int(c["purchases"]), note])
            out += [f"### Where spend sits vs where revenue comes from ({last_month})", "",
                    f"Account ROAS in {last_month}: {_x(acct)}.", "",
                    md_table(["Campaign", "Spend", "Share of spend", "Share of revenue", "ROAS", "Purchases", ""],
                             trows), ""]

    # Creative: concentration, format, spend traps
    v = (account_map.get("creative_summary") or {}).get("value")
    if v and v.get("value"):
        mo = v["months"]
        out += [f"### Creative: spend vs revenue ({mo[0]} to {mo[-1]})", "",
                md_table(["Tier", "# ads", "Share of spend", "Share of revenue"],
                         [[c["tier"], c["ads"],
                           fmt_pct(c["spend_share"] * 100, 0) if c["spend_share"] is not None else DASH,
                           fmt_pct(c["value_share"] * 100, 0) if c["value_share"] is not None else DASH]
                          for c in v["concentration"]]), ""]
        frows = [[f, fmt_money(d["spend"], currency), fmt_money(d["value"], currency),
                  _x(d["value"] / d["spend"]) if d["spend"] else DASH]
                 for f, d in v["by_format"].items() if d["spend"]]
        out += [md_table(["Format", "Spend", "Purchase value", "ROAS"], frows), ""]
        if v.get("spend_traps"):
            out += ["Ads holding at least 2% of spend at under half the account's ROAS:", "",
                    md_table(["Ad", "Spend", "Purchases", "ROAS"],
                             [[t["name"][:55], fmt_money(t["spend"], currency), fmt_int(t["purchases"]),
                               _x(t["roas"]) + (" (low volume)" if t["purchases"] < LOW_VOLUME else "")]
                              for t in v["spend_traps"]]), ""]
    return "\n".join(out) + "\n"
