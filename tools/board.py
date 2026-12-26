#!/usr/bin/env python3
"""Builds the Currency tab's price board from Grinding Gear Games' own public Currency Exchange feed
(https://www.pathofexile.com/developer/docs/reference#currencyexchange). The feed has one file for each finished hour, with what was
really traded. This reads the hours it hasn't seen yet, keeps the last seven days, and writes one small file per league.
Item names come from the game's own data, as published by https://github.com/repoe-fork/poe2"""
import datetime, gzip, json, math, os, re, sys, time, urllib.error, urllib.request

FEED = os.environ.get("BOARD_FEED", "https://web.poecdn.com/api/currency-exchange/poe2")
NAMES = os.environ.get("BOARD_NAMES", "https://raw.githubusercontent.com/repoe-fork/poe2/master/data/base_items.json")
AGENT = "PoE2BuildCheck-prices/1.1 (contact: https://github.com/ToxicNz/poe2-build-check/issues)"
PAUSE = float(os.environ.get("BOARD_PAUSE", "1.5")); NOW = int(os.environ.get("BOARD_NOW", "0")) or int(time.time())
MOST = int(os.environ.get("BOARD_MOST", "90"))  # hours read in one run, so the first few runs share the work of filling a week
HOUR, SPAN, DAYS = 3600, 6 * 3600, 7
C = "Metadata/Items/Currency/"; EX, DIV, CHAOS = C + "CurrencyAddModToRare", C + "CurrencyModValues", C + "CurrencyRerollRare"
OLD = {"standard", "hardcore", "early access", "hc early access"}


def get(url):
    for attempt in range(3):
        try:
            r = urllib.request.Request(url, headers={"User-Agent": AGENT, "Accept-Encoding": "gzip"})
            with urllib.request.urlopen(r, timeout=60) as f:
                b = f.read()
                return json.loads(gzip.decompress(b) if b[:2] == b"\x1f\x8b" else b)
        except urllib.error.HTTPError as e:
            print(f"  {url}: {e}", file=sys.stderr)
            if e.code in (401, 403, 429):  # told to stop, so stop
                return None
        except Exception as e:
            print(f"  {url}: {e}", file=sys.stderr)
        time.sleep(5 * (attempt + 1))
    return None


def group(mid, x):
    """which button on the tab an item goes under"""
    c, n, k, t, a = x["item_class"], x["name"], mid.split("/")[-1], x.get("tags") or [], (x.get("visual_identity") or {}).get("dds_file") or ""
    if c == "SoulCore": return "Runes" if any(z.startswith("rune") for z in t) else "Idols" if "idol" in t else "Soul cores"
    if c.startswith("Uncut"): return "Uncut gems"
    if "Skill Gem" in c: return "Lineage gems"
    if c == "Omen": return "Omens"
    if "/Essence/" in a or "Essence" in k: return "Essences"
    if "DistilledEmotion" in k: return "Emotions"
    if "Catalyst" in n: return "Catalysts"
    if c != "StackableCurrency" or "Splinter" in n or "Shattered" in n or n.endswith(" Key"): return "Keys and fragments"
    if "/Abyss/" in a or "Collarbone" in n: return "Abyss bones"
    if "Verisium" in k or "Flux" in n or "/Expedition" in a: return "Verisium"
    if "/ConquerorsofWraeclast/" in a: return "This league"
    return "Orbs"


def items(out):
    """names, groups and pictures, looked up again once a day or when something new turns up"""
    p = os.path.join(out, "items.json")
    try:
        with open(p, encoding="utf-8") as f: old = json.load(f)
    except Exception: old = {"at": 0, "items": {}}
    def fresh(seen):
        d = get(NAMES)
        if not d: return old
        o = {}
        for mid, x in d.items():
            if mid not in seen or not x.get("name"): continue
            art = ((x.get("visual_identity") or {}).get("dds_file") or "").replace(".dds", "")
            o[mid] = [" ".join(x["name"].split()), group(mid, x), art if re.match(r"^Art/2DItems/[\w/ -]+$", art) else ""]
        n = {"at": NOW, "items": o}
        with open(p, "w", encoding="utf-8", newline="\n") as f: json.dump(n, f, separators=(",", ":"), ensure_ascii=False)
        return n
    return old, fresh


def league_of(markets, known):
    """the current league is the busiest one that isn't permanent, hardcore or private"""
    v = {}
    for m in markets:
        l = m["league"]
        if l.lower() in OLD or l.startswith(("HC ", "SSF", "Solo")) or "(PL" in l: continue
        v[l] = v.get(l, 0) + (m["volume_traded"].get(DIV) or 0)
    best = max(v, key=v.get) if v else ""
    return best if best and v[best] > 0 else known


def hour(markets, league, rate):
    """what changed hands in one hour: item -> [how many, what they came to in exalted]"""
    ms = [m for m in markets if m["league"] == league]
    vol = lambda m, k: m["volume_traded"].get(k) or 0
    for x in (DIV, CHAOS):  # what a divine and a chaos cost, from trades straight against exalted
        for m in ms:
            if set(m["market_pair"]) == {EX, x} and vol(m, x) and vol(m, EX): rate[x] = vol(m, EX) / vol(m, x)
    rate[EX] = 1.0; o = {}
    def add(k, n, v):
        o.setdefault(k, []).append((v / n, n))
    for m in ms:
        a, b = m["market_pair"]; va, vb = vol(m, a), vol(m, b)
        if not va or not vb: continue
        if b in rate and a != EX: add(a, va, vb * rate[b])
        if a in rate and b != EX: add(b, vb, va * rate[a])
        if a == EX or b == EX: add(EX, va if a == EX else vb, float(va if a == EX else vb))
    return {k: [sum(n for _, n in p), sum(n for _, n in p) * middle(p)] for k, p in o.items()}


