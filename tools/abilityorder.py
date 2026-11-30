#!/usr/bin/env python3
"""The orders top-ranked players spend ability points in, per hero, from the Deadlock API's match statistics, into data/ability_order.json.

Same matches as Popular items (the rank cut-off popular.py worked out, last 30 days). Orders are grouped by play style: the
first two abilities a player maxes (four points each: unlock, then tiers 1, 2 and 3). Up to three styles are kept per hero,
and only ones that are really different: a style must be at least MIN_SHARE of the orders, and one that maxes the same ability
first as a style already kept needs SAME_FIRST_SHARE. For each style, every point (ability, nth point in it) gets the average
time it's spent and the share of that style's players who get that far; the app places points by time.
When a style's players split on which ability they max third, and at least two of those splits each pass MIN_SHARE of the
hero's orders on their own, the style is replaced by one style per third max (max: three slots), so the chart isn't a blend
of two orders. Up to MAX_STYLES styles are kept, most used first.

Each style also gets its build lean: what the players who spend points that way buy. For the few most common orders up to the
point that settles the style (the last point that maxes its abilities), the item statistics for exactly that order prefix give
the souls spent on gun, spirit and vitality items, and on melee items. A style is Melee when melee items take MELEE_SHARE of the
souls, Gun or Spirit when one leads the other by LEAN_GAP, and Mixed otherwise.

Run:  python3 tools/abilityorder.py      (one request per hero; run after popular.py, whose rank cut-off it reuses)
"""
import json, os, sys, time
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from popular import get, load, DATA  # same API helper and data loader

MIN_SHARE = 0.08         # a style needs at least this share of the hero's orders
SAME_FIRST_SHARE = 0.10  # ...and this much if it maxes the same ability first as one already kept
MIN_POINTS = 12          # orders shorter than this (very short matches) say little about a style
MAX_STYLES = 4           # tabs per hero
MELEE_SHARE = 0.10       # melee items' share of the souls that makes a style Melee
LEAN_GAP = 0.12          # how far gun or spirit must lead the other
LEAN_PREFIXES = 3        # orders asked about per style (the most common ones)
MELEE_ITEMS = {"Melee Lifesteal", "Rebuttal", "Lifestrike", "Melee Charge", "Crushing Fists"}
MIN_REACH = 0.05         # points fewer than this share of a style's players reach are left out (the last points come late, when many matches are over)


def badge_cutoff():
    try:
        return json.load(open(os.path.join(DATA, "popular.json"), encoding="utf-8"))["badge"]
    except Exception:
        dist = sorted(get("/analytics/badge-distribution"), key=lambda x: -x["badge_level"])
        total, run, badge = sum(x["total_matches"] for x in dist), 0, None
        for x in dist:
            run += x["total_matches"]
            if run / total > 0.05: break
            badge = x["badge_level"]
        return badge


def maxes(order):
    seen, maxed = defaultdict(int), []
    for a in order:
        seen[a] += 1
        if seen[a] == 4: maxed.append(a)
    return maxed


def style(order):
    return tuple(maxes(order)[:2])


def points(rs, slots):
    """Every point (ability slot, nth point) with its average time and the share of these players who get that far."""
    n = sum(r["matches"] for r in rs)
    tsum, wsum = defaultdict(float), defaultdict(float)
    for r in rs:
        cnt = defaultdict(int)
        for a, t in zip(r["abilities"], r.get("avg_upgrade_times_s") or []):
            cnt[a] += 1; ev = (slots[a], cnt[a] - 1)  # (ability slot, 0 = unlock, 1-3 = tier)
            tsum[ev] += t * r["matches"]; wsum[ev] += r["matches"]
    return sorted(([ev[0], ev[1], round(tsum[ev] / wsum[ev]), round(wsum[ev] / n, 2)] for ev in wsum if wsum[ev] / n >= MIN_REACH), key=lambda p: p[2])





def settle(order, keys):
    """The order up to the point where every ability in keys is maxed (the prefix that decides the style)."""
    cnt, done = defaultdict(int), set()
    for i, a in enumerate(order):
        cnt[a] += 1
        if cnt[a] == 4 and a in keys: done.add(a)
        if done == set(keys): return tuple(order[:i + 1])
    return None


