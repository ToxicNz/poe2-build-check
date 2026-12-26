#!/usr/bin/env python3
"""Collects Path of Exile 2 prices from poe.ninja's public economy API (https://poe.ninja/docs/api) once an hour
and writes one small text file per league, so PoE2 Build Check never has to call poe.ninja from players' PCs."""
import datetime, json, os, sys, time, urllib.parse, urllib.request

API = os.environ.get("PRICES_API", "https://poe.ninja/poe2/api/economy")
AGENT = "PoE2BuildCheck-prices/1.0 (contact: https://github.com/ToxicNz/poe2-build-check/issues)"
EXCHANGE = "Currency Fragments Abyss UncutGems LineageSupportGems Essences SoulCores Idols Runes Ritual Expedition Delirium Breach Verisium Forgemarks".split()
UNIQUES = "UniqueWeapons UniqueArmours UniqueAccessories UniqueFlasks UniqueCharms UniqueJewels UniqueSanctumRelics UniqueTablets PrecursorTablets".split()
PAUSE = float(os.environ.get("PRICES_PAUSE", "1.5"))


def get(path, **query):
    url = f"{API}/{path}" + ("?" + urllib.parse.urlencode(query, quote_via=urllib.parse.quote) if query else "")
    for attempt in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": AGENT}), timeout=30) as r:
                return json.load(r)
        except Exception as e:
            code = getattr(e, "code", None)
            if code == 404:
                return None
            print(f"  {path} {query}: {e}", file=sys.stderr)
            if code in (401, 403, 429):  # told to stop, so stop
                raise SystemExit("poe.ninja asked us to slow down")
            time.sleep(10 * (attempt + 1))
    return None


def exalted(data):
    """what one unit of this answer's main currency is worth in Exalted Orbs, and one Divine Orb"""
    core = data["core"]; main = core["primary"]; rates = core.get("rates") or {}
    one = 1.0 if main == "exalted" else rates.get("exalted")
    div = one if main == "divine" else (rates.get("divine") and one / rates["divine"])
    return one, div


def clean(s):
    return " ".join(str(s or "").split())


def change(line):
    s = line.get("sparkline") or line.get("sparkLine") or {}
    return round(s.get("totalChange") or 0)


def league(name):
    rows, divine = [], None
    for t in EXCHANGE + UNIQUES:
        ex = t in EXCHANGE
        d = get("exchange/current/overview" if ex else "stash/current/item/overview", league=name, type=t)
        time.sleep(PAUSE)
        if not d or not d.get("lines"):
            continue
        one, div = exalted(d)
        if divine and d["core"]["primary"] == "divine":
            one = divine  # one rate for the whole file
        if not one:
            continue
        if t == "Currency" or not divine:
            divine = div or divine
        names = {i["id"]: i["name"] for i in (d.get("items") or []) + (d["core"].get("items") or [])}
        for l in d["lines"]:
            v = (l.get("primaryValue") or 0) * one
            if v <= 0:
                continue
            if ex:
                n = names.get(l["id"])
                if n:
                    rows.append(["C", clean(n), f"{v:.4g}", f"{(l.get('volumePrimaryValue') or 0) * one:.4g}", change(l)])
            else:
                rows.append(["U", clean(l.get("name")), clean(l.get("baseType")), f"{v:.4g}", l.get("listingCount") or 0, change(l), int(bool(l.get("corrupted"))), clean(l.get("variant"))])
    if divine and not any(r[0] == "C" and r[1] == "Divine Orb" for r in rows):
        rows.append(["C", "Divine Orb", f"{divine:.4g}", "1000", 0])
    if not any(r[0] == "C" and r[1] == "Exalted Orb" for r in rows):
        rows.append(["C", "Exalted Orb", "1", "1000", 0])
    return rows, divine


def main(out):
    try:  # the job is started more often than once an hour, because GitHub skips many of its turns. poe.ninja is still only asked once an hour
        with open(os.path.join(out, "0.txt"), encoding="utf-8") as f: last = datetime.datetime.strptime(f.readline().split("\t")[2], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc)
        if (datetime.datetime.now(datetime.timezone.utc) - last).total_seconds() < 50 * 60: print("prices are less than an hour old"); return
    except (OSError, ValueError, IndexError): pass
    ls = get("leagues") or []
    if not ls:
        raise SystemExit("no leagues")
    normal = ls[0]["id"]; ids = [l["id"] for l in ls]
    want = [normal, "HC " + normal, "Standard", "Hardcore"]  # the program knows these as 0 to 3
    os.makedirs(out, exist_ok=True); now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"); good = 0
    for i, name in enumerate(want):
        path = os.path.join(out, f"{i}.txt")
        if name not in ids:
            continue
        # the permanent leagues move slowly, so they are only asked for every six hours
        if i > 1 and os.path.exists(path) and datetime.datetime.now(datetime.timezone.utc).hour % 6:
            good += 1; continue
        rows, divine = league(name)
        if len(rows) < int(os.environ.get("PRICES_MIN", "150" if i < 2 else "30")) or not divine:
            print(f"{name}: only {len(rows)} prices, keeping the old file"); continue
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(f"PRICES 1\t{name}\t{now}\t{divine:.4g}\n" + "".join("\t".join(map(str, r)) + "\n" for r in rows))
        print(f"{name}: {len(rows)} prices, 1 divine = {divine:.4g} exalted"); good += 1
    if not good:
        raise SystemExit("nothing usable")


main(sys.argv[1] if len(sys.argv) > 1 else "prices")
