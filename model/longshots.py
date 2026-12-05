"""Long-shot finder: the parlays most likely to pay at least +500 / +1000 / +1500 / +2000.

Display only. Nothing here moves the blend, the tiers or the Hammer.

How a leg's chance is set ("earned trust")
  DraftKings' own price is the starting point: both sides of the same bet with the vig taken out (a spread with
  no captured prices is treated as -110 / -110, i.e. 50%). Our blended number then moves that chance only as far
  as it has earned. On every graded game the finder asks how much of the gap between our margin and DraftKings'
  spread actually showed up in the final margin:

      final - DK  ~  w * (ours - DK)          (least squares over every graded game, all counted evenly)

  w = 0 means our number added nothing beyond the spread; w = 1 means trust it fully. The learned w is shrunk
  toward 0 as if 100 extra games had shown no edge (the same n/(n+100) rule the engine uses for its SD), then kept
  between 0 and 1. A leg's chance is DK's no-vig chance plus the shift that w * (ours - DK) makes on a normal curve
  whose width is learned the same way. Each slate uses only games graded before that day.

How a parlay is picked
  One leg per game (so legs are independent), spreads and moneylines both allowed, at most MAX_LEGS legs, nothing
  from a game with a spread above 20 (the Hammer's rule). For each target the search returns the TOP combinations
  with the highest chance of hitting among all that pay at least the target. At a fixed payout that is also the
  best value: expected return = chance x payout - 1, so the likeliest parlay at a price is the one with the most
  expected return at that price. Every combination shows that expected return; most days it is negative, because
  DraftKings' vig compounds with each leg and our number hasn't yet earned enough trust to overcome it.

Record
  The top combination at each target is that day's pick. It freezes once any of its legs tips and is graded from
  the slate's results (a push or a postponed game drops out and the parlay reprices). Days before the finder went
  live are walk-forward backtests on each slate's own numbers, with prices from the repo's scoreboard snapshots
  (data/odds_backfill.json) where they were captured and -110 assumed on spreads where they weren't.
"""
import glob, json, math, os
import engine as E

VERSION = 1
TARGETS = [500, 1000, 1500, 2000]
TOP = 3                                  # combinations shown per target
MAX_LEGS = 8                             # a search bound; the likeliest parlays use far fewer
MAX_SPREAD = E.HAMMER_MAX_SPREAD
PRIOR_N = E.SIGMA_SHRINK_N               # trust and curve width start from "no edge" and SIGMA0, worth 100 games
DEFAULT_PRICE = -110
RES = 200                                # payout grid: steps of 0.5% in log-payout, always rounded down
STAKE = 10.0
P_FLOOR, P_CEIL = 0.005, 0.995
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BACKFILL = os.path.join(ROOT, "data", "odds_backfill.json")


# ---------------- prices ----------------
def implied(a):
    return 100 / (a + 100) if a > 0 else -a / (-a + 100)


def dec(a):
    return 1 + a / 100 if a > 0 else 1 + 100 / -a


def american_of(d):
    if d <= 1:
        return None
    return round((d - 1) * 100) if d >= 2 else round(-100 / (d - 1))


def devig(a, b):
    """No-vig chance of side a, given both sides' American prices: the power method, ia**k + ib**k = 1.

    Chosen on evidence: on 1,065 graded games with both DraftKings moneylines (Nov 5 - Dec 4) it fit the results
    better than the proportional method, which overrates long underdogs (dogs it put at 5-10% won 2.9%; it said
    7.1%, the power method 4.4%). On a -110 / -110 spread both methods give 50%."""
    ia, ib = implied(a), implied(b)
    lo, hi = 0.2, 5.0
    for _ in range(60):
        k = (lo + hi) / 2
        if ia ** k + ib ** k > 1:
            lo = k
        else:
            hi = k
    return ia ** ((lo + hi) / 2)


# ---------------- earned trust ----------------
def graded_rows(site, before=None):
    """(date, our margin, DK's expected margin, final margin) for every graded game with a DK spread, home side."""
    rows = []
    for path in sorted(glob.glob(os.path.join(site, "slate-*.json"))):
        with open(path, encoding="utf-8") as f:
            sl = json.load(f)
        if before and sl["date"] >= before:
            continue
        for g in sl.get("games", []):
            r, mk = g.get("result"), g.get("market") or {}
            if r and mk.get("spread_home") is not None and g.get("blend"):
                away, home = r["score"]
                rows.append((sl["date"], g["blend"]["margin"], -mk["spread_home"], home - away))
    return rows


