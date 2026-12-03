"""Creative graduation tracing.

Two complementary views:

1. **Cross-track** (multi-track accounts): traces ad-name overlap across
   optimization tracks of different event-rank (e.g. install-opt -> trial-opt)
   to detect creatives that graduated from a cheap event to an expensive one.

2. **Testing -> Scaling** (any account with a Testing/Scaling campaign split,
   incl. single-track accounts): traces concepts from testing campaigns to
   scaling campaigns, month by month, with graduation rate, lag, and the
   trial CPA of graduated concepts. Trial CPA is the graduation metric of
   record here: the subscribe event lags the trial by the trial length, so it
   cannot gate the promotion decision.
"""
import re
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from _shared import get_event_value, get_purchase_value, purchase_type  # noqa: E402
from sections._helpers import md_table, fmt_money, DASH  # noqa: E402
from sections._funnel import EVENT_RANK, TRIAL_EVENTS, get_funnel_spec  # noqa: E402

HEADER = "## Graduation tracing (creative lineage)"

# --- base-concept normalization (shared by the test->scale view) ---
_DATE = re.compile(r"\d{1,4}([._-]\d{1,4}){1,3}")
_WEEK = re.compile(r"\bweek\s*\d+\b", re.I)
_SUFFIX = re.compile(
    r"\b(scale|scaling|scaled|android|ios|us|uk|eu|two|three|one|four|copy|final|new|old|v\d+|var\d*|variant)\b",
    re.I,
)


def _base_concept(name: str) -> str:
    n = (name or "").lower()
    n = re.sub(r"[^a-z0-9]+", " ", n)   # punctuation/underscores/en-dashes -> space first
    n = _WEEK.sub(" ", n)               # now \bweek\d+\b boundaries resolve
    n = _SUFFIX.sub(" ", n)
    n = re.sub(r"\b\d{1,4}\b", " ", n)  # drop standalone number tokens (dates, variant nums)
    return re.sub(r"\s+", " ", n).strip()


def _track_event_rank(track: dict) -> int:
    pe = track.get("primary_event")
    return EVENT_RANK.get(pe, 0)