def lean(hero_id, rows, keys, badge, since, items):
    """The souls players who max keys first spend on gun, spirit, vitality and melee items, and the style's lean."""
    pre = defaultdict(int)
    for r in rows:
        p = settle(r["abilities"], keys)
        if p: pre[p] += r["matches"]
    souls = defaultdict(float)
    for p, _ in sorted(pre.items(), key=lambda kv: -kv[1])[:LEAN_PREFIXES]:
        try:
            st = get("/analytics/item-stats?hero_id=%d&min_average_badge=%d&min_unix_timestamp=%d&min_matches=1&ability_order_prefix=%s" % (hero_id, badge, since, ",".join(map(str, p))))
        except Exception as e:
            print("  items for an order: %s" % e); continue
        for s in st:
            it = items.get(s.get("item_id"))
            if not it or it.get("type") != "upgrade": continue
            v = s.get("matches", 0) * (it.get("cost") or 0)
            souls[it.get("item_slot_type")] += v
            if it.get("name") in MELEE_ITEMS: souls["melee"] += v
        time.sleep(0.25)
    tot = souls["weapon"] + souls["spirit"] + souls["vitality"]
    if not tot: return None
    mix = {"g": round(souls["weapon"] / tot, 2), "s": round(souls["spirit"] / tot, 2), "v": round(souls["vitality"] / tot, 2), "m": round(souls["melee"] / tot, 2)}
    kind = "melee" if mix["m"] >= MELEE_SHARE else "gun" if mix["g"] - mix["s"] >= LEAN_GAP else "spirit" if mix["s"] - mix["g"] >= LEAN_GAP else "mixed"
    return {"lean": kind, "mix": mix}


def main():
    heroes = [h for h in load("heroes.json") if h.get("id") and not h.get("disabled") and h.get("player_selectable", True)]
    ids = {i["class_name"]: i["id"] for i in load("items.json") if i.get("id") and i.get("class_name")}
    byid = {i["id"]: i for i in load("items.json") if i.get("id")}
    badge, since = badge_cutoff(), int(time.time()) - 30 * 86400
    out = {}
    for h in heroes:
        slots = {}
        for n in range(4):
            c = (h.get("items") or {}).get("signature%d" % (n + 1))
            if c in ids: slots[ids[c]] = n
        if len(slots) < 4: continue
        try:
            rows = get("/analytics/ability-order-stats?hero_id=%d&min_average_badge=%d&min_unix_timestamp=%d&min_matches=5" % (h["id"], badge, since))
        except Exception as e:
            print("  %s: %s" % (h.get("name"), e)); continue
        rows = [r for r in rows if len(r.get("abilities") or []) >= MIN_POINTS and all(a in slots for a in r["abilities"])]
        groups = defaultdict(list)
        for r in rows: groups[style(r["abilities"])].append(r)
        total = sum(r["matches"] for r in rows)
        if not total: continue
        kept = []
        for key, rs in sorted(groups.items(), key=lambda kv: -sum(r["matches"] for r in kv[1])):
            if len(key) < 2: continue
            share = sum(r["matches"] for r in rs) / total
            if share < MIN_SHARE or len(kept) == MAX_STYLES: break
            if any(k[0][0] == key[0] for k in kept) and share < SAME_FIRST_SHARE: continue
            if any(k[0] == key for k in kept): continue
            kept.append((key, rs, share))
        builds = []
        for key, rs, share in kept:
            n = sum(r["matches"] for r in rs)
            thirds = defaultdict(list)  # the same style, split by the ability maxed third (rows that never max a third aren't counted)
            for r in rs:
                m = maxes(r["abilities"])
                if len(m) >= 3: thirds[m[2]].append(r)
            split = [(a, rr, sum(r["matches"] for r in rr)) for a, rr in thirds.items()]
            split = [x for x in split if x[2] / total >= MIN_SHARE]
            if len(split) >= 2:  # two real orders under one style: each its own tab
                for a, rr, m3 in split:
                    builds.append({"max": [slots[x] for x in key] + [slots[a]], "share": round(m3 / total, 3), "n": m3, "pts": points(rr, slots), "_k": tuple(key) + (a,), "_rs": rr})
            else:
                builds.append({"max": [slots[a] for a in key], "share": round(share, 3), "n": n, "pts": points(rs, slots), "_k": tuple(key), "_rs": rs})
        builds = sorted(builds, key=lambda b: -b["share"])[:MAX_STYLES]
        for b in builds:  # what players who spend points this way buy
            ln = lean(h["id"], b.pop("_rs"), b.pop("_k"), badge, since, byid)
            if ln: b.update(ln)
        if builds: out[h["class_name"]] = {"n": total, "builds": builds}
        time.sleep(0.4)
    if not out:
        print("no data; keeping the old file"); return 1
    json.dump({"source": "api.deadlock-api.com (match statistics)", "days": 30, "badge": badge, "updated": time.strftime("%Y-%m-%d"),
               "fields": "pts: [ability slot 0-3, 0 unlock / 1-3 tier, average time (s), share of the style's players who get that far]; max: the first two (or three, when the third max splits a style) abilities maxed; lean: gun, spirit, melee or mixed, from mix: the share of item souls spent on gun (g), spirit (s), vitality (v) and melee (m) items", "heroes": out},
              open(os.path.join(DATA, "ability_order.json"), "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    print("ability order: %d heroes, %d with more than one style" % (len(out), sum(1 for v in out.values() if len(v["builds"]) > 1)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
