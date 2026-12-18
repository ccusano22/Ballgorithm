"""Team game logs for the board's Teams tab.

Rebuilt from scratch on every run from the slate files, so it never drifts from them and needs no state of its own.
One entry per game, from the home team's side; the page flips it for the away team.

Writes site/data/teams.json:
  {"updated": <state.json's "updated", so the page can tell it's from the same run>, "latest": "<latest slate date>", "games": [ ... ]}
If the page finds this file missing or from an older run, it builds the same log from the slate files itself.
Each game keeps only what the Teams tab shows:
  id, d (date), h / a (home / away), hc / ac (conferences), n (neutral, only when true),
  m (our blended margin, home side), sd, ph (home win chance), pk (our pick), tier,
  t (our total), sh / mt (DraftKings spread for home / total), src (each source's margin, home side),
  sc ([away, home] final, only once graded), tags (OT etc.), hm (Hammer: team, spread, result).
Games on the latest slate that haven't been graded yet are kept as upcoming (no sc). Older games that never got a
final (postponed, cancelled) are left out.
"""
import json, math, os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SITE = os.path.join(ROOT, "site", "data")


def _load(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return None


def _r(x, k=1):
    # half-up in plain float math, written the same way in the page's fallback, so both give identical numbers
    return None if x is None else math.floor(x * 10 ** k + 0.5) / 10 ** k


def entry(g, date):
    b, r, mk = g["blend"], g.get("result"), g.get("market") or {}
    e = {"id": g["id"], "d": date, "h": g["home"], "a": g["away"], "hc": g.get("home_conf"), "ac": g.get("away_conf"),
         "m": _r(b["margin"]), "sd": _r(b["sd"]), "ph": _r(b["p_home"], 3), "pk": g["pick"]["team"], "tier": g.get("tier"),
         "t": _r(b.get("total")), "sh": mk.get("spread_home"), "mt": mk.get("total"),
         "src": {k: _r(s["margin"]) for k, s in (g.get("sources") or {}).items() if s and s.get("margin") is not None}}
    if g.get("neutral"):
        e["n"] = True
    if g.get("tip"):
        e["tip"] = g["tip"]
    if r:
        e["sc"] = r["score"]
        if r.get("tags"):
            e["tags"] = r["tags"]
    if g.get("hammer"):
        h = g["hammer"]
        e["hm"] = {"team": h["team"], "spread": h["spread"], "res": (r or {}).get("hammer")}
    return {k: v for k, v in e.items() if v is not None and v != {}}


def build(site=SITE, updated=None):
    idx = _load(os.path.join(site, "index.json")) or {}
    dates, latest = sorted(idx.get("dates", [])), idx.get("latest")
    games = []
    for ds in dates:
        sl = _load(os.path.join(site, f"slate-{ds}.json")) or {}
        for g in sl.get("games", []):
            if g.get("result") or ds == latest:
                games.append(entry(g, ds))
    return {"updated": updated, "latest": latest, "games": games}


def save(out, site=SITE):
    with open(os.path.join(site, "teams.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, separators=(",", ":"))


if __name__ == "__main__":
    out = build(updated=(_load(os.path.join(SITE, "state.json")) or {}).get("updated"))
    save(out)
    print(f"teams.json: {len(out['games'])} games, {sum('sc' in g for g in out['games'])} graded")
