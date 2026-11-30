# Claude job radar

A small production pipeline that reads public job boards every week, filters ~2,300 openings down to the handful worth a look, and emails a digest with Claude's assessment of each one against my profile.

I designed it and made every product decision; the code was written together with Claude. It is the pattern I would use for many enterprise document-triage problems: deterministic code first, a cheap model to triage, a strong model to judge with a strict schema, a human reading the output, and measured iterations.

Prompts, comments and the email are in Italian, because the user (me) is.

## How it works

```mermaid
flowchart LR
  A[Public ATS feeds<br/>Greenhouse, Lever, Ashby,<br/>SmartRecruiters, Workday] --> B[Plain code<br/>dedup, title exclusions,<br/>location tiers]
  B -->|Italy| D
  B -->|remote EU / abroad| C[Claude Haiku<br/>triage on titles,<br/>batches of 80]
  C --> D[Claude Sonnet<br/>full assessment via<br/>tool schema, score 1-5]
  D --> E[Weekly email digest]
  D --> F[(state/seen.json<br/>committed by the workflow)]
```

- **Sources** (`radar/sources.py`): official public endpoints of each applicant tracking system; Workday uses its unofficial JSON API.
- **Filters** (`radar/filters.py`): title exclusions and location tiers (Italy, remote Europe, abroad). No model involved, no cost.
- **Triage** (`radar/analyze.py`): Haiku reads only titles and locations in batches and keeps what could fit.
- **Assessment**: Sonnet reads the full posting and the profile and must answer through a tool schema (score, fit summary, blockers, location, pay). A blocker caps the score at 2.
- **Digest** (`radar/digest.py`): matches above the threshold, a below-threshold list, errors grouped by source, run statistics.
- **Runs** on GitHub Actions every Monday (`.github/workflows/radar.yml`).

## What the first full run looked like (30 Nov 2026)

| Stage | Openings |
|---|---:|
| Read from 7 company boards | 2,277 |
| In acceptable locations | 682 |
| Kept by Haiku triage | 113 |
| Assessed by Sonnet in that run (rest carried over) | 68 |
| Scored 3/5 or more | 12 |

Score distribution of the 68: one 4/5, eleven 3/5, forty-three 2/5, thirteen 1/5. The model is told to be strict, and it is.

## Iterations that mattered

1. **Forced tool use was rejected** by the 5.5 models (`tool_choice` "tool" or "any"). Switched to `auto`, asked for the tool in the prompt and validate that it was called; a call without the tool counts as a failure.
2. **Triage was too lenient**: it kept 405 of 663 openings (61%), which would have meant paying Sonnet for hundreds of obvious misses. Tightened the triage prompt and added title exclusions.
3. **The stricter triage dropped the best match** (an Applied AI Architect role in Milan). I caught it by reading the output. Fix: Italian roles skip triage entirely. They are few, so the cost is small, and a miss there is the most expensive error. Recall goes where misses cost the most.
4. **One broken source flooded the email** with identical errors. Errors are now grouped, and a circuit breaker stops assessments after 5 consecutive failures.
5. **Workday answered 429** to GitHub's IP ranges even with slow paging and country filters. The source is switched off rather than worked around.

## Cost

Estimated from prompt sizes and list prices: about 2 to 4.5 US cents per Sonnet assessment (5 to 7k input tokens, 1 to 3k output including reasoning), well under a cent for the whole Haiku triage. A weekly run with only new postings costs cents; the first run, clearing the backlog, cost a few dollars. Logging exact usage per run is the next step.

## Security: no API key stored

The workflow authenticates to the Claude API with **workload identity federation**: GitHub issues a short-lived OIDC token for this repository and branch, and Anthropic exchanges it for temporary credentials. The federation rule matches the token's subject with the numeric IDs of the owner and repository, so forks, other branches or a recreated repository with the same name are rejected. The four identifiers in the repository variables are not secrets. An API key (`JOB_RADAR_ANTHROPIC_KEY`) is supported as a fallback for local runs.

## Setup

1. Fork, then edit `profile.md` (your profile and rules) and `config.yaml` (companies, filters, threshold, email).
2. In the Claude Console, create a federation rule for GitHub Actions on your repository, or add an API key as the `JOB_RADAR_ANTHROPIC_KEY` secret. Federation needs the variables `ANTHROPIC_FEDERATION_RULE_ID`, `ANTHROPIC_ORGANIZATION_ID`, `ANTHROPIC_SERVICE_ACCOUNT_ID` and, if needed, `ANTHROPIC_WORKSPACE_ID`.
3. Add the secrets `GMAIL_ADDRESS` and `GMAIL_APP_PASSWORD` (a Gmail app password, not your account password).
4. Run the workflow manually with *dry_run* on: no email, no state saved, the digest is attached to the run.
5. Set a monthly spend limit on the Claude workspace.

Tests run offline with canned responses for every source and a simulated Claude: `pip install -r requirements.txt pytest && pytest -q`.