def _cross_track_block(account_map: dict) -> str:
    """Cross-track graduation body (no header), or a not-applicable note."""
    objectives = account_map.get("objectives") or []
    per_ad_30d = account_map.get("data", {}).get("insights_per_ad_30d") or []
    adsets_meta = account_map.get("data", {}).get("adsets_meta") or []
    campaigns_meta = account_map.get("data", {}).get("campaigns_meta") or []
    currency = account_map.get("account_meta", {}).get("currency") or "USD"

    ranked_tracks = [(t, _track_event_rank(t)) for t in objectives if _track_event_rank(t) > 0]
    if len(ranked_tracks) < 2:
        return "Single optimization track, cross-track graduation not applicable."
    ranks = sorted({r for _, r in ranked_tracks})
    if len(ranks) < 2:
        return "All detected tracks share the same primary event rank, cross-track graduation not applicable."

    cheap_rank = ranks[0]
    expensive_ranks = ranks[1:]

    camp_obj = {c["id"]: c.get("objective", "UNKNOWN") for c in campaigns_meta}
    adset_to_track: dict[str, tuple] = {}
    for a in adsets_meta:
        og = a.get("optimization_goal") or "UNKNOWN"
        po = a.get("promoted_object") or {}
        ce = po.get("custom_event_type") if isinstance(po, dict) else None
        adset_to_track[a["id"]] = (camp_obj.get(a.get("campaign_id"), "UNKNOWN"), og, ce)

    by_name: dict[str, dict[int, dict]] = defaultdict(lambda: defaultdict(lambda: {"spend": 0.0, "count": 0}))
    track_rank_lookup = {(t["objective"], t["optimization_goal"], t.get("custom_event_type")): _track_event_rank(t)
                         for t in objectives}
    for r in per_ad_30d:
        track_key = adset_to_track.get(r.get("adset_id"))
        if not track_key:
            continue
        rank = track_rank_lookup.get(track_key, 0)
        if rank == 0:
            continue
        ad_name = (r.get("ad_name") or "").strip()
        spend = float(r.get("spend") or 0)
        if not ad_name or spend <= 0:
            continue
        by_name[ad_name][rank]["spend"] += spend
        by_name[ad_name][rank]["count"] += 1

    cheap_creatives = {n: v[cheap_rank] for n, v in by_name.items() if cheap_rank in v}
    if not cheap_creatives:
        return "No creatives in the cheap-event track, cross-track graduation not applicable."

    graduated = [
        (n, v[cheap_rank], {er: v[er] for er in expensive_ranks if er in v})
        for n, v in by_name.items()
        if cheap_rank in v and any(er in v for er in expensive_ranks)
    ]
    graduation_rate = len(graduated) / len(cheap_creatives)
    intro = (
        "### Cross-track graduation\n\n"
        f"Cheap-event track (rank {cheap_rank}): {len(cheap_creatives)} distinct ad names. "
        f"{len(graduated)} ({graduation_rate*100:.0f}%) also appear in higher-event tracks (ranks {expensive_ranks})."
    )
    graduated_sorted = sorted(graduated, key=lambda g: (-sum(v["spend"] for v in g[2].values()), g[0]))[:10]
    rows = []
    for name, cheap_v, expensive_vs in graduated_sorted:
        exp_total = sum(v["spend"] for v in expensive_vs.values())
        scale = (exp_total / cheap_v["spend"]) if cheap_v["spend"] > 0 else None
        rows.append([name[:60], fmt_money(cheap_v["spend"], currency),
                     fmt_money(exp_total, currency), f"{scale:.1f}x" if scale else DASH])
    table = md_table(["Creative (ad name)", "Cheap-track spend (30d)", "Expensive-track spend (30d)", "Scale factor"], rows)
    return f"{intro}\n\n{table}"