def middle(ps):
    """the price half of what was traded went under. One silly trade can't move it the way it moves an average"""
    ps = sorted(ps); half = sum(n for _, n in ps) / 2
    for v, n in ps:
        half -= n
        if half <= 0: return v
    return ps[-1][0]


def board(hist, now):
    """one line per item: price now, traded in a day, and 28 points of six hours each"""
    rows = []; first = now - DAYS * 86400
    for mid, hs in hist.items():
        hs = {int(k): v for k, v in hs.items()}; day = [v for t, v in hs.items() if t > now - 86400]
        near, val = [], 0.0
        for t in sorted(hs, reverse=True):  # the newest trades, going back until there's enough to trust
            if t <= now - 3 * 86400: break
            if hs[t][0] > 0: near.append((hs[t][1] / hs[t][0], hs[t][0])); val += hs[t][1]
            if val >= 3000 and t <= now - 3 * HOUR: break
        if not near: continue
        price = middle(near); pts = [[] for _ in range(28)]
        for t, v in hs.items():
            i = (t - 1 - first) // SPAN
            if 0 <= i < 28 and v[0] > 0: pts[i].append((v[1] / v[0], v[0]))
        rows.append((mid, price, sum(v[1] for v in day), [middle(p) if p else None for p in pts]))
    return rows


def main(out):
    os.makedirs(out, exist_ok=True); hp = os.path.join(out, "history.json.gz")
    try:
        with gzip.open(hp, "rt", encoding="utf-8") as f: st = json.load(f)
    except Exception: st = {"next": 0, "league": "", "rates": {}, "hist": {}}
    end = NOW // HOUR * HOUR; t = max(st["next"], end - DAYS * 86400); done = 0
    while t < end and done < MOST:  # the file named t covers the hour that starts then
        if done: time.sleep(PAUSE)
        d = get(f"{FEED}/{t}"); done += 1
        if not d: break
        ms = d.get("markets") or []; cur = league_of(ms, st["league"])
        if cur and cur != st["league"]:
            print("league:", cur); st["league"] = cur
        for l in filter(None, (st["league"], "HC " + st["league"] if st["league"] else "", "Standard", "Hardcore")):
            for k, v in hour(ms, l, st["rates"].setdefault(l, {})).items():
                st["hist"].setdefault(l, {}).setdefault(k, {})[str(t + HOUR)] = [v[0], float(f"{v[1]:.6g}")]
        n = d.get("next_change_id") or 0
        t = n if n > t else t + HOUR
    st["next"] = t; print(f"read {done} hours, up to {datetime.datetime.fromtimestamp(t, datetime.timezone.utc)}")
    if not st["league"]: raise SystemExit("no league found")
    want = [st["league"], "HC " + st["league"], "Standard", "Hardcore"]  # the program knows these as 0 to 3
    for l in list(st["hist"]):
        if l not in want: del st["hist"][l]; continue
        for k in list(st["hist"][l]):
            h = {a: b for a, b in st["hist"][l][k].items() if int(a) > t - DAYS * 86400}
            old = {}  # older than a day: six hours to a point is plenty
            for a, b in h.items():
                s = int(a)
                if s <= t - 86400: s = -(-s // SPAN) * SPAN
                e = old.setdefault(str(s), [0, 0.0]); e[0] += b[0]; e[1] += b[1]
            if old: st["hist"][l][k] = {a: [b[0], float(f"{b[1]:.6g}")] for a, b in old.items()}
            else: del st["hist"][l][k]
    with gzip.open(hp, "wt", encoding="utf-8", compresslevel=9) as f: json.dump(st, f, separators=(",", ":"))
    names, fresh = items(out); seen = {k for l in st["hist"].values() for k in l}
    if NOW - names["at"] > 86400 or any(k not in names["items"] for k in seen) and NOW - names["at"] > 3 * HOUR: names = fresh(seen)
    made = datetime.datetime.fromtimestamp(t, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    for i, l in enumerate(want):
        rows = board(st["hist"].get(l, {}), t); r = {k: v for k, v, _, _ in rows}
        if DIV not in r or len(rows) < 20: print(f"{l}: too quiet for a board"); continue
        best = {}
        for mid, v, day, pts in rows:
            x = names["items"].get(mid)
            if x and (x[0] not in best or best[x[0]][4] < day): best[x[0]] = (x[0], x[1], x[2], v, day, pts)
        with open(os.path.join(out, f"board{i}.txt"), "w", encoding="utf-8", newline="\n") as f:
            f.write(f"BOARD 1\t{l}\t{made}\t{r[DIV]:.5g}\t{r.get(CHAOS, 0):.5g}\n")
            for n, g, art, v, day, pts in sorted(best.values(), key=lambda z: -z[4]):
                f.write("\t".join([n, g, art, f"{v:.4g}", f"{day:.4g}", ",".join("" if p is None else f"{p:.4g}" for p in pts)]) + "\n")
        print(f"{l}: {len(best)} items, 1 divine = {r[DIV]:.4g} exalted; no name for {sum(1 for k, *_ in rows if k not in names['items'])}")


if __name__ == "__main__": main(sys.argv[1] if len(sys.argv) > 1 else "prices")
