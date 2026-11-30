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

Each style also gets its own items: what players with its most common order (up to the point that settles it, the last point
that maxes its abilities) buy clearly more often than the hero's players overall: at least ITEM_MIN of them, at least ITEM_X
times the overall rate and ITEM_GAP more. One request for the hero overall, one per style (only for heroes with more than one).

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
ITEM_MIN, ITEM_X, ITEM_GAP, ITEM_MAX = 0.25, 1.6, 0.12, 10  # a style's own items: share of its players, times and points above the hero overall, most kept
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


def prefix(rows, keys):
    """A style's most common order up to the point that settles it, and how many matches used exactly that one."""
    pre = defaultdict(int)
    for r in rows:
        p = settle(r["abilities"], keys)
        if p: pre[p] += r["matches"]
    return max(pre.items(), key=lambda kv: kv[1]) if pre else (None, 0)


def rates(rows, items):
    """Each upgrade's share of these players (matches it was bought in, over the most-bought upgrade's) and its average buy time."""
    ups = [r for r in rows or [] if (items.get(r.get("item_id")) or {}).get("type") == "upgrade"]
    top = max([r["matches"] for r in ups] + [1])
    return {r["item_id"]: (r["matches"] / top, r.get("avg_buy_time_s") or 0) for r in ups}, top


def own_items(hero_id, pre, overall, badge, since, items):
    """What players with exactly this order prefix buy clearly more than the hero's players overall: [[class, share, overall share, buy time (s)]]."""
    try:
        rows = get("/analytics/item-stats?hero_id=%d&min_average_badge=%d&min_unix_timestamp=%d&min_matches=1&ability_order_prefix=%s" % (hero_id, badge, since, ",".join(map(str, pre))))
    except Exception as e:
        print("  items for an order: %s" % e); return None, 0
    mine, n = rates(rows, items)
    xs = []
    for iid, (p, t) in mine.items():
        h = overall.get(iid, (0, 0))[0]
        if p >= ITEM_MIN and p >= ITEM_X * h and p - h >= ITEM_GAP: xs.append([items[iid]["class_name"], round(p, 2), round(h, 2), round(t), p - h])
    xs = sorted(xs, key=lambda x: -x[4])[:ITEM_MAX]
    return [x[:4] for x in sorted(xs, key=lambda x: x[3])], n


def main():
    heroes = [h for h in load("heroes.json") if h.get("id") and not h.get("disabled") and h.get("player_selectable", True)]
    ids = {i["class_name"]: i["id"] for i in load("items.json") if i.get("id") and i.get("class_name")}
    byid = {i["id"]: i for i in load("items.json") if i.get("id") and i.get("class_name")}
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
        overall = None
        for b in builds:  # each style's own items, when there's another style to differ from
            p, _ = prefix(b.pop("_rs"), b.pop("_k"))
            if not p or len(builds) < 2: continue
            if overall is None:
                try: overall = rates(get("/analytics/item-stats?hero_id=%d&min_average_badge=%d&min_unix_timestamp=%d&min_matches=20" % (h["id"], badge, since)), byid)[0]
                except Exception as e: print("  items overall: %s" % e); overall = {}
            if not overall: continue
            its, n = own_items(h["id"], p, overall, badge, since, byid)
            if its is not None: b["items"], b["itn"] = its, n
            time.sleep(0.25)
        if builds: out[h["class_name"]] = {"n": total, "builds": builds}
        time.sleep(0.4)
    if not out:
        print("no data; keeping the old file"); return 1
    json.dump({"source": "api.deadlock-api.com (match statistics)", "days": 30, "badge": badge, "updated": time.strftime("%Y-%m-%d"),
               "fields": "pts: [ability slot 0-3, 0 unlock / 1-3 tier, average time (s), share of the style's players who get that far]; max: the first two (or three, when the third max splits a style) abilities maxed; items: [item class, share of this style's players who buy it, share of all the hero's players, average buy time (s)] for what this style buys clearly more than the hero overall, in buying order (empty: nothing stands out); itn: matches the items come from", "heroes": out},
              open(os.path.join(DATA, "ability_order.json"), "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    print("ability order: %d heroes, %d with more than one style" % (len(out), sum(1 for v in out.values() if len(v["builds"]) > 1)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