def _test_to_scale_block(account_map: dict) -> str:
    """Month-by-month testing -> scaling graduation for accounts with that campaign split."""
    data = account_map.get("data", {})
    currency = account_map.get("account_meta", {}).get("currency") or "USD"
    camps = {c["id"]: (c.get("name") or "") for c in data.get("campaigns_meta") or []}

    def ctype(cid):
        n = camps.get(cid, "").lower()
        if re.search(r"\bscal(?:e|ed|ing)\b", n.replace("_", " ")):
            return "scaling"
        if re.search(r"\btest(?:s|ing)?\b", n.replace("_", " ")):
            return "testing"
        return "other"

    campaign_types = {ctype(cid) for cid in camps}
    if not {"testing", "scaling"} <= campaign_types:
        return ""

    test_first, scale_first = {}, {}
    for a in data.get("ads_meta") or []:
        ct = ctype(a.get("campaign_id"))
        if ct == "other":
            continue
        bc = _base_concept(a.get("name"))
        created = (a.get("created_time") or "")[:10]
        if not bc or not created:
            continue
        store = test_first if ct == "testing" else scale_first
        if bc not in store or created < store[bc]:
            store[bc] = created
    if not test_first and not scale_first:
        return ""

    tested = set(test_first)
    graduated = {bc for bc in tested & scale_first.keys() if scale_first[bc] >= test_first[bc]}
    grad_rate = (len(graduated) / len(tested) * 100) if tested else 0.0

    tb, gb = defaultdict(int), defaultdict(int)
    for created in test_first.values():
        tb[created[:7]] += 1
    for bc in graduated:
        gb[scale_first[bc][:7]] += 1
    months = sorted(tb.keys() | gb.keys())
    month_table = md_table(["Month", "New concepts tested", "Graduated to scaling"],
                           [[m, str(tb[m]), str(gb[m])] for m in months])

    # Primary-event CPA (the graduation metric) for graduated concepts, from scaling ads.
    # Uses the DETECTED primary optimization event, not a hardcoded trial event.
    spec = get_funnel_spec(account_map)
    primary_event = spec.get("primary_event")
    label = spec.get("primary_label") or "conversion"
    from sections._funnel import value_mode
    show_value = value_mode(account_map)["on"]
    ptype = purchase_type(data.get("insights_per_ad_30d") or []) if show_value else None
    value_by = defaultdict(float)
    spend_by, events_by = defaultdict(float), defaultdict(float)
    for r in data.get("insights_per_ad_30d") or []:
        if ctype(r.get("campaign_id")) != "scaling":
            continue
        bc = _base_concept(r.get("ad_name"))
        if bc not in graduated:
            continue
        spend_by[bc] += float(r.get("spend") or 0)
        if primary_event:
            events_by[bc] += get_event_value(r, primary_event)
        value_by[bc] += get_purchase_value(r, ptype)

    grad_rows = []
    # Secondary sort key (concept name) makes the cutoff deterministic across runs
    # when concepts tie on spend (e.g. zero-spend graduations).
    for bc in sorted(graduated, key=lambda x: (-spend_by.get(x, 0), x))[:15]:
        sp, ev = spend_by.get(bc, 0), events_by.get(bc, 0)
        tm, sm = test_first[bc][:7], scale_first[bc][:7]
        lag = DASH
        if tm != DASH and sm != DASH and sm >= tm:
            lag = f"{(int(sm[:4])*12+int(sm[5:7])) - (int(tm[:4])*12+int(tm[5:7]))}mo"
        grad_rows.append([bc[:40], tm, sm, lag, fmt_money(sp / ev, currency) if ev else DASH]
                         + ([f"{value_by.get(bc, 0) / sp:.2f}" if sp and ptype else DASH] if show_value else []))
    grad_table = md_table(
        ["Graduated concept", "First tested", "Graduated", "Lag", f"{label.capitalize()} CPA (30d, scaling)"]
        + (["ROAS (30d, scaling)"] if show_value else []),
        grad_rows,
    )

    if primary_event in TRIAL_EVENTS:
        metric_note = ("Trial CPA is the graduation metric of record: the subscribe event "
                       "lags the trial by the trial length, so it cannot gate the promotion decision.")
    else:
        metric_note = (f"{label.capitalize()} CPA (the account's primary optimization event) "
                       "is the graduation metric of record.")
    intro = (
        "### Testing -> Scaling graduation (month by month)\n\n"
        f"**{len(tested)} concepts tested, {len(graduated)} graduated to a scaling campaign "
        f"({grad_rate:.0f}%).** {metric_note} Concepts matched "
        "by normalized base name. A concept qualifies when its first recorded scaling ad was created "
        "on or after its first recorded testing ad."
    )
    return f"{intro}\n\n{month_table}\n\n{grad_table}"


