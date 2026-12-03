"""TL;DR + Recommendations DRAFT + Open questions + Methodology.

Pure summarization over the account_map. Recommendations are pattern-based
drafts marked DRAFT for human review.
"""
from sections._helpers import md_table, fmt_money, fmt_int, fmt_pct, DASH
from sections._funnel import event_rank, TRIAL_EVENTS


def _tldr(account_map: dict) -> str:
    objectives = account_map.get("objectives") or []
    anomalies = account_map.get("anomalies") or []
    velocity = account_map.get("velocity_threshold") or {}
    currency = account_map.get("account_meta", {}).get("currency") or "USD"

    bullets = []

    if objectives:
        n_tracks = len(objectives)
        total_30d = sum(o.get("total_spend_30d", 0) for o in objectives)
        bullets.append(
            f"**{n_tracks} optimization track(s) detected** with combined 30d spend "
            f"{fmt_money(total_30d, currency)}. Top track: `{objectives[0]['track_id']}` "
            f"({fmt_money(objectives[0].get('total_spend_30d', 0), currency)}, "
            f"primary event `{objectives[0].get('primary_event') or 'unknown'}`)."
        )

    if anomalies:
        up_count = sum(1 for a in anomalies if a.get("direction") == "up")
        down_count = sum(1 for a in anomalies if a.get("direction") == "down")
        bullets.append(
            f"**{len(anomalies)} regime shifts detected** across the lifetime window "
            f"({up_count} up / {down_count} down). See Regime shifts section."
        )

    if velocity:
        bullets.append(
            f"**Meaningful-scope threshold (per-account)**: ≥ {velocity.get('meaningful_scope_target', 3)} events/day; "
            f"sub-noise floor < {velocity.get('events_per_day_floor', 0.5)} events/day "
            f"(median active CPA {fmt_money(velocity.get('median_cpa'), currency)})."
        )

    naming = account_map.get("naming_convention", {}).get("ads", {})
    bullets.append(
        f"**Naming convention confidence**: ads `{naming.get('confidence', 'unknown')}` "
        f"(match rate {naming.get('match_rate', 0)*100:.0f}%)."
    )

    # Value accounts lead with ROAS: put it first.
    from sections import roas as _roas
    rf = _roas.facts(account_map)
    if rf["on"] and rf["recent_roas"] is not None:
        ms = rf["recent_months"]
        line = f"**ROAS {rf['recent_roas']:.2f}** across {len(ms)} month(s) with spend ({ms[0]} to {ms[-1]})"
        if rf["prior_roas"] is not None:
            pm = rf["prior_months"]
            line += f" (it was {rf['prior_roas']:.2f} over {pm[0]} to {pm[-1]})"
        line += "."
        d = rf["decomposition"]
        if d and d["driver"] and not d["latest_dropped"] and not d["low_volume"]:
            line += (f" ROAS {'fell' if d['fell'] else 'rose'} from {d['base']['roas']:.2f} ({d['base']['month']}) to "
                     f"{d['last']['roas']:.2f} ({d['last']['month']}), with the largest factor in that direction being {_roas.LEVER_WORDS[d['driver']]}.")
        if rf["recent_purchases"] < 30:
            line += " Fewer than 30 purchases in this window: directional only."
        bullets.insert(0, line)
        mg = rf["marginal"]
        if mg and not mg["low_volume"] and mg["value"] < mg["average"] * 0.7:
            bullets.insert(1, f"From {mg['prev']} to {mg['month']}, "
                              f"**purchase value changed by {mg['value']:+.2f} per unit of added spend**. "
                              f"The later month had average ROAS of {mg['average']:.2f}.")

    from sections import attribution as _attr
    if _attr.is_mixed(account_map):
        top = [s for s in _attr.settings_in_use(account_map)
               if s["label"] != _attr.UNKNOWN_SETTING][:2]
        bullets.append(
            f"**Mixed attribution settings**: {top[0]['label']} on {top[0]['share'] * 100:.0f}% of spend, "
            f"{top[1]['label']} on {top[1]['share'] * 100:.0f}%. Compare campaigns only where the setting matches "
            "(see Attribution)."
        )

    return "## TL;DR\n\n" + "\n".join(f"- {b}" for b in bullets) + "\n"


