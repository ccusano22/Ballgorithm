"""Checks for the long-shot finder and the track record helpers."""
import itertools, math, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "model"))
import track as T
import run_daily as R

# prices
assert R.american("-250") == -250 and R.american("+180") == 180 and R.american("EVEN") == 100
assert R.american("OFF") is None and R.american("") is None and R.american(None) is None
assert abs(T.dec(-110) - 1.9091) < 1e-3 and abs(T.dec(150) - 2.5) < 1e-9 and abs(T.implied(-110) - 0.5238) < 1e-3
assert T.american_of(2.5) == 150 and T.american_of(1.5) == -200


def game(i, margin, sh, ml_home=None, ml_away=None, sd=11.0):
    p_home = T.E.phi(margin / sd)
    return {"id": f"g{i}", "home": f"H{i}", "away": f"A{i}", "blend": {"margin": margin, "sd": sd, "p_home": p_home},
            "sources": {"hasla": {"margin": margin}, "espn": {"margin": margin + 1}, "dratings": {"margin": margin - 1}},
            "market": {"spread_home": sh, "sp_home": -110, "sp_away": -110,
                       **({"ml_home": ml_home} if ml_home else {}), **({"ml_away": ml_away} if ml_away else {})}}


games = [game(i, m, sh, mh, ma) for i, (m, sh, mh, ma) in enumerate([
    (8, -4.5, -200, 165), (-3, -1.5, -125, 105), (12, -9.5, -500, 360), (2, 2.5, 120, -140),
    (5, -1.5, -130, 110), (-6, 3.5, 150, -180), (25, -22.5, None, None)])]

# legs: only priced better than our chance, and never from a game with a spread above 20
for scope in T.SCOPES:
    for g in games:
        for l in T.legs_for(g, scope):
            assert l["p"] - T.implied(l["odds"]) >= T.MIN_EDGE - 1e-9
            assert abs(g["market"]["spread_home"]) <= T.MAX_SPREAD
            assert scope == "mix" or l["kind"] == "spread"
assert not T.legs_for(games[-1], "mix")

# finder: pays at least the target, one leg per game, and no better parlay exists (brute force)
cands = [l for g in games for l in T.legs_for(g, "mix")]
for t in T.TARGETS:
    best = T.best_parlay(cands, 1 + t / 100)
    if best is None:
        continue
    assert len({l["id"] for l in best}) == len(best) <= T.MAX_LEGS
    d = math.prod(T.dec(l["odds"]) for l in best)
    assert d >= 1 + t / 100 - 1e-9, (t, d)
    pbest = math.prod(l["p"] for l in best)
    for k in range(1, T.MAX_LEGS + 1):
        for combo in itertools.combinations(cands, k):
            if len({c["id"] for c in combo}) < k:
                continue
            if math.prod(T.dec(c["odds"]) for c in combo) >= (1 + t / 100) * 1.01:
                assert math.prod(c["p"] for c in combo) <= pbest + 1e-9, (t, combo)
    print("finder ok", t, f"+{T.american_of(d)}", f"{pbest:.3f}", [(l['team'], l['kind']) for l in best])

# grading: a push drops out and reprices, a loss sinks it, an unfinished game keeps it pending
par = T.parlay_summary([{"id": "x", "site": "home", "kind": "spread", "line": -3, "odds": -110, "p": 0.6, "priced": True},
                        {"id": "y", "site": "away", "kind": "ml", "line": None, "odds": 150, "p": 0.45, "priced": True}])
res = lambda a, h: {"result": {"score": [a, h]}}
st, legs, paid = T.grade_parlay(par, {"x": res(60, 63), "y": res(70, 65)}, True)
assert st == "won" and legs == ["p", "w"] and abs(paid - 2.5) < 1e-9, (st, legs, paid)
st, legs, _ = T.grade_parlay(par, {"x": res(60, 70), "y": res(60, 65)}, True)
assert st == "lost"
st, legs, _ = T.grade_parlay(par, {"x": res(60, 70)}, False)
assert st == "pending"
st, legs, _ = T.grade_parlay(par, {"x": res(60, 63)}, True)
assert st == "void"
print("all checks pass")
