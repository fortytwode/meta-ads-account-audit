"""Smoke tests for the account-structure-audit skill.

Asserts that running the skill end-to-end on a given client account produces
audit Markdown that contains the expected structural fingerprints.

Usage:
    python3 smoke_test.py <client_id>
"""
import sys
from pathlib import Path

from _artifacts import latest_artifact

ROOT = Path(__file__).parent
OUTPUT = ROOT / "output"


# Structural fingerprints: section headers expected in any successful audit.md.
# Client-agnostic, so the same set validates any account.
FINGERPRINTS = [
    "Account structure audit:",
    "## TL;DR",
    "## Recommendations (DRAFT)",
    "## Per-track current state",
    "## Attribution",
    "## Account-level lifetime view",
    "## Per-objective trailing 12-month MoM",
    "## Regime shifts detected",
    "## Historical anomaly deep-dives",
    "## Sub-noise inventory",
    "## Cadence views",
    "## Revenue and ROAS",
    "## Reach and frequency",
    "## Creative volume, format mix and freshness",
    "## Video hook and hold",
    "## Demographics",
    "## Placements",
    "## Platform and operating system",
    "## Hypothesis ledger",
    "## Open questions for the team",
    "## Methodology",
]


def check_em_dashes(text: str) -> int:
    return text.count("—")


def smoke(client_id: str) -> bool:
    try:
        artifact = latest_artifact(OUTPUT, "audit", client_id, ".md")
    except ValueError as exc:
        print(f"  FAIL: {exc}")
        return False
    if artifact is None:
        print(f"  FAIL: no audit report for {client_id!r} in {OUTPUT}")
        return False
    audit_path, audit_date = artifact
    text = audit_path.read_text(encoding="utf-8")
    if text.partition("\n")[0] != f"# Account structure audit: {client_id} ({audit_date})":
        print("  FAIL: audit label or date does not match its filename")
        return False
    size_kb = audit_path.stat().st_size / 1024
    print(f"  Audit: {audit_path.name} ({size_kb:.1f} KB)")

    missing = [fp for fp in FINGERPRINTS if fp not in text]
    if missing:
        print(f"  FAIL: {len(missing)} fingerprint(s) missing:")
        for m in missing[:5]:
            print(f"    - {m!r}")
        return False
    print(f"  PASS: all {len(FINGERPRINTS)} fingerprints present")

    em_dashes = check_em_dashes(text)
    if em_dashes:
        print(f"  WARN: {em_dashes} em-dash character(s) in output (no-em-dash rule)")
        return False
    print("  PASS: no em dashes in output")
    return True


def main():
    if len(sys.argv) < 2:
        print("Usage: python3 smoke_test.py <client_id>")
        sys.exit(1)
    client_id = sys.argv[1]
    print(f"\n=== Smoke: {client_id!r} ===")
    ok = smoke(client_id)
    print("\n=== Summary ===")
    print(f"  {'PASS' if ok else 'FAIL'}: {client_id!r}")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