def _recommendations(account_map: dict) -> str:
    """Pattern-based recommendation drafts. Always marked DRAFT for human review."""
    recs = []
    objectives = account_map.get("objectives") or []
    anomalies = account_map.get("anomalies") or []

    # Sub-noise share heuristic
    # Heuristic: if sub-noise inventory section will show ad sets, recommend targeted cleanup.
    # We don't compute sub-noise here (that's the inventory section's job), so this is a generic prompt.
    recs.append(
        "Review the **Sub-noise inventory** below. For each row marked `audit-cut test` or "
        "`older winning-creatives wave`, decide kill / keep / investigate before next "
        "cycle. Targeted cleanup, not blanket."
    )

    # Multi-track graduation: ≥2 distinct event ranks means a cheap->expensive
    # graduation pipeline exists (event-agnostic: install->trial, install->purchase, etc.).
    ranks = sorted({event_rank(o.get("primary_event")) for o in objectives if event_rank(o.get("primary_event"))})
    if len(ranks) >= 2:
        recs.append(
            "Confirm the cheap-event -> expensive-event creative graduation rate (see Graduation tracing) "
            "matches the team's stated target. If lower, examine cheap-track promotion criteria."
        )

    # Anomaly-driven
    if anomalies:
        critical = [a for a in anomalies if abs(a.get("magnitude_pct") or 0) > 100]
        if critical:
            top = critical[0]
            recs.append(
                f"Investigate the **{top.get('metric')} {top.get('direction')} {fmt_pct(top.get('magnitude_pct'))}** "
                f"regime shift starting {top.get('start_month')}. "
                "Cross-check with team for SDK / event-config / attribution-window changes in the window."
            )

    # Naming convention low confidence
    naming = account_map.get("naming_convention", {}).get("ads", {})
    if naming.get("confidence") == "low":
        recs.append(
            "**Codify an ad-naming convention**. Current free-form names limit per-creator "
            "and format-mix analysis (see Creative section)."
        )

    # Tracks with unknown primary event
    unmapped = [o for o in objectives if not o.get("primary_event")]
    if unmapped:
        recs.append(
            f"Confirm the actual conversion event for the {len(unmapped)} track(s) whose optimization event could not be mapped."
        )

    # ROAS-led recommendations for value accounts go first.
    from sections import roas as _roas
    rf = _roas.facts(account_map)
    if rf["on"]:
        value_recs = []
        cc = rf["campaigns"]
        if cc:
            month, acct, rows = cc
            for c in _roas.weak_campaigns(rows)[:2]:
                value_recs.append(
                    f"Review purchase reporting for **{c['name'][:60]}**, which held "
                    f"{c['share'] * 100:.0f}% of the campaign rows' spend in {month}. "
                    "Reconcile order counts and value with first-party data and check the attribution settings.")
            strong = next((c for c in rows if c["note"] == "above campaign-set ROAS, small spend share"
                           and c["benchmark_comparable"]), None)
            if strong:
                value_recs.append(
                    f"Check whether **{strong['name'][:60]}** is a candidate for a controlled budget test. "
                    f"Reported ROAS was {strong['roas']:.2f} against {acct:.2f} across campaign rows, "
                    f"on {strong['share'] * 100:.0f}% of {month} spend. "
                    "Verify comparable attribution, purchase reporting and the target ROAS before changing spend.")
        mg = rf["marginal"]
        if mg and not mg["low_volume"] and mg["value"] < mg["average"] * 0.7:
            value_recs.append(
                f"Investigate the purchase-value shortfall relative to added spend from {mg['prev']} to "
                f"{mg['month']}. Check campaign mix, seasonality and attribution before changing budgets. "
                "Use a controlled test to estimate the return from additional budget.")
        if rf["spend_traps"]:
            value_recs.append(
                f"Review the {len(rf['spend_traps'])} ad(s) holding at least 2% of spend at under half "
                "the window's reported ROAS. Check purchase-value coverage and attribution before changing delivery.")
        d = rf["decomposition"]
        if d and d["fell"] and d["driver"] and not d["latest_dropped"] and not d["low_volume"]:
            fix = {"Average order value": "check discounting, product mix and the offers shown in the ads",
                   "Conversion rate (purchases / link clicks)": "check purchase tracking, audience mix and checkout",
                   "Link CTR": "check creative, audience and placement mix",
                   "CPM": "check audience and placement mix"}[d["driver"]]
            value_recs.append(
                f"Investigate {_roas.LEVER_WORDS[d['driver']]} "
                f"({d['base']['month']} to {d['last']['month']}), the largest factor contributing to the "
                f"observed ROAS decline. Start by checking the metrics underlying it: {fix}.")
        recs = value_recs + recs

    intro = (
        "Pattern-matched draft. **Each recommendation is a starting point for human review**, "
        "not a final answer. Validate against the team's stated workflow before shipping."
    )
    body = "\n".join(f"{i}. {r}" for i, r in enumerate(recs, 1)) if recs else "_No recommendations triggered._"
    return f"## Recommendations (DRAFT)\n\n{intro}\n\n{body}\n"


