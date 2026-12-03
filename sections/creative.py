"""Creative concentration + optional format mix.

Top 1% / 5% creative spend concentration. If naming convention parsed in Phase 1
with confidence >= medium: per-creator and format-mix breakdowns.
"""
import logging
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from sections._helpers import md_table, fmt_money, fmt_int, fmt_pct, DASH  # noqa: E402
from sections._funnel import value_mode  # noqa: E402
from _shared import get_purchase_value, purchase_type  # noqa: E402

logger = logging.getLogger("account-audit.creative")

FORMAT_KEYWORDS = {
    "UGC": "UGC",
    "AIGC": "AIGC",
    "Static": "Static",
    "Video": "Video",
    "Animation": "Animation",
    "Carousel": "Carousel",
    "Lifestyle": "Lifestyle",
    "Scrol": "Scroller",
}

STRUCTURED_FORMAT_TOKENS = {"VIDEO", "STATIC", "CAROUSEL", "ANIMATION"}
STRUCTURED_ASSET_TOKENS = {"UGC", "TWEET", "GRAPHIC", "NONBRANDED", "BRANDED", "POSTIT"}
STRUCTURED_LIFECYCLE_TOKENS = {"NEW", "ITR", "WILD"}

CREATOR_NAME_PATTERN = re.compile(r"\b([A-Z][a-z]{2,12})\b")


def _parse_format(name: str) -> str | None:
    for kw, label in FORMAT_KEYWORDS.items():
        if re.search(rf"\b{kw}\b", name, re.I):
            return label
    return None


def _parse_creator(name: str) -> str | None:
    matches = CREATOR_NAME_PATTERN.findall(name)
    # Filter out months, common false-positives
    blocklist = {"Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
                 "Trial", "Purchase", "Install", "Static", "Video", "Animation", "Carousel",
                 "Reg", "Sub", "Reg ", "Win", "Winning", "Wins"}
    for m in matches:
        if m in blocklist:
            continue
        return m
    return None


def _parse_structured_tokens(name: str) -> dict:
    tokens = [t.strip() for t in re.split(r"_+", name) if t.strip()]
    upper = [t.upper() for t in tokens]
    parsed = {}
    for i, token in enumerate(upper):
        if token in STRUCTURED_FORMAT_TOKENS and "format" not in parsed:
            parsed["format"] = token.title()
            if i > 0 and upper[i - 1] in STRUCTURED_LIFECYCLE_TOKENS:
                parsed["lifecycle"] = upper[i - 1]
            if i + 1 < len(upper) and upper[i + 1] in STRUCTURED_ASSET_TOKENS:
                parsed["asset_type"] = upper[i + 1].title()
    return parsed


def _mix_table(ad_spend: dict[str, float], field: str, currency: str) -> tuple[str, int, float] | None:
    spend: dict[str, float] = defaultdict(float)
    count: Counter = Counter()
    for nm, sp in ad_spend.items():
        parsed = _parse_structured_tokens(nm)
        value = parsed.get(field)
        if value:
            spend[value] += sp
            count[value] += 1
    if not spend:
        return None
    total_detected = sum(spend.values())
    rows = []
    for value, sp in sorted(spend.items(), key=lambda x: -x[1]):
        rows.append([
            value,
            str(count[value]),
            fmt_money(sp, currency),
            fmt_pct(sp / total_detected * 100),
        ])
    return md_table(["Value", "# creatives", "30d spend", "Share of detected spend"], rows), sum(count.values()), total_detected


