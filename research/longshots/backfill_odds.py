"""One-time backfill of DraftKings prices for the long-shot finder's backtest.

Slates built before the collector kept prices only have DraftKings' spread. Every daily run committed its ESPN
scoreboard to data/raw/<date>/, so the repo's history holds each run's snapshot. For every game on a slate this
takes the last snapshot in which the game had not tipped (the same snapshot the slate's line came from) and keeps
its moneyline and spread prices, but only when that snapshot's spread matches the slate's.

Needs the full git history (git fetch --unshallow). Run from the repo root:
    python research/longshots/backfill_odds.py
Writes data/odds_backfill.json: {game_id: {"ml_home", "ml_away", "sp_home", "sp_away"}} (whichever exist).
"""
import glob, json, os, subprocess, sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "model"))
import run_daily as R  # noqa: E402

KEYS = ("ml_home", "ml_away", "sp_home", "sp_away")


def git(*args):
    return subprocess.run(["git", "-C", ROOT, *args], capture_output=True, text=True, check=True).stdout


def snapshots(day):
    rel = f"data/raw/{day}/espn_scoreboard.json"
    for sha in reversed(git("log", "--format=%H", "--", rel).split()):      # oldest first, so later snapshots win
        try:
            yield json.loads(git("show", f"{sha}:{rel}"))
        except (subprocess.CalledProcessError, json.JSONDecodeError):
            continue


def main():
    out, stats = {}, {"games": 0, "ml": 0, "sp": 0}
    for path in sorted(glob.glob(os.path.join(ROOT, "site", "data", "slate-*.json"))):
        with open(path, encoding="utf-8") as f:
            sl = json.load(f)
        day = sl["date"]
        want = {g["id"]: (g.get("market") or {}).get("spread_home") for g in sl.get("games", []) if g.get("market")}
        last = {}
        for sb in snapshots(day):
            for g in R.espn_games(sb, set()):
                gid = R.game_id(day, g["away"], g["home"])
                mk = g.get("market") or {}
                if gid in want and g["state"] == "pre" and any(k in mk for k in KEYS):
                    last[gid] = mk
        for gid, mk in last.items():
            if mk.get("spread_home") != want[gid]:
                continue
            row = {k: mk[k] for k in KEYS if k in mk}
            if row:
                out[gid] = row
                stats["ml"] += "ml_home" in row and "ml_away" in row
                stats["sp"] += "sp_home" in row and "sp_away" in row
        stats["games"] += len(want)
    with open(os.path.join(ROOT, "data", "odds_backfill.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, separators=(",", ":"), sort_keys=True)
    print(f"{stats['games']} slate games with a DraftKings spread; prices found for {len(out)} "
          f"(both moneylines {stats['ml']}, both spread prices {stats['sp']})")


if __name__ == "__main__":
    main()