def trust(rows):
    """How far a leg's chance may move off DraftKings toward our number, learned from graded games."""
    n = len(rows)
    out = {"n": n, "w": 0.0, "w_raw": None, "se": None, "sigma": E.SIGMA0, "mae_ours": None, "mae_dk": None}
    if not n:
        return out
    x = [o - m for _, o, m, _ in rows]
    y = [a - m for _, _, m, a in rows]
    sxx = sum(v * v for v in x)
    sxy = sum(a * b for a, b in zip(x, y))
    w_raw = sxy / sxx if sxx else 0.0
    se = None
    if sxx and n > 1:
        se = math.sqrt(sum((b - w_raw * a) ** 2 for a, b in zip(x, y)) / (n - 1) / sxx)
    w = min(1.0, max(0.0, w_raw * n / (n + PRIOR_N)))
    ss = sum((b - w * a) ** 2 for a, b in zip(x, y))
    sigma = math.sqrt((PRIOR_N * E.SIGMA0 ** 2 + ss) / (PRIOR_N + n))
    out.update(w=round(w, 4), w_raw=round(w_raw, 4), se=round(se, 4) if se is not None else None, sigma=round(sigma, 2),
               mae_ours=round(sum(abs(o - a) for _, o, _, a in rows) / n, 2),
               mae_dk=round(sum(abs(m - a) for _, _, m, a in rows) / n, 2))
    return out


def calibrate(site, before):
    return trust(graded_rows(site, before))


# ---------------- legs ----------------
def _clip(p):
    return min(P_CEIL, max(P_FLOOR, p))


def legs_for(g, cal, need_price=True, max_spread=MAX_SPREAD):
    """Every spread and moneyline leg on this game that DraftKings prices, with the finder's chance for each.
    max_spread=None keeps games of any spread (the parlay builder's menu)."""
    mk = g.get("market") or {}
    sh = mk.get("spread_home")
    if sh is None or (max_spread is not None and abs(sh) > max_spread) or not g.get("blend"):
        return []
    w, s = cal["w"], cal["sigma"]
    m_dk, m_ours = -sh, g["blend"]["margin"]
    m_use = m_dk + w * (m_ours - m_dk)
    bsd = g["blend"]["sd"]
    srcs = [v["margin"] for v in (g.get("sources") or {}).values() if v and v.get("margin") is not None]
    base = {"id": g["id"], "tip": g.get("tip"), "tip_sort": g.get("tip_sort"), "neutral": bool(g.get("neutral")),
            "big": abs(sh) > MAX_SPREAD}
    out = []
    for side, sg in (("home", 1), ("away", -1)):
        other = "away" if side == "home" else "home"
        line = sh if side == "home" else -sh
        team = {"team": g[side], "opp": g[other], "site": side}
        # spread: DK's no-vig chance to cover, moved by w * (ours - DK) on the learned curve (DK's own line sits at 50%)
        a, b = mk.get(f"sp_{side}"), mk.get(f"sp_{other}")
        price = q = None
        if a is not None and b is not None:
            price, q, priced = a, devig(a, b), True
        elif not need_price:
            price, q, priced = DEFAULT_PRICE, 0.5, False
        if price is not None:
            p = _clip(q + E.phi((sg * m_use + line) / s) - 0.5)
            out.append({**base, **team, "kind": "spread", "line": line, "odds": price, "priced": priced,
                        "p": round(p, 4), "q": round(q, 4), "blend_p": round(E.phi((sg * m_ours + line) / bsd), 4),
                        "agree": sum(1 for v in srcs if sg * v + line > 0), "n": len(srcs)})
        # moneyline: DK's no-vig chance to win, moved the same way
        a, b = mk.get(f"ml_{side}"), mk.get(f"ml_{other}")
        if a is not None and b is not None:
            q = devig(a, b)
            p = _clip(q + E.phi(sg * m_use / s) - E.phi(sg * m_dk / s))
            bp = g["blend"]["p_home"] if side == "home" else 1 - g["blend"]["p_home"]
            out.append({**base, **team, "kind": "ml", "line": None, "odds": a, "priced": True,
                        "p": round(p, 4), "q": round(q, 4), "blend_p": round(bp, 4),
                        "agree": sum(1 for v in srcs if sg * v > 0), "n": len(srcs)})
    return out