def _trajectory_graduation_block(account_map: dict) -> str:
    """Graduation via spend trajectory for accounts without a
    Testing/Scaling campaign naming split. A concept 'graduates' when its monthly
    spend crosses a scale threshold (75th pct of concept-month spend). Uses per-ad
    monthly history; returns '' when that is unavailable.
    """
    data = account_map.get("data", {})
    rows = data.get("insights_per_ad_monthly") or []
    if not rows:
        return ""
    failed = (account_map.get("creative_summary") or {}).get("failed_months") or []
    if failed:
        return ("### Graduation by spend trajectory\n\n"
                f"Per-ad delivery history is incomplete for {', '.join(failed)}.")
    spec = get_funnel_spec(account_map)
    pe = spec.get("primary_event")
    label = spec.get("primary_label") or "conversion"
    currency = account_map.get("account_meta", {}).get("currency") or "USD"

    # concept -> month -> {spend, ev}
    from sections._funnel import value_mode
    show_value = value_mode(account_map)["on"]
    ptype = purchase_type(rows) if show_value else None
    cm = defaultdict(lambda: defaultdict(lambda: {"spend": 0.0, "ev": 0.0, "val": 0.0}))
    for r in rows:
        bc = _base_concept(r.get("ad_name"))
        month = (r.get("date_start") or r.get("month") or "")[:7]
        if not bc or not month:
            continue
        cell = cm[bc][month]
        cell["spend"] += float(r.get("spend") or 0)
        cell["ev"] += get_event_value(r, pe) if pe else 0.0
        cell["val"] += get_purchase_value(r, ptype)

    spends = [c["spend"] for concept in cm.values() for c in concept.values() if c["spend"] > 0]
    if len(spends) < 4:
        return ""
    spends.sort()
    scale_threshold = spends[int(len(spends) * 0.75)]  # 75th percentile concept-month spend

    test_first, scale_first = {}, {}
    spend_at_scale, ev_at_scale = defaultdict(float), defaultdict(float)
    val_at_scale = defaultdict(float)
    for bc, months in cm.items():
        for m in sorted(months):
            if months[m]["spend"] <= 0:
                continue
            if bc not in test_first:
                test_first[bc] = m
            if months[m]["spend"] >= scale_threshold:
                if bc not in scale_first:
                    scale_first[bc] = m
                spend_at_scale[bc] += months[m]["spend"]
                ev_at_scale[bc] += months[m]["ev"]
                val_at_scale[bc] += months[m]["val"]

    tested = set(test_first)
    graduated = set(scale_first)
    if not tested or not graduated:
        return ""
    grad_rate = len(graduated) / len(tested) * 100

    months = sorted({m for d in (test_first, scale_first) for m in d.values()})
    tb, gb = defaultdict(int), defaultdict(int)
    for m in test_first.values():
        tb[m] += 1
    for m in scale_first.values():
        gb[m] += 1
    month_table = md_table(["Month", "Concepts with first observed spend", "Reached scale"],
                           [[m, str(tb[m]), str(gb[m])] for m in months])

    grad_rows = []
    for bc in sorted(graduated, key=lambda x: (-spend_at_scale.get(x, 0), x))[:15]:
        sp, ev = spend_at_scale.get(bc, 0), ev_at_scale.get(bc, 0)
        tm, sm = test_first.get(bc, DASH), scale_first.get(bc, DASH)
        lag = DASH
        if tm != DASH and sm != DASH and sm >= tm:
            lag = f"{(int(sm[:4])*12+int(sm[5:7])) - (int(tm[:4])*12+int(tm[5:7]))}mo"
        grad_rows.append([bc[:40], tm, sm, lag, fmt_money(sp / ev, currency) if ev else DASH]
                         + ([f"{val_at_scale.get(bc, 0) / sp:.2f}" if sp and ptype else DASH] if show_value else []))
    grad_table = md_table(
        ["Graduated concept", "First observed spend", "Reached scale", "Lag", f"{label.capitalize()} CPA (at scale)"]
        + (["ROAS (at scale)"] if show_value else []),
        grad_rows,
    )

    intro = (
        "### Graduation by spend trajectory (no Testing/Scaling naming detected)\n\n"
        f"**{len(tested)} concepts with spend, {len(graduated)} reached scale ({grad_rate:.0f}%).** "
        f"Scale = a concept-month spend at or above the 75th-percentile bar ({fmt_money(scale_threshold, currency)}); "
        f"based on normalized ad names and retained monthly ad rows. {label.capitalize()} CPA is measured over the "
        "concept's at-scale months."
    )
    return f"{intro}\n\n{month_table}\n\n{grad_table}"


def render(account_map: dict) -> str:
    cross = _cross_track_block(account_map)
    ts = _test_to_scale_block(account_map)          # name-based (Testing/Scaling split)
    if not ts:
        ts = _trajectory_graduation_block(account_map)  # spend-trajectory fallback
    parts = [HEADER, cross]
    if ts:
        parts.append(ts)
    return "\n\n".join(parts) + "\n"
