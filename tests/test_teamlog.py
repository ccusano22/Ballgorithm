"""Checks of the Teams tab's game log (model/teamlog.py).

1. Graded games are kept on every date; ungraded games only on the latest slate (older ones never got a final).
2. Each game keeps the fields the page reads, with optional ones left out when empty.
"""
import json, os, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "model"))
import teamlog as T


def game(gid, home, away, margin, score=None, hammer=None):
    g = {"id": gid, "home": home, "away": away, "home_conf": "A", "away_conf": "B", "neutral": False, "tip": "7 PM ET",
         "sources": {"hasla": {"margin": margin + 1}, "torvik": {"margin": None}},
         "market": {"spread_home": -margin, "total": 140.5},
         "blend": {"margin": margin, "sd": 11.0, "p_home": 0.7, "total": 141.2},
         "pick": {"team": home if margin >= 0 else away}, "tier": "Mid", "hammer": hammer, "result": None}
    if score:
        g["result"] = {"score": score, "tags": [], "hammer": "win" if hammer else None}
    return g


def main():
    with tempfile.TemporaryDirectory() as d:
        slates = {
            "2026-11-05": [game("g1", "Duke", "Army", 20.0, [60, 85]), game("g2", "Yale", "Penn", 3.0)],   # g2 postponed
            "2026-11-06": [game("g3", "Army", "Navy", -2.0, [70, 66], hammer={"team": "Navy", "spread": 2.5}),
                           game("g4", "Duke", "Yale", 9.0)],                                                  # upcoming
        }
        for ds, gs in slates.items():
            json.dump({"date": ds, "games": gs}, open(os.path.join(d, f"slate-{ds}.json"), "w"))
        json.dump({"dates": sorted(slates), "latest": "2026-11-06"}, open(os.path.join(d, "index.json"), "w"))
        out = T.build(d, "now")
        T.save(out, d)
        back = json.load(open(os.path.join(d, "teams.json")))
    ids = [g["id"] for g in back["games"]]
    assert ids == ["g1", "g3", "g4"], ids
    g1, g3, g4 = back["games"]
    assert g1["sc"] == [60, 85] and g1["m"] == 20.0 and g1["sh"] == -20.0 and g1["pk"] == "Duke"
    assert g1["src"] == {"hasla": 21.0}, g1["src"]          # sources with no number are dropped
    assert "n" not in g1 and "tags" not in g1 and "hm" not in g1
    assert g3["hm"] == {"team": "Navy", "spread": 2.5, "res": "win"}
    assert "sc" not in g4 and g4["tip"] == "7 PM ET"
    print("teamlog: ok")


if __name__ == "__main__":
    main()