# ---------------- search ----------------
def summarize(legs):
    legs = sorted(legs, key=lambda l: (l.get("tip_sort") or 0, -l["p"]))
    d = math.prod(dec(l["odds"]) for l in legs)
    p = math.prod(l["p"] for l in legs)
    return {"legs": legs, "odds": american_of(d), "dec": round(d, 3), "p": round(p, 5), "ev": round(p * d - 1, 4),
            "fair": american_of(1 / p) if p > 0 else None, "priced": all(l["priced"] for l in legs)}


def search(cands, targets=TARGETS, top=TOP, max_legs=MAX_LEGS):
    """{target: [combination, ...]}: the `top` likeliest parlays paying at least each target, one leg per game.

    Dynamic program over (legs used, payout so far on a log grid rounded down), keeping the `top` likeliest partial
    parlays per cell. That is exact for the top-`top`: if a parlay's partial version were pushed out of its cell by
    `top` likelier ones, each of those plus the same remaining legs would also beat it."""
    U = {t: math.ceil(math.log(1 + t / 100) * RES) for t in targets}
    umax = max(U.values())
    groups = {}
    for c in cands:
        if 0 < c["p"] < 1:
            groups.setdefault(c["id"], []).append(c)
    dp = [dict() for _ in range(max_legs + 1)]
    dp[0][0] = [(0.0, ())]
    for items in groups.values():
        steps = [(c, int(math.floor(math.log(dec(c["odds"])) * RES)), math.log(c["p"])) for c in items]
        for k in range(max_legs - 1, -1, -1):
            src = dp[k]
            if not src:
                continue
            dst = dp[k + 1]
            for s, lst in src.items():
                for c, ds, lp in steps:
                    s2 = min(umax, s + ds)
                    cur = dst.get(s2)
                    if cur is None:
                        cur = dst[s2] = []
                    for lp0, legs in lst:
                        v = lp0 + lp
                        if len(cur) < top:
                            cur.append((v, legs + (c,)))
                            cur.sort(key=lambda e: -e[0])
                        elif v > cur[-1][0]:
                            cur[-1] = (v, legs + (c,))
                            cur.sort(key=lambda e: -e[0])
                        else:
                            break                       # lst is sorted, so nothing further can get in
    out = {}
    for t in targets:
        pool = [e for k in range(1, max_legs + 1) for s, lst in dp[k].items() if s >= U[t] for e in lst]
        pool.sort(key=lambda e: -e[0])
        out[t] = [summarize(list(legs)) for _, legs in pool[:top]]
    return out


def key(c):
    return tuple(sorted((l["id"], l["kind"], l["site"]) for l in c["legs"])) if c else None


# ---------------- slates ----------------
def for_slate(games, fresh_ids, old, locked_ids, cal):
    """Today's long shots. A combination with a leg that has tipped stays exactly as it was; the rest are re-picked
    from the games that haven't tipped, with the newest lines."""
    live = [g for g in games if g["id"] in fresh_ids and not g.get("result")]
    menu = [l for g in live for l in legs_for(g, cal, need_price=True, max_spread=None)]   # the parlay builder's legs
    cands = [l for l in menu if not l["big"]]
    found = search(cands)
    oldT = (old or {}).get("targets") or {}
    frozen = lambda c: bool(c) and any(l["id"] in locked_ids for l in c["legs"])
    out = {"v": VERSION, "trust": cal, "legs": len(cands), "games": len({c["id"] for c in cands}), "targets": {},
           "menu": [{k: v for k, v in l.items() if k not in ("tip", "neutral")} for l in menu]}
    for t in TARGETS:
        o = oldT.get(str(t)) or {}
        fresh = list(found[t])
        pick = o.get("pick") if frozen(o.get("pick")) else None
        if pick is None and fresh:
            pick = fresh.pop(0)
        alts = [c for c in (o.get("alts") or []) if frozen(c)]
        seen = {key(pick)} | {key(c) for c in alts}
        for c in fresh:
            if len(alts) >= TOP - 1:
                break
            if key(c) not in seen:
                alts.append(c)
                seen.add(key(c))
        out["targets"][str(t)] = {"pick": pick, "alts": alts[:TOP - 1]}
    return out


def backtest(sl, cal, backfill):
    """What the finder would have picked from this slate's own numbers (prices backfilled where captured)."""
    games = []
    for g in sl.get("games", []):
        mk = dict(g.get("market") or {})
        for k, v in (backfill.get(g["id"]) or {}).items():
            mk.setdefault(k, v)
        games.append({**g, "market": mk})
    cands = [l for g in games for l in legs_for(g, cal, need_price=False)]
    found = search(cands)
    return {"v": VERSION, "trust": cal, "legs": len(cands), "games": len({c["id"] for c in cands}),
            "targets": {str(t): {"pick": found[t][0] if found[t] else None, "alts": found[t][1:]} for t in TARGETS}}


