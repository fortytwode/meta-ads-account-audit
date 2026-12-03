# The Deepest Meta Audit Super Agent

A free, read-only audit of your Meta (Facebook / Instagram) ad account: 15 checks, run on your own data, inside the AI you already use. Built and tested on Claude Fable 5.2, with backup steps for Gemini and ChatGPT.

This repository holds everything:
- **[GUIDE.md](GUIDE.md)**: start here. Setup steps and the agent instructions.
- **[agent/](agent/)**: the three sets of agent instructions on their own.
- **[SKILL.md](SKILL.md)**: the skill file for Claude Code and other agents.
- **The audit engine** (`run.py`, `assemble.py`, `sections/`): Python that reads your account through Meta's API and computes every number in code.

Built and open-sourced by [RocketShip HQ](https://www.rocketshiphq.com), a performance marketing and creative agency for consumer subscription and trial-based apps.

## The 15 checks

| # | Check | The question it answers |
|---|---|---|
| 1 | Where spend sits | Is the budget riding on one campaign, or spread across ad sets too small to learn? |
| 2 | The trend | When did cost or return change, and what did extra budget buy? |
| 3 | Funnel read | Is the change media cost, creative, or conversion? |
| 4 | Reach and frequency | Is growth coming from new people, or the same people more often? |
| 5 | Creative concentration | How much spend do the top 1%, 5% and 10% of ads hold? |
| 6 | Creative volume | How many new ads launched each month? |
| 7 | Format mix | What share of ads, and of spend, is video vs static? |
| 8 | Creative freshness | How much spend rides on new ads vs old ones, and which are wearing out? |
| 9 | Video hook and hold | Which videos stop the scroll, and which keep people watching? |
| 10 | Demographics | Which age, gender and country is over- or under-performing? |
| 11 | Placements | Where does spend convert, and where does it leak? |
| 12 | Platform and operating system | iOS vs Android, Facebook vs Instagram |
| 13 | Anomalies | Is anything simply broken? |
| 14 | Hypotheses and draft recommendations | What to test next, and the one check that proves it |
| 15 | Emergent opportunities | What only shows up when the sections are read together |

## Three ways to run it

| Way | What you need | Best for |
|---|---|---|
| **1. Connect your account to Claude** | Meta's Ads connector. No file, no token. | The fastest start |
| **2. Export a CSV** | One export from Ads Manager. Works in Claude, Gemini or ChatGPT. | Any model, no connection |
| **3. The audit engine** | Your own read-only access token and Python | The deepest read |

Ways 1 and 2 are copy-paste agent instructions: see [GUIDE.md](GUIDE.md). Way 3 is below.

All three handle both cost-per-action accounts and ROAS accounts.

Nothing comes to us on any route. Every route is read-only.

## Way 3: the audit engine

Requirements: Python 3.10+ and a Meta Marketing API access token with `ads_read` on the account.

```
pip install -r requirements.txt
cp .env.example .env          # then put your token and ad account id in .env
python run.py myapp           # pulls the data -> output/account_map_myapp_<date>.json
python assemble.py myapp      # writes output/audit_myapp_<date>.md
```

`myapp` is any label you choose for the file names. Then give the audit file to Claude with [agent instructions C](agent/agent_c_engine_output.md), which turns it into the 15-check audit. In Claude Code, open this folder and say "run the Meta account audit": it follows [SKILL.md](SKILL.md) and does all of this itself.

Keep your token in `.env`. Never paste it into a chat.

### What the engine adds over a CSV
- Ad creation dates from Meta, so launch counts and freshness do not depend on your date range. A duplicated ad counts as new.
- Account-wide reach, deduplicated by Meta.
- Up to 36 months of history, with change-point and anomaly detection.
- Account structure over time, from daily delivery rows, not names.
- A shift-share decomposition of what moved cost per event (and ROAS), and creative graduation tracing.
- For accounts that report purchase value: revenue and ROAS by month, marginal ROAS, a ROAS decomposition (order value, conversion rate, CTR, CPM), spend share against revenue share by campaign and by creative, and ROAS carried through every section.

### What it produces
`output/audit_<label>_<date>.md` with these sections: TL;DR, Recommendations (DRAFT), Per-track current state, Attribution, Account structure over time, Budget concentration, Account-level lifetime view, Revenue and ROAS, Per-objective trailing 12-month month-over-month, Regime shifts, Historical anomaly deep-dives, Sub-noise inventory, Cadence views, Funnel-efficiency decomposition, CPA movement attribution, Reach and frequency, Graduation tracing, Creative concentration, Creative volume, format mix and freshness, Video hook and hold, Demographics, Placements, Platform and operating system, Hypothesis ledger, Open questions, Methodology.

### Scope
- **Cost per event:** consumer subscription and trial apps first. The engine auto-detects the conversion event, so it also runs on registration, purchase and install funnels. iOS, Android and web. Output is currency-aware.
- **ROAS:** when Meta reports purchase value worth at least 10% of spend over the latest six months that had spend, the value view runs next to cost per event wherever the audit shows a cost. Below that threshold the audit says so and stays on cost per event.
  - Summary, recommendations and hypotheses lead with ROAS findings.
  - Tracks, lifetime view, month-over-month, anomaly deep-dives, reach, budget and small-ad-set tables, creative concentration, graduation, video, fatigue and every breakdown show purchase value or ROAS.
  - Regime-shift detection also watches purchase value and ROAS.
  - Movement attribution is run on ROAS as well as cost per event, and the funnel decomposition has its ROAS counterpart (order value, conversion rate, CTR, CPM).
  - Sections with no cost or return in them are unchanged: account structure over time, cadence views, launch counts and format mix, open questions.
- **Attribution:** every pull uses each ad set's own attribution setting, the same basis as Ads Manager. The Attribution section lists the settings in use by share of spend, warns when they are mixed, and shows the same results counted on 1-day click, 7-day click, 28-day click and view windows side by side.
- ROAS here is Meta-attributed purchase value divided by spend. Refunds and lifetime value are not in the data. Months before value reporting started are shown blank, not as zero.
- ROAS mode has been tested on simulated purchase values, not yet on a live account that reports value. Check its numbers against Ads Manager, and open an issue if something is off.

### How it adapts per account
- The conversion event of record is detected from each ad set's optimization goal and promoted event, not from event volume.
- Video vs static comes from delivery (3-second plays), not from ad names.
- Campaign and ad-set structure come from daily delivery rows, so it works without a naming convention.
- If Meta rejects one breakdown for your account, that section says so and the rest still runs.

### Tests
```
python -m pytest tests -q        # offline, no credentials
python smoke_test.py myapp       # checks a finished audit has every section
```

## Want it run for you?

RocketShip HQ runs this audit, and acts on it, for clients. Write to us at [rocketshiphq.com](https://www.rocketshiphq.com).

## License

MIT. See [LICENSE](LICENSE).
