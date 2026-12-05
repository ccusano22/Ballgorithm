"""Checks of the long-shot finder (model/longshots.py).

1. The search returns exactly the likeliest parlays at each price (brute force on small random slates).
2. Earned trust: ~0 when our number adds nothing beyond the spread, ~the true share (shrunk n/(n+100)) when it does.
3. The power devig: -110/-110 is 50%, both sides add to 1, long underdogs come out below the even split.
4. Grading: a loss, a push that reprices, an all-push void, a postponed leg on a finished slate.
5. Freezing: a pick with a leg that has tipped stays as it was; a pick with nothing tipped is re-picked.
"""
import itertools, math, os, random, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "model"))
import longshots as L


def rand_legs(rnd, n_games):
    legs = []
    for g in range(n_games):
        for side in ("home", "away")[: rnd.choice((1, 2))]:
            for kind in ("spread", "ml")[: rnd.choice((1, 2))]:
                odds = rnd.choice([-400, -250, -160, -120, -110, -105, 100, 110, 130, 180, 250, 400, 700])
                p = min(0.97, max(0.03, L.implied(odds) * rnd.uniform(0.85, 1.08)))
                legs.append({"id": f"g{g}", "site": side, "kind": kind, "line": -3.5 if kind == "spread" else None,
                             "odds": odds, "p": round(p, 4), "priced": True, "tip_sort": g})
    return legs


def brute(legs, target, top):
    by = {}
    for l in legs:
        by.setdefault(l["id"], []).append(l)
    games = list(by.values())
    best = []
    for k in range(1, min(L.MAX_LEGS, len(games)) + 1):
        for combo in itertools.combinations(games, k):
            for pick in itertools.product(*combo):
                # the finder's payout grid rounds each leg down, so compare on the same grid
                s = sum(math.floor(math.log(L.dec(l["odds"])) * L.RES) for l in pick)
                if s >= math.ceil(math.log(1 + target / 100) * L.RES):
                    best.append(math.prod(l["p"] for l in pick))
    return sorted(best, reverse=True)[:top]


def test_search_matches_brute_force():
    rnd = random.Random(7)
    for trial in range(25):
        legs = rand_legs(rnd, rnd.randint(2, 6))
        got = L.search(legs)
        for t in L.TARGETS:
            want = brute(legs, t, L.TOP)
            have = [c["p"] for c in got[t]]
            assert len(have) == len(want), (trial, t, have, want)
            for a, b in zip(have, want):
                assert abs(a - b) < 1e-4, (trial, t, have, want)
            for c in got[t]:
                assert c["dec"] >= 1 + t / 100 - 1e-9                      # never over-promises the price
                assert len({l["id"] for l in c["legs"]}) == len(c["legs"])  # one leg per game
                assert abs(c["ev"] - (c["p"] * c["dec"] - 1)) < 1e-3


def test_trust():
    rnd = random.Random(3)
    def rows(share, n=1500):
        out = []
        for _ in range(n):
            m = rnd.gauss(0, 10)
            ours = m + rnd.gauss(0, 4)                  # our number disagrees with DK by ~4 points
            act = m + share * (ours - m) + rnd.gauss(0, 11)
            out.append(("2026-11-10", ours, m, act))
        return out
    t0 = L.trust(rows(0.0))
    assert t0["w"] < 0.12 and 10 < t0["sigma"] < 12.5, t0
    t5 = L.trust(rows(0.5))
    assert abs(t5["w"] - 0.5 * 1500 / 1600) < 0.12, t5
    assert L.trust([])["w"] == 0.0


def test_devig():
    assert abs(L.devig(-110, -110) - 0.5) < 1e-9
    for a, b in ((-300, 240), (120, -140), (-2000, 1100)):
        assert abs(L.devig(a, b) + L.devig(b, a) - 1) < 1e-6
    ia, ib = L.implied(900), L.implied(-2000)
    assert L.devig(900, -2000) < ia / (ia + ib)          # long dog below the even split


def game(gid, away_pts, home_pts):
    return {"id": gid, "result": {"score": [away_pts, home_pts]}}


def test_grading():
    legs = [{"id": "a", "site": "home", "kind": "spread", "line": -3.0, "odds": -110},
            {"id": "b", "site": "away", "kind": "ml", "line": None, "odds": 150}]
    c = {"legs": legs}
    G = {"a": game("a", 70, 73), "b": game("b", 80, 75)}                # a pushes, b wins
    r = L.grade(c, G, True)
    assert r["result"] == "won" and abs(r["paid_dec"] - 2.5) < 1e-9 and r["leg_res"] == ["p", "w"]
    G["b"] = game("b", 70, 75)
    assert L.grade(c, G, True)["result"] == "lost"
    assert L.grade(c, {"a": game("a", 70, 73)}, False)["result"] == "pending"
    r = L.grade(c, {"a": game("a", 70, 80)}, True)                       # b postponed on a finished slate
    assert r["result"] == "won" and r["leg_res"] == ["w", "p"]
    assert L.grade({"legs": legs[:1]}, {"a": game("a", 70, 73)}, True)["result"] == "void"


def slate_game(gid, sh, margin, tip, ml=(-150, 130)):
    return {"id": gid, "home": gid + "H", "away": gid + "A", "tip_sort": tip, "neutral": False,
            "market": {"spread_home": sh, "sp_home": -110, "sp_away": -110, "ml_home": ml[0], "ml_away": ml[1]},
            "blend": {"margin": margin, "sd": 12.0, "p_home": 0.6}, "sources": {"x": {"margin": margin}}}


def test_freezing():
    cal = L.trust([])
    games = [slate_game(f"g{i}", -3.5 + i, 3.0, 600 + 30 * i) for i in range(6)]
    first = L.for_slate(games, {g["id"] for g in games}, None, set(), cal)
    pick = first["targets"]["1000"]["pick"]
    assert pick and first["menu"]
    tipped = pick["legs"][0]["id"]
    # later run: that game tipped and the prices on every other game moved
    later = [dict(g, market=dict(g["market"], ml_home=-170, ml_away=145)) for g in games]
    second = L.for_slate(later, {g["id"] for g in later if g["id"] != tipped}, first, {tipped}, cal)
    assert second["targets"]["1000"]["pick"] == pick                    # frozen exactly
    assert all(l["id"] != tipped for l in second["menu"])               # tipped games leave the builder
    third = L.for_slate(later, {g["id"] for g in later}, first, set(), cal)
    assert third["targets"]["1000"]["pick"] != pick                     # nothing tipped: re-picked on new prices


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
