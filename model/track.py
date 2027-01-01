"""Track record: moneyline and against the spread, rebuilt from the slate files on every run, so it never drifts
from what the board showed. Nothing in this module moves the blend, the tiers or the Hammer. (The Long shots tab has
its own module, longshots.py.)

  Moneyline   every graded game: our pick straight up, and the "value side" (whichever team our chance beats
              DraftKings' price on, favorite or underdog). Profit is $10 a bet at DraftKings' moneyline.
  Spread      every graded game with a DraftKings spread: the side our blended margin likes, graded against
              that spread. Profit is $10 a bet at DraftKings' spread price (-110 when the price wasn't captured).
"""
import glob, json, os
import engine as E

DEFAULT_PRICE = -110
STAKE = 10.0
ML_BUCKETS = [(0.5, 0.6), (0.6, 0.7), (0.7, 0.8), (0.8, 0.9), (0.9, 1.01)]
EDGE_BUCKETS = [(0, 2), (2, 4), (4, 6), (6, 99)]
VALUE_BUCKETS = [(0, 0.05), (0.05, 0.10), (0.10, 1.0)]
LINE_BUCKETS = [(0, 10), (10, 20), (20, 99)]


# ---------------- prices ----------------
def implied(a):
    return 100 / (a + 100) if a > 0 else -a / (-a + 100)


def dec(a):
    return 1 + a / 100 if a > 0 else 1 + 100 / -a


def win_pl(a):
    return STAKE * (dec(a) - 1)


# ---------------- per-game reads ----------------
def team_side(g, team):
    return "home" if team == g["home"] else "away"


def ml_price(mk, side):
    return (mk or {}).get(f"ml_{side}")


def sp_price(mk, side):
    return (mk or {}).get(f"sp_{side}")


def ats_pick(g):
    """The side our blend likes against the DraftKings spread, or None."""
    mk = g.get("market") or {}
    sh = mk.get("spread_home")
    if sh is None:
        return None
    edge = g["blend"]["margin"] + sh            # blended home margin minus DK's expected home margin
    if abs(edge) < 1e-9:
        return None
    side = "home" if edge > 0 else "away"
    srcs = [v["margin"] for v in g["sources"].values() if v and v.get("margin") is not None]
    agree = sum(1 for v in srcs if (v + sh) * edge > 0)
    price = sp_price(mk, side)
    return {"side": side, "team": g[side], "spread": sh if side == "home" else -sh, "edge": abs(edge),
            "p": E.phi(abs(edge) / g["blend"]["sd"]), "agree": agree, "n": len(srcs),
            "price": price if price is not None else DEFAULT_PRICE, "priced": price is not None}


def value_side(g):
    """The team whose moneyline our chance beats by the most, or None."""
    mk = g.get("market") or {}
    best = None
    for side in ("home", "away"):
        a = ml_price(mk, side)
        if a is None:
            continue
        p = g["blend"]["p_home"] if side == "home" else 1 - g["blend"]["p_home"]
        e = p - implied(a)
        if e > 0 and (best is None or e > best["edge"]):
            best = {"side": side, "team": g[side], "price": a, "p": p, "edge": e}
    return best


# ---------------- aggregation ----------------
def agg():
    return {"n": 0, "w": 0, "l": 0, "p": 0, "priced": 0, "real": 0, "staked": 0.0, "pl": 0.0, "psum": 0.0}


def add(a, res, p, price=None, real=True):
    """res: 'w' | 'l' | 'p'. price None = counted in the record but not in the money. real False = an assumed price."""
    a["n"] += 1
    a["real"] += 1 if (price is not None and real) else 0
    a[res] += 1
    a["psum"] += p
    if price is not None and res != "p":
        a["priced"] += 1
        a["staked"] += STAKE
        a["pl"] += win_pl(price) if res == "w" else -STAKE


def done(a):
    dec_n = a["w"] + a["l"]
    return {"n": a["n"], "w": a["w"], "l": a["l"], "p": a["p"], "priced": a["priced"], "real": a["real"],
            "pl": round(a["pl"], 2), "roi": round(a["pl"] / a["staked"], 4) if a["staked"] else None,
            "avg_p": round(a["psum"] / a["n"], 4) if a["n"] else None,
            "hit": round(a["w"] / dec_n, 4) if dec_n else None}


