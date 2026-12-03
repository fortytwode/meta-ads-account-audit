"""Auto-generated hypothesis ledger.

Each anomaly becomes a hypothesis. Each multi-objective account gets a
graduation-rate hypothesis. Each track with primary_event=None gets a
data-clarity hypothesis. Verdicts: Pending / Accepted / Rejected based on
data thresholds.
"""
from sections._helpers import md_table, fmt_pct


def render(account_map: dict) -> str:
    anomalies = account_map.get("anomalies") or []
    objectives = account_map.get("objectives") or []
    naming = account_map.get("naming_convention", {}).get("ads", {})

    header = "## Hypothesis ledger"

    hypotheses = []
    h_idx = 1

    # --- Anomaly-driven hypotheses ---
    for a in sorted(anomalies, key=lambda x: -abs(x.get("magnitude_pct") or 0))[:5]:
        metric = a.get("metric", "?")
        period = a.get("start_month", "?")
        direction = a.get("direction", "?")
        mag = a.get("magnitude_pct")
        h = {
            "id": f"H{h_idx}",
            "claim": f"The {metric} {direction} shift of {fmt_pct(mag)} in {period} reflects a real regime change, not measurement noise.",
            "verdict": "Pending",
            "rationale": "Auto-detected via z-score / threshold-change. Verify with the team that no SDK / event-config / attribution-window change happened in the window.",
        }
        hypotheses.append(h)
        h_idx += 1

    # --- Track-data-clarity hypotheses ---
    unmapped_tracks = [o for o in objectives if not o.get("primary_event")]
    if unmapped_tracks:
        track_names = ", ".join(o["track_id"] for o in unmapped_tracks[:3])
        h = {
            "id": f"H{h_idx}",
            "claim": f"The {len(unmapped_tracks)} track(s) with `custom_event_type=OTHER` ({track_names}) are running on a defined custom event the team can name.",
            "verdict": "Pending",
            "rationale": "Skill could not map to a known primary event. Confirm with team to add to the mapping; otherwise these tracks are dark from an audit perspective.",
        }
        hypotheses.append(h)
        h_idx += 1

    # --- Graduation-rate hypothesis (multi-track) ---
    from sections.graduation import _track_event_rank
    ranked = [(o, _track_event_rank(o)) for o in objectives if _track_event_rank(o) > 0]
    ranks = sorted({r for _, r in ranked})
    if len(ranks) >= 2:
        h = {
            "id": f"H{h_idx}",
            "claim": (
                "The cheap-event -> expensive-event creative graduation pipeline is producing "
                "the team's intended hand-off rate."
            ),
            "verdict": "Pending",
            "rationale": "See Graduation tracing section for measured rate. Compare against the team's stated target.",
        }
        hypotheses.append(h)
        h_idx += 1

    # --- Sub-noise share hypothesis ---
    velocity = account_map.get("velocity_threshold") or {}
    floor = velocity.get("events_per_day_floor", 0.5)
    h = {
        "id": f"H{h_idx}",
        "claim": (
            f"All currently-active ad sets producing < {floor} primary events/day are deliberate "
            "tests / audience experiments, not accidental waste."
        ),
        "verdict": "Pending",
        "rationale": "See Sub-noise inventory section for line items. Each row needs human kill / keep / investigate.",
    }
    hypotheses.append(h)
    h_idx += 1

    # --- Budget fragmentation hypothesis (auto-verdict from budget concentration) ---
    # Reuse the same effective-budget logic as the budget_concentration section
    # so the hypothesis verdict and the section's headline never disagree.
    from sections.budget_concentration import _per_campaign_effective_budget
    from _shared import currency_offset
    from collections import defaultdict as _dd
    import statistics as _stats

    campaigns_meta = account_map.get("data", {}).get("campaigns_meta") or []
    adsets_meta = account_map.get("data", {}).get("adsets_meta") or []
    active_camps = [c for c in campaigns_meta if c.get("effective_status") == "ACTIVE"]
    active_camp_ids = {c["id"] for c in active_camps}
    adsets_by_camp = _dd(list)
    for a in adsets_meta:
        if a.get("effective_status") == "ACTIVE" and a.get("campaign_id") in active_camp_ids:
            adsets_by_camp[a["campaign_id"]].append(a)
    median_cpa = velocity.get("median_cpa")
    target_eps = velocity.get("meaningful_scope_target", 3.0)
    currency = account_map.get("account_meta", {}).get("currency") or "USD"
    offset = currency_offset(currency)
    budgets = []
    for c in active_camps:
        b = _per_campaign_effective_budget(c, adsets_by_camp.get(c["id"], []), offset)
        if b is not None:
            budgets.append(b)
    if budgets and median_cpa and target_eps:
        from sections._helpers import fmt_money as _fmt_money
        median_b = _stats.median(budgets)
        floor_b = float(median_cpa) * target_eps
        below_2x = sum(1 for b in budgets if b < 2 * floor_b)
        share_below_2x = below_2x / len(budgets)
        # Claim: "HAS comfortable buffer". If most campaigns sit BELOW 2x, the claim is FALSE.
        if share_below_2x >= 0.5:
            verdict = "Rejected"
            rationale = (
                f"Fragmentation flag: {below_2x} of {len(budgets)} active campaigns "
                f"({share_below_2x*100:.0f}%) sit below 2x the meaningful-scope floor "
                f"(median per-campaign budget {_fmt_money(median_b, currency)}/day vs floor "
                f"{_fmt_money(floor_b, currency)}/day). See Budget concentration section."
            )
        else:
            verdict = "Accepted"
            rationale = (
                f"{len(budgets) - below_2x} of {len(budgets)} active campaigns sit at or above 2x "
                f"the meaningful-scope floor. Most cells have headroom."
            )
    else:
        verdict = "Pending"
        rationale = "Insufficient data to compute (no daily budgets or no median CPA)."
    h = {
        "id": f"H{h_idx}",
        "claim": "Per-campaign budget allocation has comfortable buffer (>=2x) above the meaningful-scope-CPA-implied floor.",
        "verdict": verdict,
        "rationale": rationale,
    }
    hypotheses.append(h)
    h_idx += 1

    # --- Naming-convention hypothesis (when low confidence) ---
    if naming.get("confidence") == "low":
        h = {
            "id": f"H{h_idx}",
            "claim": "Ad-naming convention is intentionally free-form, not a tracking gap.",
            "verdict": "Rejected" if naming.get("match_rate", 0) < 0.3 else "Pending",
            "rationale": (
                f"Match rate is {naming.get('match_rate', 0):.0%}; "
                "low confidence parsing limits per-creator and format-mix analysis. "
                "Recommend codifying a naming convention to unlock cross-cut analysis."
            ),
        }
        hypotheses.append(h)
        h_idx += 1

    # Value accounts: hypotheses about ROAS lead the ledger.
    from sections import roas as _roas
    rf = _roas.facts(account_map)
    if rf["on"]:
        value_h = []
        d = rf["decomposition"]
        if d and d["driver"]:
            direction = "fall" if d["fell"] else "rise"
            value_h.append({
                "claim": (f"The ROAS {direction} from {d['base']['roas']:.2f} ({d['base']['month']}) to "
                          f"{d['last']['roas']:.2f} ({d['last']['month']}) is driven mainly by {_roas.LEVER_WORDS[d['driver']]}."),
                "verdict": "Pending",
                "rationale": ("Largest lever moving the same way as ROAS in the decomposition. Confirm with one check: hold the "
                              "other three levers at their base-month values and see how much of the change remains."),
            })
        cc = rf["campaigns"]
        if cc:
            month, acct, rows = cc
            weak = [c for c in rows if c["note"] in ("large spend, below-account ROAS", "large spend, no purchases")]
            if weak:
                c = weak[0]
                value_h.append({
                    "claim": (f"The low ROAS on the campaign holding {c['share'] * 100:.0f}% of {month} spend "
                              f"({c['roas']:.2f} against {acct:.2f}) is real, not a reporting gap."),
                    "verdict": "Pending",
                    "rationale": ("iOS app campaigns can report little purchase value to Meta. Compare the campaign's "
                                  "purchases with your own order data for the same dates before acting."),
                })
        mg = rf["marginal"]
        if mg and mg["average"]:
            ratio = mg["value"] / mg["average"]
            # One month pair: reject only on a clear shortfall, accept only inside a band.
            verdict = ("Pending" if mg["low_volume"] else "Rejected" if ratio < 0.7
                       else "Accepted" if ratio <= 1.3 else "Pending")
            value_h.append({
                "claim": "Added budget returns about the same per dollar as the existing budget.",
                "verdict": verdict,
                "rationale": (f"From {mg['prev']} to {mg['month']} "
                              + ("spend rose and revenue fell, " if mg["revenue_fell"]
                                 else "spend rose and revenue did not, " if mg["value"] <= 0
                                 else f"each added dollar returned {mg['value']:.2f}, ")
                              + f"against an average ROAS of {mg['average']:.2f}."
                              + (" Low volume: directional only." if mg["low_volume"] else "")),
            })
        hypotheses = value_h + hypotheses
        for i, h in enumerate(hypotheses, 1):
            h["id"] = f"H{i}"

    if not hypotheses:
        return f"{header}\n\nNo hypotheses generated.\n"

    intro = (
        f"{len(hypotheses)} auto-generated hypotheses. Most start as **Pending** "
        "until the team confirms or rejects each one. Verdicts inform the synthesis "
        "and recommendations sections above."
    )

    rows = [[h["id"], h["claim"], h["verdict"], h["rationale"]] for h in hypotheses]
    table = md_table(["#", "Claim", "Verdict", "Rationale"], rows)
    return f"{header}\n\n{intro}\n\n{table}\n"
