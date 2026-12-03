---
name: meta-account-audit
description: Run a deep, read-only audit of a Meta (Facebook / Instagram) ad account. A 15-check scorecard covering spend concentration, trend, funnel, reach and frequency, creative concentration, volume, format mix, freshness, video hook and hold, demographics, placements, platform and operating system, anomalies, hypotheses with draft recommendations, and emergent opportunities. Use when asked to audit a Meta ad account, find why cost per result moved, or check whether an account can scale.
---

# Meta account audit

Use the engine report for engine figures. Use a calculation tool for CSV and connector figures.

## Hard rules
- **Read-only.** Never create, edit, pause or change anything in the ad account, even if asked later.
- **Never ask for an access token in chat, and never print one.** It goes in `.env` on the user's machine.
- **Only numbers from the data.** No estimates, no outside benchmarks. The account is judged against its own history.
- **Reach needs the requested scope.** Use Meta-deduplicated reach at the reporting level and period. Never sum reach across rows.
- **Low volume is a hint.** Fewer than 30 conversions in a comparison is directional only.
- **Value accounts lead with ROAS.** If "Revenue and ROAS" has a "ROAS by month" table, lead with ROAS, revenue and order value. If it says the account is audited on cost per event, do that and say so once.
- **Results depend on the attribution window.** State the settings and coverage in the Attribution section. Compare conversion efficiency only for entities that share a known setting.
- **Preserve reporting gaps.** Keep blank or unavailable figures missing and preserve explicit zeros where coverage is established. Treat an entire spend-bearing breakdown with no returned results as uncertain.

## 1. Pick the route
Use the route the user selected or the inputs already available. If neither is clear, ask whether they have CSV exports, a connected Meta account, or an `ads_read` token configured locally.

| Situation | Route |
|---|---|
| Token configured locally | **Engine** (step 2). Deepest. Handles cost-per-event and ROAS accounts. |
| No token, using Claude with Meta's Ads connector | `agent/agent_a_cost_per_action.md` or `agent/agent_b_roas.md` |
| No token, CSV exports from Ads Manager | Same agent instructions, with the export steps in `GUIDE.md` |

## 2. Engine route
1. `pip install -r requirements.txt`
2. Use `FB_ACCESS_TOKEN` and `FACEBOOK_AD_ACCOUNT_ID` from the environment or local `.env`. If missing, ask the user to copy `.env.example` to `.env` and fill it in locally. Check presence without printing values or reading `.env` into chat.
3. `python run.py <label>` (a short label used in filenames).
4. `python assemble.py <label>`
5. `python smoke_test.py <label>` should print PASS. This checks report structure.
6. Read `output/audit_<label>_<date>.md` in full. Keep audit artifacts in the local workspace unless the user chooses to share them.

If an optional breakdown is unavailable, continue with the other sections and list the gap. If a required pull fails, report it and avoid presenting an older report as fresh. Use `python -m pytest tests -q` for offline tests, or assemble and smoke-test an existing account-map JSON offline.

## 3. Write the audit
For the engine route, follow `agent/agent_c_engine_output.md`: TL;DR, scorecard, the 15 checks each ending with "What it means:", hypothesis ledger and draft recommendations, emergent opportunities, what could not be assessed.

Where each check lives in the engine output:

| Check | Engine section |
|---|---|
| 1 Where spend sits | Budget concentration; Sub-noise inventory; Per-track current state |
| 2 The trend | Account-level lifetime view; Revenue and ROAS (ROAS by month, marginal ROAS); Per-objective trailing 12-month MoM; Regime shifts detected |
| 3 Funnel read | Funnel-efficiency decomposition; CPA movement attribution (with ROAS movement attribution for value accounts); Revenue and ROAS (what moved ROAS) |
| 4 Reach and frequency | Reach and frequency |
| 5 Creative concentration | Creative concentration and naming-derived mix |
| 6 Creative volume | Creative volume, format mix and freshness (new ads launched per month) |
| 7 Format mix | Same section (format mix by month) |
| 8 Creative freshness and fatigue | Same section (spend by ad age; creative fatigue); Graduation tracing |
| 9 Video hook and hold | Video hook and hold |
| 10 Demographics | Demographics (age and gender; country) |
| 11 Placements | Placements |
| 12 Platform and operating system | Platform and operating system |
| 13 Anomalies | Historical anomaly deep-dives; Regime shifts detected |
| 14 Hypotheses and recommendations | Hypothesis ledger and Recommendations (DRAFT), supported by the relevant data sections |
| 15 Emergent opportunities | Yours to find by reading across sections |

Save the finished audit next to the engine output as `output/audit_<label>_<date>_final.md` and tell the user where it is. Recommendations stay marked DRAFT.

## 4. Before the user acts
Name up to three available numbers to verify in Ads Manager with matching dates, filters and attribution.
