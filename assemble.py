"""Read an account map and render the full Markdown audit."""
import json
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from _artifacts import atomic_artifact_writer, latest_artifact  # noqa: E402
from sections import current_state, account_structure, lifetime_view, mom, regime_shifts  # noqa: E402
from sections import historical_deep_dive, sub_noise_inventory, cadence_views  # noqa: E402
from sections import graduation, creative, hypotheses, synthesis  # noqa: E402
from sections import budget_concentration, funnel_decomposition, cpa_attribution  # noqa: E402
from sections import reach_frequency, creative_mix, video_attention, breakdowns, roas, attribution  # noqa: E402

logger = logging.getLogger("account-audit.assemble")

OUTPUT_DIR = Path(__file__).parent / "output"


def render_audit(
    account_map_path: Path, *, expected_identity: tuple[str, str] | None = None
) -> str:
    """Render the full audit Markdown across all phases."""
    with open(account_map_path, encoding="utf-8") as f:
        am = json.load(f)
    if expected_identity is not None:
        if not isinstance(am, dict) or (am.get("client_id"), am.get("audit_date")) != expected_identity:
            raise ValueError("Account map label or audit date does not match its filename.")
    title = f"# Account structure audit: {am['client_id']} ({am['audit_date']})"
    masthead = (
        f"\n_account: `{am['ad_account_id']}` · "
        f"currency: {am['account_meta'].get('currency')} · "
        f"created: {(am['account_meta'].get('created_time') or '?')[:10]}_\n"
    )
    # Top: title + TL;DR + Recommendations DRAFT
    top = synthesis.render_top(am)
    # Middle: data sections
    middle = "\n---\n\n".join([
        current_state.render(am),
        attribution.render(am),
        account_structure.render(am),
        budget_concentration.render(am),
        lifetime_view.render(am),
        roas.render(am),
        mom.render(am),
        regime_shifts.render(am),
        historical_deep_dive.render(am),
        sub_noise_inventory.render(am),
        cadence_views.render(am),
        funnel_decomposition.render(am),
        cpa_attribution.render(am),
        reach_frequency.render(am),
        graduation.render(am),
        creative.render(am),
        creative_mix.render(am),
        video_attention.render(am),
        breakdowns.render(am),
        hypotheses.render(am),
    ])
    # Bottom: open questions + methodology
    bottom = synthesis.render_bottom(am)
    return "\n---\n\n".join([title + masthead, top, middle, bottom])


# Phase 2 callsite kept as alias for backward compatibility.
render_phase_2 = render_audit


def main():
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    if len(sys.argv) < 2:
        print("Usage: python3 assemble.py <client_id>")
        sys.exit(1)
    client_id = sys.argv[1]
    try:
        artifact = latest_artifact(OUTPUT_DIR, "account_map", client_id, ".json")
        if artifact is None:
            raise ValueError(f"No account-map JSON found for {client_id!r}. Run run.py first.")
        json_path, audit_date = artifact
        md = render_audit(json_path, expected_identity=(client_id, audit_date))
    except ValueError as exc:
        sys.exit(str(exc))
    out_path = OUTPUT_DIR / f"audit_{client_id}_{audit_date}.md"
    with atomic_artifact_writer(out_path) as stream:
        stream.write(md)
    print(f"Wrote {out_path}")


if __name__ == "__main__":
    main()
