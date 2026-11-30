"""Track record (moneyline and against the spread) and the long-shot finder.

Everything here is rebuilt from the slate files on every run, so it never drifts from what the board showed.
Nothing in this module moves the blend, the tiers or the Hammer.

  Moneyline   every graded game: our pick straight up, and the "value side" (whichever team our chance beats
              DraftKings' price on, favorite or underdog). Profit is $10 a bet at DraftKings' moneyline.
  Spread      every graded game with a DraftKings spread: the side our blended margin likes, graded against
              that spread. Profit is $10 a bet at DraftKings' spread price (-110 when the price wasn't captured).
  Long shots  the parlay most likely to hit at +500 / +1000 / +2000 from spread and moneyline legs on games that
              haven't tipped: one leg per game, at most 6, every leg priced better than our own chance says it
              should be. Frozen once any leg tips; graded from the slate's results. Days before the finder
              launched are backtests on the same numbers.
"""
import glob, json, math, os, statistics
import engine as E

TARGETS = [500, 1000, 2000]
SCOPES = ("spread", "mix")             # spreads only; spreads and moneylines
MAX_LEGS = 6
MIN_EDGE = 0.02                        # a leg's chance must beat DraftKings' implied chance by 2 points
MAX_SPREAD = E.HAMMER_MAX_SPREAD        # same cutoff as the Hammer: no legs from games with a spread above 20
DEFAULT_PRICE = -110
RES = 1000                             # price grid for the parlay search: log-odds steps of 0.001 (rounding down, so never over-promises)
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


def american_of(d):
    return round((d - 1) * 100) if d >= 2 else round(-100 / (d - 1))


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


# ---------------- finder ----------------
def legs_for(g, scope):
    """Every leg on this game that our chance prices better than DraftKings does."""
    mk = g.get("market") or {}
    sh = mk.get("spread_home")
    if sh is None or abs(sh) > MAX_SPREAD or not g.get("blend"):
        return []
    m, sd = g["blend"]["margin"], g["blend"]["sd"]
    srcs = [v["margin"] for v in g["sources"].values() if v and v.get("margin") is not None]
    out = []
    for side in ("home", "away"):
        team, opp = g[side], g["away" if side == "home" else "home"]
        mt = m if side == "home" else -m                        # our expected margin for this team
        line = sh if side == "home" else -sh                    # this team's spread
        st = [v if side == "home" else -v for v in srcs]
        price = sp_price(mk, side)
        a = price if price is not None else DEFAULT_PRICE
        p = E.phi((mt + line) / sd)
        if p - implied(a) >= MIN_EDGE:
            out.append({"id": g["id"], "team": team, "opp": opp, "kind": "spread", "line": line, "odds": a,
                        "priced": price is not None, "p": round(p, 4), "edge": round(p - implied(a), 4),
                        "agree": sum(1 for v in st if v + line > 0), "n": len(st), "site": side})
        if scope == "mix":
            a = ml_price(mk, side)
            if a is not None:
                p = g["blend"]["p_home"] if side == "home" else 1 - g["blend"]["p_home"]
                if p - implied(a) >= MIN_EDGE:
                    out.append({"id": g["id"], "team": team, "opp": opp, "kind": "ml", "line": None, "odds": a,
                                "priced": True, "p": round(p, 4), "edge": round(p - implied(a), 4),
                                "agree": sum(1 for v in st if v > 0), "n": len(st), "site": side})
    return out


def best_parlay(cands, target_dec, max_legs=MAX_LEGS):
    """Highest joint chance (legs treated as independent) among parlays paying at least target_dec, one leg per game."""
    U = math.ceil(math.log(target_dec) * RES)
    groups = {}
    for c in cands:
        groups.setdefault(c["id"], []).append(c)
    dp = [[None] * (U + 1) for _ in range(max_legs + 1)]
    dp[0][0] = (0.0, ())
    for items in groups.values():
        nx = [row[:] for row in dp]
        for k in range(max_legs):
            for s in range(U + 1):
                cur = dp[k][s]
                if cur is None:
                    continue
                for c in items:
                    s2 = min(U, s + int(math.floor(math.log(dec(c["odds"])) * RES)))
                    lp = cur[0] + math.log(c["p"])
                    ex = nx[k + 1][s2]
                    if ex is None or lp > ex[0]:
                        nx[k + 1][s2] = (lp, cur[1] + (c,))
        dp = nx
    best = None
    for k in range(1, max_legs + 1):
        c = dp[k][U]
        if c and (best is None or c[0] > best[0]):
            best = c
    return sorted(best[1], key=lambda c: -c["p"]) if best else None


def parlay_summary(legs):
    d = math.prod(dec(l["odds"]) for l in legs)
    p = math.prod(l["p"] for l in legs)
    return {"legs": legs, "odds": american_of(d), "dec": round(d, 3), "p": round(p, 4),
            "implied": round(1 / d, 4), "priced": all(l["priced"] for l in legs)}


