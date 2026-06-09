# Meta Ads Account Structure Audit

A deterministic, code-driven structural audit for Meta (Facebook / Instagram) ad
accounts. Point it at an account and it pulls the maximum API-available history,
auto-detects the optimization tracks and the primary conversion event, runs
anomaly and change-point detection, analyzes campaign and ad-set structure over
time from delivery data, traces creative graduation, decomposes CPA movement, and
writes a Markdown audit you can act on.

It reads delivery data, not just names, so it works even without a naming
convention. When a structured naming scheme is present, it adds format and
asset-type mix on top.

Built and open-sourced by [RocketShip HQ](https://www.rocketshiphq.com), a
performance marketing and creative agency for consumer subscription and
trial-based apps.

## Who it is for (scope)

In scope:
- B2C subscription and trial-based consumer apps (the primary fit). The engine
  auto-detects the primary conversion event, so it also runs on registration,
  purchase, and install funnels; output is currency-aware (including zero-decimal
  currencies like JPY and KRW). The account-level lifetime view is shaped around
  the trial-to-subscription funnel and degrades gracefully on other funnels.
- iOS, Android, and web.
- OUTCOME_APP_PROMOTION, OUTCOME_SALES, and APP_INSTALLS objectives.

Not in scope (these need a different, value / ROAS-based shape):
- Games and ROAS-optimized e-commerce.
- B2B / lead-gen accounts.

This is a cost-per-event audit. It analyzes cost per primary conversion event,
not ROAS or purchase value, which is why ROAS-led accounts are out of scope.

## What it produces

An `output/audit_<label>_<date>.md` with these sections:

1. TL;DR (numeric findings)
2. Recommendations (DRAFT, for human review)
3. Per-track current state (Active vs 30d cumulative)
4. Account structure over time (weekly campaign / ad-set counts from delivery rows)
5. Budget concentration
6. Account-level lifetime view (monthly spend, primary CPA, funnel ratios)
7. Per-objective trailing 12-month month-over-month
8. Regime shifts detected (change-point detection)
9. Historical anomaly deep-dives
10. Sub-noise inventory (active ad sets below the velocity threshold)
11. Cadence views (creation / kill / edit cadence per week)
12. Funnel-efficiency decomposition (CPM / CTR / rates / CPA, with an auto-diagnosis)
13. CPA movement attribution (shift-share decomposition, matched by ad_id)
14. Graduation tracing (concepts tested vs graduated, rate, lag)
15. Creative concentration and naming-derived mix
16. Hypothesis ledger (falsifiable claims with verdicts)
17. Open questions
18. Methodology

The audit is a draft for human review. It does not publish anywhere.

## Requirements

- Python 3.10+
- A Meta Marketing API access token with `ads_read` on the target account.

## Setup

1. Install dependencies:
   ```
   pip install -r requirements.txt
   ```
2. Add your credentials. Copy the example file and fill it in:
   ```
   cp .env.example .env
   ```
   - `FB_ACCESS_TOKEN`: a Meta access token with `ads_read`.
   - `FACEBOOK_AD_ACCOUNT_ID`: your ad account id (with or without the `act_` prefix).

   You can also set these as environment variables instead of using a `.env` file.

## Usage

```
# 1) Pull data + auto-detect + anomalies -> output/account_map_<label>_<date>.json
python run.py <label>

# 2) Render the Markdown audit -> output/audit_<label>_<date>.md
python assemble.py <label>
```

`<label>` is any name you choose for the output files (for example your app name).
Credentials come from `.env` or the environment, not from the label.

## How it adapts per account

- The conversion event of record is detected from `adset.optimization_goal` plus
  `adset.promoted_object.custom_event_type`, not from event volume.
- The naming convention is auto-fitted by regex with a confidence score. It
  recognizes generic tokens and delimiter-based structured schemas without
  hardcoding any client-specific convention.
- Campaign and ad-set structure come from daily delivery rows, not names, so it
  can answer how many campaigns and ad sets were running at each point in time.
- The velocity threshold is derived per account from the median active CPA.
- Anomaly detection requires at least 6 months of baseline before firing.

## Want it run for you?

RocketShip HQ runs this audit, and acts on it, for clients. See
[rocketshiphq.com](https://www.rocketshiphq.com).

## License

MIT. See [LICENSE](LICENSE).
