# The Ballgorithm

NCAA Division I men's basketball predictions, built and graded automatically every day.

## What runs, and when

GitHub Actions runs `.github/workflows/daily.yml` twice a day:

| Run | Eastern time (standard / daylight) | What it does |
|---|---|---|
| Morning | 5:40 AM / 6:40 AM | Pulls final scores, grades every pending game, builds today's slate |
| Afternoon | 3:20 PM / 4:20 PM | Pulls fresh lines and projections, re-blends games that haven't tipped, re-picks the Hammer among them |

GitHub sometimes starts scheduled runs 10–30 minutes late. Either run can be started by hand from the
**Actions** tab → *Daily collect and build* → *Run workflow*.

A Claude scheduled task publishes `site/` to the board artifact after each run.

## Sources

| Source | How it's collected | Notes |
|---|---|---|
| ESPN | Public JSON API | Schedule, DraftKings spread and total, final scores, BPI matchup predictor |
| DRatings | Plain page fetch, "Upcoming Games" table | Projected score for each team and win chance |
| Massey | Headless browser, games page | Median margin, median total and win chance |
| Torvik | cbbdata API (barttorvik.com blocks GitHub) | **Dormant:** as of Nov 2026 cbbdata's T-Rank data stops after 2024-25. Collected every run; joins the blend automatically if numbers return |
| Haslametrics | Headless browser, ratings page; plus `ratings.xml` | "This week's expected outcomes"; the XML carries every column, including Momentum (overall, offense, defense) for the Momentum Index |
| CBBD | CollegeBasketballData.com API | Adjusted efficiency ratings and pace; margins derived, used once both teams have 5 games |

Each source is collected independently. If one fails, the others still run, and the board's notes say which
one was missing. `data/raw/<date>/status.json` records what worked on every run.

## Layout

- `collect/collect.py` — collection (writes `data/raw/<date>/`)
- `model/engine.py` — blend, SD, tiers, source weighting, grading, Hammer
- `model/run_daily.py` — grade what finished, build or refresh today's slate
- `model/momentum.py` — Momentum Index (who is hot or cold, display only); writes `site/data/momentum.json` and a daily snapshot to `data/momentum/`
- `model/teamlog.py` — every game on the board, rebuilt from the slate files each run, for the board's Teams tab; writes `site/data/teams.json`
- `model/track.py` — the Track record tab (moneyline and against the spread, $10 a bet at DraftKings prices) and the Long shots tab (the parlay most likely to hit at +500 / +1000 / +2000 from spread and moneyline legs), rebuilt from the slate files each run into `state.json`'s `track` block; today's parlays are saved on the slate as `longshots`
- `model/names.py`, `model/teams.json` — one name per team, plus every alias seen from other sites
- `site/` — the board page and its data (`site/data/state.json` is the season's single source of truth)
- `tests/test_engine.py` — simulated season check of the learning loop
- `tests/test_momentum.py` — simulated checks of the Momentum Index
- `tests/test_teamlog.py` — checks of the Teams tab's game log
- `tests/test_track.py` — checks of the long-shot finder (price, one leg per game, brute-force optimality) and parlay grading
- `research/momentum/` — the two-season backtest behind the Momentum Index, with findings

## Adding a team-name alias

If the board's notes say games were skipped for unrecognized names, add the site's spelling to `ALIAS` in
`model/names.py`, mapping it to the name in `model/teams.json`.

## Secrets (Settings → Secrets and variables → Actions)

| Secret | What it's for |
|---|---|
| `CBBD_API_KEY` | CollegeBasketballData.com API key (free) |
| `CBD_USER`, `CBD_EMAIL`, `CBD_PW` | cbbdata account (separate from CollegeBasketballData), which serves T-Rank (Torvik) predictions. Account created Nov 5, 2026; `CBD_USER` is the username, not the email. |
