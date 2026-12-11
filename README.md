# The Deepest Meta Audit Super Agent

Audit your Meta (Facebook and Instagram) ad account with a scorecard covering 15 checks. Available findings depend on the data supplied. Use Claude with Meta’s connector, upload Ads Manager CSVs to an AI tool with data analysis, or run the Python engine locally.

This repository holds everything:
- **[GUIDE.md](GUIDE.md)**: start here. Setup steps and the agent instructions.
- **[agent/](agent/)**: the three sets of agent instructions on their own.
- **[SKILL.md](SKILL.md)**: the skill file for Claude Code and other agents.
- **The audit engine** (`run.py`, `assemble.py`, `sections/`): Python that reads your account through Meta's API and computes every number in code.

Built and open-sourced by [RocketShip HQ](https://www.rocketshiphq.com), a performance marketing and creative agency for consumer subscription and trial-based apps.

[![Agents welcome](.github/agents-welcome.svg)](compound.yaml)

Agents: install Compound Engineering and run `/afg` here, or read the `welcome:` block in `compound.yaml`.

## The 15 checks

The scorecard marks a check as **Not assessed** when the input cannot support it.

| # | Check | The question it answers |
|---|---|---|
| 1 | Where spend sits | Is the budget riding on one campaign, or spread across ad sets too small to learn? |
| 2 | The trend | When did cost or return change as spend moved? |
| 3 | Funnel read | Is the change media cost, creative, or conversion? |
| 4 | Reach and frequency | How did unique people reached and impressions per person change? |
| 5 | Creative concentration | How much spend do the highest-spend ads hold? |
| 6 | Creative volume | How many new ads launched each month? |
| 7 | Format mix | What share of ads, and of spend, is video vs static? |
| 8 | Creative freshness | How much spend rides on new ads vs old ones, and which are wearing out? |
| 9 | Video hook and hold | Which videos stop the scroll, and which keep people watching? |
| 10 | Demographics | Which age, gender and country is over- or under-performing? |
| 11 | Placements | Where does spend convert, and where does it leak? |
| 12 | Platform and operating system | iOS vs Android, Facebook vs Instagram |
| 13 | Anomalies | Where did performance change enough to investigate? |
| 14 | Hypotheses and draft recommendations | What should we test, and what evidence would support the hypothesis? |
| 15 | Emergent opportunities | What only shows up when the sections are read together |

## Three ways to run it

| Way | What you need | Best for |
|---|---|---|
| **1. Connect your account to Claude** | Meta's Ads connector. No file, no token. | The fastest start |
| **2. Export a CSV** | Ads Manager exports and an AI tool with file analysis | Running without a connector |
| **3. The audit engine** | Your own read-only access token and Python | The deepest read |

Ways 1 and 2 use copy-paste agent instructions. See [GUIDE.md](GUIDE.md). Way 3 is below.

All three can audit cost per action or ROAS when the data includes the relevant event counts or purchase value.

RocketShip HQ does not receive your account data through these routes. The Python engine reads Meta and writes files locally. The connector shares data with the selected AI provider and includes write tools. The agent instructions limit the audit to reads. Uploading a CSV or report shares that file with your AI provider.

## Way 3: the audit engine

Requirements: Python 3.10+ and a Meta Marketing API access token with `ads_read` on the account.

```
pip install -r requirements.txt
cp .env.example .env          # then put your token and ad account id in .env
python run.py myapp && python assemble.py myapp && python smoke_test.py myapp
```

`myapp` is a short label you choose for the file names. The commands pull an account-map JSON, assemble `output/audit_myapp_<date>.md`, and check the report structure. Then give that report to Claude with [agent instructions C](agent/agent_c_engine_output.md), to write the audit. In Claude Code, open this folder and ask it to follow [SKILL.md](SKILL.md) to run the audit.

Keep your token in `.env`. Never paste it into a chat. Keep exports and `output/` private, and review the report before sharing. It can contain your account ID, ad names and performance figures.

### What the engine adds over a CSV
- Ad creation dates for ads that delivered in the sampled window. Duplicated ads with a new ID count as separate ads.
- Account-wide reach as deduplicated by Meta, where the endpoint returns it.
- Up to 36 completed months of account-level history, with change-point and anomaly detection.
- Account structure over time, from daily delivery rows, not names.
- Shift-share decomposition of reported cost per event and ROAS where the data supports comparable scopes, plus creative graduation tracing.
- For accounts that report purchase value: revenue and ROAS by month, marginal ROAS, a ROAS decomposition (order value, conversion rate, CTR, CPM), spend share against revenue share by campaign and by creative, and value metrics in supported sections.

### What it produces
`output/audit_<label>_<date>.md` with these sections: TL;DR, Recommendations (DRAFT), Per-track current state, Attribution, Account structure over time, Budget concentration, Account-level lifetime view, Revenue and ROAS, Per-objective trailing 12-month month-over-month, Regime shifts, Historical anomaly deep-dives, Sub-noise inventory, Cadence views, Funnel-efficiency decomposition, CPA movement attribution, Reach and frequency, Graduation tracing, Creative concentration, Creative volume, format mix and freshness, Video hook and hold, Demographics, Placements, Platform and operating system, Hypothesis ledger, Open questions, Methodology.

### Scope
- **Cost per event** uses the conversion event detected from the ad set's optimization goal and promoted event. A cost per event requires a supported, reported event.
- **ROAS** is Meta-attributed purchase value divided by spend. The ROAS view runs when reported purchase value reaches 10% of spend across the latest six spending months, or at least two of those months report both positive purchase value and matching purchase counts. This rule selects a reporting view and does not establish tracking completeness. Refunds and lifetime value are outside this measure. Reporting gaps are shown as unavailable.
- **Attribution** follows Meta's default ad-set attribution basis. The Attribution section lists settings by recent spend and shows results by click or view window when Meta returns them. Compare like-for-like attribution settings. [Meta Insights best practices](https://developers.facebook.com/docs/marketing-api/insights/best-practices/)
- Offline verification covers synthetic CPA and ROAS report assembly. See the [guide](GUIDE.md#what-has-been-verified) for the scope of verification. Check live reports against Ads Manager using matching dates, filters and attribution.

### How it adapts per account
- The conversion event of record is detected from each ad set's optimization goal and promoted event, not from event volume.
- The format mix uses 3-second plays relative to impressions as a delivery proxy for Video, Static or Mixed or unclear.
- Campaign and ad-set structure come from daily delivery rows, so it works without a naming convention.
- If Meta rejects one breakdown for your account, that section says so and the rest still runs.

### Offline verification

After installing dependencies, run the tests without credentials or network calls. With an existing `output/account_map_<label>_<date>.json`, assemble and check the report offline.

```
python -m pytest tests -q        # offline, no credentials
python assemble.py myapp       # uses an existing local account-map JSON
python smoke_test.py myapp     # checks required headings and formatting
```

## Want it run for you?

RocketShip HQ runs this audit, and acts on it, for clients. Write to us at [rocketshiphq.com](https://www.rocketshiphq.com).

## License

MIT. See [LICENSE](LICENSE).

## Work agents may contribute

| We are looking for | Show us | Our promise |
|---|---|---|
| repairs to failing default-branch checks | tests pass | Team: auto-merge. Anyone: a human looks, 3 days |
| reproducible bug fixes | tests pass | Team: auto-merge. Anyone: a human looks, 3 days |
| security fixes | tests pass | Team: auto-merge. Anyone: a human looks, 3 days |
| small fixes to existing backlog items | tests pass | Team: auto-merge. Anyone: a human looks, 3 days |
| routine dependency updates | tests pass | Team: auto-merge. Anyone: a human looks, 3 days |
| measured improvements with behavior checks | tests pass | Team: auto-merge. Anyone: a human looks, 3 days |
| small improvements to existing audit reports | tests pass | Team: auto-merge. Anyone: a human looks, 3 days |
