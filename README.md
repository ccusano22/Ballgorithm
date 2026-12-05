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
| ESPN | Public JSON API | Schedule, DraftKings spread, total, moneylines and prices, final scores, BPI matchup predictor |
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
- `model/longshots.py` — the Long shots tab (display only): the likeliest parlays at +500 / +1000 / +1500 / +2000 from DraftKings spreads and moneylines, and the legs for the parlay builder. Each leg's chance is DraftKings' no-vig price, moved toward our number only as far as our number has beaten the spread on graded games. Today's are saved on the slate as `longshots`; the season record goes in `state.json` → `longshots`
- `model/track.py` — the Track record tab (display only): every graded game straight up and against the DraftKings spread, $10 a bet at DraftKings prices (recovered prices from `data/odds_backfill.json` for older slates), rebuilt from the slate files each run into `state.json` → `track`
- `model/teamlog.py` — every game on the board, rebuilt from the slate files each run, for the board's Teams tab; writes `site/data/teams.json`
- `model/names.py`, `model/teams.json` — one name per team, plus every alias seen from other sites
- `site/` — the board page and its data (`site/data/state.json` is the season's single source of truth)
- `tests/test_engine.py` — simulated season check of the learning loop
- `tests/test_momentum.py` — simulated checks of the Momentum Index
- `tests/test_longshots.py` — the long-shot search against brute force, earned trust, devig, grading, freezing
- `tests/test_teamlog.py` — checks of the Teams tab's game log
- `tests/test_track.py` — checks of the Track record's grading and money
- `research/momentum/` — the two-season backtest behind the Momentum Index, with findings
- `research/longshots/backfill_odds.py` — one-time recovery of DraftKings prices for slates from before prices were kept, from the scoreboard snapshots in the repo's history; writes `data/odds_backfill.json` for the finder's backtest

## Adding a team-name alias

If the board's notes say games were skipped for unrecognized names, add the site's spelling to `ALIAS` in
`model/names.py`, mapping it to the name in `model/teams.json`.

## Secrets (Settings → Secrets and variables → Actions)

| Secret | What it's for |
|---|---|
| `CBBD_API_KEY` | CollegeBasketballData.com API key (free) |
| `CBD_USER`, `CBD_EMAIL`, `CBD_PW` | cbbdata account (separate from CollegeBasketballData), which serves T-Rank (Torvik) predictions. Account created Nov 5, 2026; `CBD_USER` is the username, not the email. |