def _open_questions(account_map: dict) -> str:
    qs = []
    objectives = account_map.get("objectives") or []

    unmapped = [o for o in objectives if not o.get("primary_event")]
    if unmapped:
        qs.append(
            f"For tracks with unmapped optimization events ({len(unmapped)} of {len(objectives)} total), "
            "what is the actual conversion event being optimized?"
        )

    # Sub/Trial > 100% style anomaly: only meaningful when the funnel HAS a trial step
    # (the "subscribe includes no-trial direct purchases" narrative assumes a trial exists).
    trial_in_funnel = any(o.get("primary_event") in TRIAL_EVENTS for o in objectives)
    monthly = account_map.get("data", {}).get("insights_lifetime_monthly") or []
    if monthly and trial_in_funnel:
        from _shared import get_event_value
        from sections._funnel import SUB_EVENTS
        sub_to_trial_high = False
        for r in monthly:
            trials = next((v for v in (get_event_value(r, e) for e in TRIAL_EVENTS) if v > 0), 0)
            subs = next((v for v in (get_event_value(r, e) for e in SUB_EVENTS) if v > 0), 0)
            if trials > 0 and subs > trials * 1.5:
                sub_to_trial_high = True
                break
        if sub_to_trial_high:
            qs.append(
                "Subscribe-event count exceeds trial-event count by > 50% in some months. "
                "Check for direct purchases, event definitions and attribution differences. "
                "Confirm what the subscribe event captures."
            )

    # Recent campaign-creation cadence is high
    campaigns_meta = account_map.get("data", {}).get("campaigns_meta") or []
    if len(campaigns_meta) > 200:
        qs.append(
            f"The account has {len(campaigns_meta)} total campaigns over the visible window. "
            "Is this a deliberate test-and-pause workflow, or has campaign-launch cadence "
            "outpaced creative-refresh hygiene?"
        )

    if not qs:
        return "## Open questions for the team\n\n_No open questions auto-generated._\n"
    body = "\n".join(f"{i}. {q}" for i, q in enumerate(qs, 1))
    return f"## Open questions for the team\n\n{body}\n"


def _vm_on(account_map: dict) -> bool:
    from sections._funnel import value_mode
    return value_mode(account_map)["on"]


def _methodology(account_map: dict) -> str:
    naming_ad = account_map.get("naming_convention", {}).get("ads", {})
    naming_camp = account_map.get("naming_convention", {}).get("campaigns", {})
    velocity = account_map.get("velocity_threshold") or {}
    rows = [
        ["Account ID", account_map.get("ad_account_id", DASH)],
        ["Currency", account_map.get("account_meta", {}).get("currency", DASH)],
        ["Audit date", account_map.get("audit_date", DASH)],
        ["Lifetime window", f"{account_map.get('window', {}).get('lifetime_months', '?')} months"],
        ["Account age", f"{account_map.get('window', {}).get('account_age_months', '?')} months"],
        [
            "Meta insights cap",
            (
                f"truncated at {account_map.get('window', {}).get('meta_insights_month_cap', '?')} months"
                if account_map.get("window", {}).get("truncated_by_meta_insights_cap")
                else "not truncated"
            ),
        ],
        ["Attribution basis", "each ad set's own attribution setting (as in Ads Manager); see Attribution"],
        ["Audited on", "ROAS and cost per event (purchase value is reported)" if _vm_on(account_map)
         else "cost per event (insufficient purchase-value signals for ROAS)"],
        ["Per-objective window", "12 months"],
        ["Per-campaign / per-adset window", "90 days"],
        ["Structure-over-time window", "120 days, daily ad-set-level delivery rows"],
        ["Per-ad window", "30 days"],
        ["Activities window", "skipped (Meta activities endpoint unstable on this account)"],
        ["Naming confidence (ads)", f"{naming_ad.get('confidence', '?')} (rate {naming_ad.get('match_rate', 0)*100:.0f}%)"],
        ["Naming confidence (campaigns)", f"{naming_camp.get('confidence', '?')} (rate {naming_camp.get('match_rate', 0)*100:.0f}%)"],
        ["Velocity threshold derivation", velocity.get("rationale", DASH)],
        ["Skill", "account-structure-audit (B2C app funnels: trial / subscription / purchase / install, non-interactive)"],
    ]
    return "## Methodology\n\n" + md_table(["Item", "Value"], rows) + "\n"


def render_top(account_map: dict) -> str:
    """Sections that go ABOVE the data sections (TL;DR + Recommendations)."""
    parts = [_tldr(account_map), _recommendations(account_map)]
    return "\n---\n\n".join(parts)


def render_bottom(account_map: dict) -> str:
    """Sections that go AT THE END (Open questions + Methodology)."""
    parts = [_open_questions(account_map), _methodology(account_map)]
    return "\n---\n\n".join(parts)