def bucket_label(lo, hi, unit=""):
    if unit == "%":
        return f"{lo * 100:.0f}%+" if hi >= 1 else f"{lo * 100:.0f}–{hi * 100:.0f}%"
    return f"{lo:g}+ pts" if hi >= 99 else f"{lo:g}–{hi:g} pts"


# ---------------- build ----------------
def build(site, backfill=None, updated=None):
    """Rebuild the whole track record from site/data/slate-*.json. backfill: {game_id: {ml_home, ml_away, sp_home,
    sp_away}} fills prices on slates from before the collector kept them (data/odds_backfill.json, recovered from each
    game's last pre-tip scoreboard snapshot with a matching spread)."""
    backfill = backfill or {}
    ml_all, ml_val, ats_all = agg(), agg(), agg()
    ml_b = {b: agg() for b in ML_BUCKETS}
    val_b = {b: agg() for b in VALUE_BUCKETS}
    ats_b = {b: agg() for b in EDGE_BUCKETS}
    ats_line = {b: agg() for b in LINE_BUCKETS}
    ats_unan = agg()
    days = []
    for path in sorted(glob.glob(os.path.join(site, "slate-*.json"))):
        with open(path, encoding="utf-8") as f:
            sl = json.load(f)
        ds = sl["date"]
        G = {g["id"]: g for g in sl.get("games", [])}
        for gid, g in G.items():
            mk, x = g.get("market"), backfill.get(gid)
            if mk and x:
                for k, v in x.items():
                    mk.setdefault(k, v)
        day = {"date": ds, "ml": agg(), "val": agg(), "ats": agg()}
        for g in G.values():
            r = g.get("result")
            if not r or not g.get("blend"):
                continue
            away, home = r["score"]
            hm = home - away
            mk = g.get("market") or {}
            # moneyline: our pick
            side = team_side(g, g["pick"]["team"])
            won = (hm > 0) == (side == "home")
            p = g["pick"]["p"]
            a = ml_price(mk, side)
            for A in (ml_all, day["ml"]):
                add(A, "w" if won else "l", p, a)
            for b in ML_BUCKETS:
                if b[0] <= p < b[1]:
                    add(ml_b[b], "w" if won else "l", p, a)
            # moneyline: value side
            v = value_side(g)
            if v:
                vw = (hm > 0) == (v["side"] == "home")
                for A in (ml_val, day["val"]):
                    add(A, "w" if vw else "l", v["p"], v["price"])
                for b in VALUE_BUCKETS:
                    if b[0] <= v["edge"] < b[1]:
                        add(val_b[b], "w" if vw else "l", v["p"], v["price"])
            # spread
            s = ats_pick(g)
            if s:
                c = (hm + mk["spread_home"]) * (1 if s["side"] == "home" else -1)
                res = "w" if c > 0 else "p" if c == 0 else "l"
                for A in (ats_all, day["ats"]):
                    add(A, res, s["p"], s["price"], s["priced"])
                for b in EDGE_BUCKETS:
                    if b[0] <= s["edge"] < b[1]:
                        add(ats_b[b], res, s["p"], s["price"], s["priced"])
                for b in LINE_BUCKETS:
                    if b[0] <= abs(mk["spread_home"]) < b[1]:
                        add(ats_line[b], res, s["p"], s["price"], s["priced"])
                if s["n"] >= 3 and s["agree"] == s["n"]:
                    add(ats_unan, res, s["p"], s["price"], s["priced"])
        if day["ml"]["n"] or day["ats"]["n"]:
            days.append({"date": ds, "ml": done(day["ml"]), "val": done(day["val"]), "ats": done(day["ats"])})
    return {
        "updated": updated, "stake": STAKE, "default_price": DEFAULT_PRICE,
        "ml": {"all": done(ml_all), "value": done(ml_val),
               "buckets": [{"label": bucket_label(*b, "%"), **done(ml_b[b])} for b in ML_BUCKETS],
               "value_buckets": [{"label": bucket_label(*b, "%"), **done(val_b[b])} for b in VALUE_BUCKETS]},
        "ats": {"all": done(ats_all), "unanimous": done(ats_unan),
                "buckets": [{"label": bucket_label(*b), **done(ats_b[b])} for b in EDGE_BUCKETS],
                "lines": [{"label": ("Spread " + (f"{b[0]:g}+" if b[1] >= 99 else f"{b[0]:g}–{b[1]:g}")), **done(ats_line[b])}
                          for b in LINE_BUCKETS]},
        "days": days,
    }
