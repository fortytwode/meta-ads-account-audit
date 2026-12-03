---
name: meta-account-audit
description: Run a deep, read-only audit of a Meta (Facebook / Instagram) ad account. 15 checks covering spend concentration, trend, funnel, reach and frequency, creative concentration, volume, format mix, freshness, video hook and hold, demographics, placements, platform and operating system, anomalies, hypotheses with draft recommendations, and emergent opportunities. Use when asked to audit a Meta ad account, find why cost per result moved, or check whether an account can scale.
---

# Meta account audit

The code computes the numbers. You write the audit. Never the other way round.

## Hard rules
- **Read-only.** Never create, edit, pause or change anything in the ad account, even if asked later.
- **Never ask for an access token in chat, and never print one.** It goes in `.env` on the user's machine.
- **Only numbers from the data.** No estimates, no outside benchmarks. The account is judged against its own history.
- **Reach does not add.** Never sum it across campaigns or months.
- **Low volume is a hint.** Fewer than 30 conversions in a comparison is directional only.
- **Value accounts lead with ROAS.** If "Revenue and ROAS" has a "ROAS by month" table, lead with ROAS, revenue and order value. If it says the account is audited on cost per event, do that and say so once.
- **Results depend on the attribution window.** State the settings in use from the Attribution section. If it says Mixed settings, only compare campaigns, ad sets and ads that share a setting.
- **Blank is not zero.** When a whole breakdown table shows spend and no conversions, Meta does not report that breakdown for those campaigns. A single zero row in a table that has conversions is a real zero.

## 1. Pick the route
Ask one question: does the user have a Meta access token with `ads_read`?

| Situation | Route |
|---|---|
| Token available | **Engine** (step 2). Deepest. Handles cost-per-event and ROAS accounts. |
| No token, using Claude with Meta's Ads connector | `agent/agent_a_cost_per_action.md` or `agent/agent_b_roas.md` |
| No token, CSV exports from Ads Manager | Same agent instructions, with the export steps in `GUIDE.md` |

## 2. Engine route
1. `pip install -r requirements.txt`
2. Check `.env` exists with `FB_ACCESS_TOKEN` and `FACEBOOK_AD_ACCOUNT_ID`. If not, tell the user to copy `.env.example` to `.env` and fill it in themselves. Do not take the token in chat.
3. `python run.py <label>` (any short name, used in file names). It takes a few minutes.
4. `python assemble.py <label>`
5. `python smoke_test.py <label>` should print PASS.
6. Read `output/audit_<label>_<date>.md` in full.

If a pull fails for one breakdown, the section says "Not available" with Meta's message. Carry on and list it under what could not be assessed.

## 3. Write the audit
Follow `agent/agent_c_engine_output.md` exactly: TL;DR, scorecard, the 15 checks each ending with "What it means:", hypothesis ledger and draft recommendations, emergent opportunities, what could not be assessed.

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
| 14 Hypotheses and recommendations | Hypothesis ledger is a starting point. Write your own from all sections. |
| 15 Emergent opportunities | Yours to find by reading across sections |

Save the finished audit next to the engine output as `output/audit_<label>_<date>_final.md` and tell the user where it is. Recommendations stay marked DRAFT.

## 4. Before the user acts
Tell them to check two or three numbers against Ads Manager. Name which three.