def find(games):
    """{scope: {"n": candidates, "500": parlay|None, ...}} for these (untipped) games."""
    res = {}
    for scope in SCOPES:
        cands = [l for g in games for l in legs_for(g, scope)]
        res[scope] = {"n": len(cands), "games": len({c["id"] for c in cands})}
        for t in TARGETS:
            legs = best_parlay(cands, 1 + t / 100)
            res[scope][str(t)] = parlay_summary(legs) if legs else None
    return res


def slate_longshots(games, eligible, old=None, locked_ids=()):
    """Long shots for today's slate. A parlay with a leg that has tipped stays as it was; the rest are re-picked
    from the games that haven't tipped."""
    live = [g for g in games if g["id"] in eligible and not g.get("result")]
    fresh = find(live)
    if not old:
        return fresh
    for scope in SCOPES:
        for t in map(str, TARGETS):
            o = (old.get(scope) or {}).get(t)
            if o and any(l["id"] in locked_ids for l in o["legs"]):
                fresh[scope][t] = o
    return fresh


def grade_leg(l, games):
    g = games.get(l["id"])
    r = (g or {}).get("result")
    if not r:
        return None
    away, home = r["score"]
    mt = (home - away) if l["site"] == "home" else (away - home)
    if l["kind"] == "ml":
        return "w" if mt > 0 else "l"
    c = mt + l["line"]
    return "w" if c > 0 else "p" if c == 0 else "l"


def grade_parlay(par, games, slate_done):
    res = [grade_leg(l, games) for l in par["legs"]]
    if slate_done:
        res = [r or "p" for r in res]                  # a game that never got a final (postponed) drops out
    if "l" in res:
        return "lost", res, None
    if None in res:
        return "pending", res, None
    live = [l for l, r in zip(par["legs"], res) if r == "w"]
    if not live:
        return "void", res, None
    return "won", res, round(math.prod(dec(l["odds"]) for l in live), 3)


# ---------------- build ----------------
def build(site, raw_markets=None, updated=None):
    """Rebuild the whole track record from site/data/slate-*.json. raw_markets(date) -> {game_id: market} fills
    prices missing from older slates (captured before prices were stored)."""
    ml_all, ml_val, ats_all = agg(), agg(), agg()
    ml_b = {b: agg() for b in ML_BUCKETS}
    val_b = {b: agg() for b in VALUE_BUCKETS}
    ats_b = {b: agg() for b in EDGE_BUCKETS}
    ats_line = {b: agg() for b in LINE_BUCKETS}
    ats_unan = agg()
    days, finder = [], []
    launch = None
    for path in sorted(glob.glob(os.path.join(site, "slate-*.json"))):
        with open(path, encoding="utf-8") as f:
            sl = json.load(f)
        ds = sl["date"]
        G = {g["id"]: g for g in sl.get("games", [])}
        extra = {}
        if raw_markets and any(not any(k in (g.get("market") or {}) for k in ("ml_home", "ml_away", "sp_home"))
                               for g in G.values()):
            try:
                extra = raw_markets(ds) or {}
            except Exception:
                extra = {}
        for gid, g in G.items():
            mk = g.get("market")
            x = extra.get(gid)
            if mk and x:
                for k in ("ml_home", "ml_away", "sp_home", "sp_away"):
                    if k not in mk and k in x and (not k.startswith("sp") or x.get("spread_home") == mk.get("spread_home")):
                        mk[k] = x[k]
                        mk.setdefault("backfilled", True)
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
        # long shots: the slate's own (live) or a backtest on the same numbers
        ls = sl.get("longshots")
        backtest = ls is None
        if ls and launch is None:
            launch = ds
        if backtest:
            ls = find(list(G.values()))
        slate_done = bool(sl.get("graded"))
        for scope in SCOPES:
            for t in TARGETS:
                par = (ls.get(scope) or {}).get(str(t))
                if not par:
                    continue
                status, res, paid = grade_parlay(par, G, slate_done)
                finder.append({"date": ds, "scope": scope, "target": t, "backtest": backtest, **par,
                               "result": status, "leg_res": res, "paid_dec": paid})
    # finder summary by scope and target
    fsum = {}
    for scope in SCOPES:
        fsum[scope] = {}
        for t in TARGETS:
            rows = [f for f in finder if f["scope"] == scope and f["target"] == t and f["result"] in ("won", "lost")]
            legs = [(l, r) for f in rows for l, r in zip(f["legs"], f["leg_res"]) if r in ("w", "l")]
            pl = sum(STAKE * (f["paid_dec"] - 1) if f["result"] == "won" else -STAKE for f in rows)
            live = [f for f in rows if not f["backtest"]]
            fsum[scope][str(t)] = {
                "n": len(rows), "won": sum(f["result"] == "won" for f in rows), "pl": round(pl, 2),
                "live_n": len(live), "live_won": sum(f["result"] == "won" for f in live),
                "exp": round(sum(f["p"] for f in rows), 2),
                "legs": len(legs), "legs_won": sum(r == "w" for _, r in legs),
                "legs_exp": round(statistics.mean(l["p"] for l, _ in legs), 4) if legs else None}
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
        "finder": {"launch": launch, "rows": finder, "summary": fsum, "targets": TARGETS,
                   "max_legs": MAX_LEGS, "min_edge": MIN_EDGE, "max_spread": MAX_SPREAD},
    }