# ---------------- grading ----------------
def grade_leg(l, games):
    r = (games.get(l["id"]) or {}).get("result")
    if not r:
        return None
    away, home = r["score"]
    mt = (home - away) if l["site"] == "home" else (away - home)
    if l["kind"] == "ml":
        return "w" if mt > 0 else "l"
    c = mt + l["line"]
    return "w" if c > 0 else "p" if c == 0 else "l"


def grade(c, games, slate_done):
    res = [grade_leg(l, games) for l in c["legs"]]
    if slate_done:
        res = [r or "p" for r in res]                  # never got a final (postponed): drops out like a push
    if "l" in res:
        return {"result": "lost", "leg_res": res, "paid_dec": None}
    if None in res:
        return {"result": "pending", "leg_res": res, "paid_dec": None}
    won = [l for l, r in zip(c["legs"], res) if r == "w"]
    if not won:
        return {"result": "void", "leg_res": res, "paid_dec": None}
    return {"result": "won", "leg_res": res, "paid_dec": round(math.prod(dec(l["odds"]) for l in won), 3)}


# ---------------- season record ----------------
def _save(path, obj):                       # same format as run_daily.jsave
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)


def refresh(site, state, today_iso):
    """Grade every day's long shots and rebuild the season record into state['longshots'].

    A slate built by the finder carries its own live long shots. Any earlier slate gets a walk-forward backtest
    (trust learned only from games graded before that day), written onto the slate once as `longshots` with
    backtest: true, so the board can show it the same way."""
    try:
        with open(BACKFILL, encoding="utf-8") as f:
            backfill = json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        backfill = {}
    rows = graded_rows(site)
    days, launch = {}, None
    acc = {str(t): {"all": [], "live": []} for t in TARGETS}
    for path in sorted(glob.glob(os.path.join(site, "slate-*.json"))):
        with open(path, encoding="utf-8") as f:
            sl = json.load(f)
        ds = sl["date"]
        ls = sl.get("longshots")
        if not ls or (ls.get("backtest") and ls.get("v") != VERSION):
            if ds >= today_iso or not sl.get("games"):
                continue                               # today's slate is the live finder's job
            ls = backtest(sl, trust([r for r in rows if r[0] < ds]), backfill)
            ls["backtest"] = True
            sl["longshots"] = ls
            _save(path, sl)
        bt = bool(ls.get("backtest"))
        if not bt and launch is None:
            launch = ds
        G = {g["id"]: g for g in sl.get("games", [])}
        picks = {}
        for t in map(str, TARGETS):
            c = ((ls.get("targets") or {}).get(t) or {}).get("pick")
            if not c:
                picks[t] = None
                continue
            gr = grade(c, G, bool(sl.get("graded")))
            picks[t] = {"odds": c["odds"], "p": c["p"], "ev": c["ev"], "n": len(c["legs"]), "priced": c.get("priced", True),
                        **gr}
            if gr["result"] in ("won", "lost"):
                for scope in ("all",) + (() if bt else ("live",)):
                    acc[t][scope].append((c, gr))
        days[ds] = {"backtest": bt, "w": (ls.get("trust") or {}).get("w"), "legs": ls.get("legs"),
                    "games": ls.get("games"), "picks": picks}
    summary = {}
    for t in map(str, TARGETS):
        summary[t] = {}
        for scope, done in acc[t].items():
            legs = [(l, r) for c, gr in done for l, r in zip(c["legs"], gr["leg_res"]) if r in ("w", "l")]
            summary[t][scope] = {
                "n": len(done), "won": sum(gr["result"] == "won" for _, gr in done),
                "exp": round(sum(c["p"] for c, _ in done), 2),
                "pl": round(sum(STAKE * (gr["paid_dec"] - 1) if gr["result"] == "won" else -STAKE for _, gr in done), 2),
                "legs": len(legs), "legs_won": sum(r == "w" for _, r in legs),
                "legs_exp": round(sum(l["p"] for l, _ in legs), 2)}
    state["longshots"] = {"v": VERSION, "targets": TARGETS, "launch": launch,
                          "trust": trust([r for r in rows if r[0] < today_iso]),
                          "rules": {"top": TOP, "max_legs": MAX_LEGS, "max_spread": MAX_SPREAD, "prior_n": PRIOR_N,
                                    "default_price": DEFAULT_PRICE, "stake": STAKE},
                          "days": days, "summary": summary}
    return state["longshots"]