def render(account_map: dict) -> str:
    per_ad_30d = account_map.get("data", {}).get("insights_per_ad_30d") or []
    naming_ad = account_map.get("naming_convention", {}).get("ads", {})
    confidence = naming_ad.get("confidence", "low")
    structured_schema = naming_ad.get("structured_schema") or {}
    currency = account_map.get("account_meta", {}).get("currency") or "USD"

    header = "## Creative concentration and naming-derived mix"

    if not per_ad_30d:
        return f"{header}\n\nNo per-ad insights available.\n"

    # Group by ad_name (one creative may run as multiple ad records)
    ad_spend: dict[str, float] = defaultdict(float)
    for r in per_ad_30d:
        nm = (r.get("ad_name") or "").strip()
        if not nm:
            continue
        try:
            ad_spend[nm] += float(r.get("spend") or 0)
        except (TypeError, ValueError):
            continue

    sorted_spends = sorted(ad_spend.values(), reverse=True)
    total_spend = sum(sorted_spends)

    # Concentration
    n = len(sorted_spends)
    if n == 0 or total_spend == 0:
        return f"{header}\n\nNo creative spend recorded in the 30d window.\n"
    top_1pct_n = max(1, n // 100)
    top_5pct_n = max(1, n // 20)
    top_10pct_n = max(1, n // 10)
    top_1pct_share = sum(sorted_spends[:top_1pct_n]) / total_spend
    top_5pct_share = sum(sorted_spends[:top_5pct_n]) / total_spend
    top_10pct_share = sum(sorted_spends[:top_10pct_n]) / total_spend

    concentration_intro = (
        f"30d creative spend distributed across **{n}** distinct ad names, total "
        f"{fmt_money(total_spend, currency)}."
    )
    tiers = [
        [f"Top 1% ({top_1pct_n})", str(top_1pct_n), fmt_pct(top_1pct_share * 100)],
        [f"Top 5% ({top_5pct_n})", str(top_5pct_n), fmt_pct(top_5pct_share * 100)],
        [f"Top 10% ({top_10pct_n})", str(top_10pct_n), fmt_pct(top_10pct_share * 100)],
    ]
    tier_headers = ["Concentration tier", "# creatives", "Spend share"]
    if value_mode(account_map)["on"]:
        # Revenue held by the same top-spend creatives: a gap between the two columns is the finding.
        ptype = purchase_type(per_ad_30d)
        ad_value: dict[str, float] = defaultdict(float)
        for r in per_ad_30d:
            nm = (r.get("ad_name") or "").strip()
            if nm:
                ad_value[nm] += get_purchase_value(r, ptype)
        total_value = sum(ad_value.values())
        ranked_names = sorted(ad_spend, key=lambda k: -ad_spend[k])
        for row, k in zip(tiers, (top_1pct_n, top_5pct_n, top_10pct_n)):
            held = sum(ad_value[nm] for nm in ranked_names[:k])
            row.append(fmt_pct(held / total_value * 100) if total_value else DASH)
        tier_headers.append("Revenue share")
    concentration_table = md_table(tier_headers, tiers)

    sections = [header, "", concentration_intro, "", concentration_table]

    if structured_schema and confidence in ("medium", "high"):
        sections.append(
            "\n### Structured naming fields\n"
            f"Detected schema: `{structured_schema.get('schema', 'structured_nomenclature')}` "
            f"(match rate {structured_schema.get('match_rate', 0) * 100:.0f}%). "
            "Mixes below are parsed from delimiter-separated fields, not loose keyword scans."
        )
        for field, label in [
            ("format", "Format mix"),
            ("asset_type", "Asset-type mix"),
        ]:
            table = _mix_table(ad_spend, field, currency)
            if table:
                rendered, detected_count, detected_spend = table
                sections.append(f"\n#### {label}")
                sections.append(
                    f"Detected on {detected_count} of {n} distinct ad names "
                    f"covering {fmt_money(detected_spend, currency)} of 30d spend.\n"
                )
                sections.append(rendered)
    elif confidence in ("medium", "high"):
        format_spend: dict[str, float] = defaultdict(float)
        format_count: Counter = Counter()
        for nm, sp in ad_spend.items():
            fmt = _parse_format(nm)
            if fmt:
                format_spend[fmt] += sp
                format_count[fmt] += 1
        if format_spend:
            format_total = sum(format_spend.values())
            rows = []
            for fmt, sp in sorted(format_spend.items(), key=lambda x: -x[1]):
                rows.append([
                    fmt,
                    str(format_count[fmt]),
                    fmt_money(sp, currency),
                    fmt_pct(sp / format_total * 100),
                ])
            rows.append([
                "(no format detected)",
                str(n - sum(format_count.values())),
                fmt_money(total_spend - format_total, currency),
                fmt_pct((total_spend - format_total) / total_spend * 100),
            ])
            sections.append(f"\n### Format mix from ad names (naming-confidence: {confidence})")
            sections.append(md_table(
                ["Format", "# creatives", "30d spend", "Share of detected-format spend"],
                rows,
            ))
        else:
            sections.append(
                f"\n*Format mix unavailable: naming-convention confidence is `{confidence}`, "
                "but no supported format tokens were detected in ad names.*\n"
            )
    else:
        logger.info("format mix skipped: naming-confidence=%s (need medium+)", confidence)
        sections.append(
            f"\n*Format mix skipped: naming-convention confidence is `{confidence}` (need medium+). "
            "This avoids treating a partial keyword scan of long ad names as reliable creative metadata.*\n"
        )

    # Creator mix, only when naming parsed with at least medium confidence.
    # Structured schemas often contain creator-like fields, but the exact
    # position varies by account. Avoid falling back to capitalized-word guesses.
    if structured_schema:
        sections.append(
            "\n*Creator mix skipped: structured naming detected, but no explicit creator-field map is configured.*\n"
        )
    elif confidence in ("medium", "high"):
        creator_spend: dict[str, float] = defaultdict(float)
        creator_count: Counter = Counter()
        for nm, sp in ad_spend.items():
            cr = _parse_creator(nm)
            if cr:
                creator_spend[cr] += sp
                creator_count[cr] += 1
        if creator_spend:
            top_creators = sorted(creator_spend.items(), key=lambda x: -x[1])[:10]
            rows = []
            creator_total_spend = sum(creator_spend.values())
            for cr, sp in top_creators:
                rows.append([
                    cr,
                    str(creator_count[cr]),
                    fmt_money(sp, currency),
                    fmt_pct(sp / creator_total_spend * 100),
                ])
            sections.append(f"\n### Top creators by 30d spend (naming-confidence: {confidence})")
            sections.append(md_table(
                ["Creator", "# creatives", "30d spend", "Share of creator-tagged spend"],
                rows,
            ))
    else:
        logger.info("creator mix skipped: naming-confidence=%s (need medium+)", confidence)
        sections.append(f"\n*Creator mix skipped: naming-convention confidence is `{confidence}` (need medium+).*\n")

    return "\n".join(sections) + "\n"
