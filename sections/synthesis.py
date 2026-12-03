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
        line = f"**ROAS {rf['recent_roas']:.2f}** over {ms[0]} to {ms[-1]}"
        if rf["prior_roas"] is not None:
            pm = rf["prior_months"]
            line += f" (it was {rf['prior_roas']:.2f} over {pm[0]} to {pm[-1]})"
        line += "."
        d = rf["decomposition"]
        if d and d["driver"]:
            line += (f" ROAS {'fell' if d['fell'] else 'rose'} from {d['base']['roas']:.2f} ({d['base']['month']}) to "
                     f"{d['last']['roas']:.2f} ({d['last']['month']}), mainly through {_roas.LEVER_WORDS[d['driver']]}.")
        if rf["recent_purchases"] < 30:
            line += " Fewer than 30 purchases in this window: directional only."
        bullets.insert(0, line)
        mg = rf["marginal"]
        if mg and not mg["low_volume"] and mg["average"]:
            if mg["value"] <= 0:
                what = "came with lower revenue" if mg["revenue_fell"] else "added no revenue"
                bullets.insert(1, f"**The latest budget increase ({mg['prev']} to {mg['month']}) {what}.** "
                                  f"Average ROAS that month was {mg['average']:.2f}.")
            elif mg["value"] < mg["average"] * 0.7:
                bullets.insert(1, f"**Each added dollar from {mg['prev']} to {mg['month']} returned "
                                  f"{mg['value']:.2f}**, against an average ROAS of {mg['average']:.2f} that month.")

    from sections import attribution as _attr
    if _attr.is_mixed(account_map):
        top = _attr.settings_in_use(account_map)[:2]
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
            f"Confirm the actual conversion event for the {len(unmapped)} track(s) with "
            "`custom_event_type=OTHER`. Without that, those tracks are dark from an audit perspective."
        )

    # ROAS-led recommendations for value accounts go first.
    from sections import roas as _roas
    rf = _roas.facts(account_map)
    if rf["on"]:
        value_recs = []
        cc = rf["campaigns"]
        if cc:
            month, acct, rows = cc
            weak = [c for c in rows if c["note"] in ("large spend, below-account ROAS", "large spend, no purchases")]
            strong = [c for c in rows if c["note"] == "above-account ROAS, small budget"]
            for c in weak[:2]:
                value_recs.append(
                    f"Review **{c['name'][:60]}**: {c['share'] * 100:.0f}% of {month} spend at ROAS {c['roas']:.2f}, "
                    f"against {acct:.2f} for the account. If it is an iOS app campaign, check whether purchase value "
                    "is reported for it before cutting.")
            for c in strong[:1]:
                value_recs.append(
                    f"Test more budget on **{c['name'][:60]}**: ROAS {c['roas']:.2f} against {acct:.2f} for the "
                    f"account, on {c['share'] * 100:.0f}% of {month} spend. Raise in steps and watch marginal ROAS.")
        mg = rf["marginal"]
        if mg and not mg["low_volume"] and mg["average"] and mg["value"] < mg["average"] * 0.7:
            got = ("came with lower revenue" if mg["revenue_fell"] else "added no revenue" if mg["value"] <= 0
                   else f"returned {mg['value']:.2f} per added dollar")
            value_recs.append(
                f"Hold further budget increases until marginal ROAS recovers: the {mg['prev']} to {mg['month']} "
                f"increase {got}, against an average ROAS of {mg['average']:.2f}.")
        if rf["spend_traps"]:
            proven = all(tr["purchases"] >= 30 for tr in rf["spend_traps"])
            value_recs.append(
                f"{'Cut or rework' if proven else 'Review'} the {len(rf['spend_traps'])} ad(s) holding at least 2% "
                "of spend at under half the window's ROAS (listed under Revenue and ROAS)."
                + ("" if proven else " Some have few purchases, so confirm before cutting."))
        d = rf["decomposition"]
        if d and d["fell"] and d["driver"]:
            fix = {"Average order value": "check discounting, product mix and which offers the ads lead with",
                   "Conversion rate (purchases / link clicks)": "check what happens after the click: landing page, "
                                                                "price, checkout and stock",
                   "Link CTR": "refresh creative: fewer people are clicking",
                   "CPM": "check audience and placement mix: impressions cost more"}[d["driver"]]
            value_recs.append(
                f"ROAS fell mainly through {_roas.LEVER_WORDS[d['driver']]} ({d['base']['month']} to {d['last']['month']}): {fix}.")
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
            f"For tracks with `custom_event_type=OTHER` ({len(unmapped)} of {len(objectives)} total), "
            "what is the actual conversion event being optimized?"
        )

    # Sub/Trial > 100% style anomaly: only meaningful when the funnel HAS a trial step
    # (the "subscribe includes no-trial direct purchases" narrative assumes a trial exists).
    trial_in_funnel = any(o.get("primary_event") in TRIAL_EVENTS for o in objectives)
    monthly = account_map.get("data", {}).get("insights_lifetime_monthly") or []
    if monthly and trial_in_funnel:
        from _shared import get_action, get_conversion
        sub_to_trial_high = False
        for r in monthly:
            trials = sum(get_conversion(r.get("conversions", []), n) for n in ("start_trial_total", "start_trial"))
            subs = sum(get_conversion(r.get("conversions", []), n) for n in ("subscribe_total", "subscribe"))
            if trials > 0 and subs > trials * 1.5:
                sub_to_trial_high = True
                break
        if sub_to_trial_high:
            qs.append(
                "Subscribe-event count exceeds trial-event count by > 50% in some months. "
                "Most likely the subscribe event includes direct purchases (no-trial flow). "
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
         else "cost per event (purchase value not reported, or under 10% of spend)"],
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
