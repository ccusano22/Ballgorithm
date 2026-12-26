"""Checks for the Track record tab's helpers and grading."""
import json, os, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "model"))
import track as T

assert abs(T.dec(-110) - 1.9091) < 1e-3 and abs(T.dec(150) - 2.5) < 1e-9 and abs(T.implied(-110) - 0.5238) < 1e-3
assert abs(T.win_pl(150) - 15) < 1e-9 and abs(T.win_pl(-200) - 5) < 1e-9


def game(gid, margin, sh, score, ml=None, sp=None, sd=11.0):
    g = {"id": gid, "home": "H" + gid, "away": "A" + gid,
         "blend": {"margin": margin, "sd": sd, "p_home": T.E.phi(margin / sd)},
         "sources": {"hasla": {"margin": margin}, "espn": {"margin": margin + 1}, "dratings": {"margin": margin - 1}},
         "market": {"spread_home": sh}, "result": {"score": score}}
    g["pick"] = {"team": g["home"] if margin > 0 else g["away"], "p": max(g["blend"]["p_home"], 1 - g["blend"]["p_home"])}
    if ml:
        g["market"].update(ml_home=ml[0], ml_away=ml[1])
    if sp:
        g["market"].update(sp_home=sp[0], sp_away=sp[1])
    return g


games = [
    game("a", 6, -3.5, [60, 70], ml=(-170, 145), sp=(-105, -115)),   # home pick wins, covers at -105
    game("b", -2, -1.5, [70, 65]),                                     # away pick wins, away +1.5 covers at -110 (assumed)
    game("c", 5, -4.0, [60, 64]),                                      # home pick wins by 4: push against -4
    game("d", 1, 2.5, [70, 60], ml=(110, -130)),                       # home value side (+110) loses
]
with tempfile.TemporaryDirectory() as d:
    with open(os.path.join(d, "slate-2026-12-01.json"), "w") as f:
        json.dump({"date": "2026-12-01", "games": games}, f)
    tr = T.build(d, {"b": {"ml_home": 120, "ml_away": -140}}, "now")
ml, ats = tr["ml"]["all"], tr["ats"]["all"]
assert (ml["w"], ml["l"], ml["priced"]) == (3, 1, 3), ml           # game b priced only through the backfill
assert abs(ml["pl"] - (10 * 100 / 170 + 10 * 100 / 140 - 10)) < 0.01, ml
assert (ats["w"], ats["l"], ats["p"], ats["real"]) == (2, 1, 1, 1), ats
assert abs(ats["pl"] - (10 * 100 / 105 + 10 * 100 / 110 - 10)) < 0.01, ats
v = tr["ml"]["value"]
assert v["n"] >= 1 and v["l"] >= 1, v
assert len(tr["days"]) == 1 and tr["days"][0]["ml"]["w"] == 3
print("all checks pass")
