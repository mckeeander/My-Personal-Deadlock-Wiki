"""Fill in item text the asset API hasn't caught up with, from the game's own English text.

    python3 tools/itemtext.py PREV_DIR DATA_DIR [english.json]

When the game adds items, the API can list them for a while with no names, descriptions or stat labels (the Christmas 2026
items). The wiki's data repo (github.com/deadlock-wiki/deadlock-data, data/localizations/english.json) has the game's text file;
this puts the missing pieces into items.json in the same form the API uses. Text the API does have is never touched.
Without english.json (its download failed), text filled in on an earlier day is carried over from PREV_DIR.
"""
import json, os, re, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import itemicons

SECOND = r"_(?!choice_)[a-z]+_desc$"  # a second paragraph of an item's tooltip: upgrade_popgun_launch_desc
FIELDS = ("label", "postvalue_label", "prefix", "postfix")


def attr_forms(items, T):
    """How the API writes each {g:citadel_inline_attribute:'X'} (its icon and coloured name), read off items that have both."""
    forms = {}
    tok = re.compile(r"\{g:citadel_inline_attribute:'(\w+)'\}")
    for i in items:
        raw, done = T.get("%s_desc" % i.get("class_name")), (i.get("description") or {})
        done = done.get("desc") if isinstance(done, dict) else None
        if not raw or not done or "{s:" in raw: continue
        parts = tok.split(raw)
        if len(parts) < 3: continue
        m = re.fullmatch("(.*?)".join(re.escape(p) for p in parts[0::2]), done, re.S)
        if m:
            for k, v in zip(parts[1::2], m.groups()): forms.setdefault(k, v)
    return forms


def expand(s, props, T, forms):
    def attr(m):
        k = m.group(1)
        return forms.get(k) or '<span class="highlight">%s</span>' % (T.get("InlineAttribute_" + k) or re.sub(r"(?<=[a-z])(?=[A-Z])", " ", k)).title()

    def value(m):
        v = (props.get(m.group(1)) or {}).get("value")
        n = re.match(r"-?\d+(?:\.\d+)?", str(v)) if v is not None else None
        return "%g" % float(n.group(0)) if n else ""
    s = re.sub(r"\{g:citadel_inline_attribute:'(\w+)'\}", attr, s)
    return re.sub(r"\{s:(\w+)\}", value, s)


def fill(it, T, forms):
    cn, props = it["class_name"], it.get("properties") or {}
    changed = False
    if it.get("name") in (None, "", cn) and T.get(cn):
        it["name"] = T[cn]; changed = True
    slots = [a for s in it.get("tooltip_sections") or [] if s.get("section_type") != "innate" for a in s.get("section_attributes") or []]
    has = bool(it.get("description")) or any(a.get("loc_string") for a in slots)
    if not has and T.get(cn + "_desc"):
        texts = [T[cn + "_desc"]] + [T[k] for k in T if re.fullmatch(re.escape(cn) + SECOND, k)]
        texts = [expand(t, props, T, forms) for t in texts]
        it["description"] = {"desc": texts[0]}
        if slots:
            if len(slots) < len(texts): texts = texts[:len(slots) - 1] + ["<br><br>".join(texts[len(slots) - 1:])]
            for a, t in zip(slots, texts): a["loc_string"] = t
        changed = True
    for k, p in props.items():
        if not isinstance(p, dict): continue
        own = p.get("loc_token_override")  # this item's own wording for a shared stat (Snow Day's "Enemy Structure Resistances")
        own = own if own and T.get(own + "_label") else None
        if own or (not p.get("label") and T.get(k + "_label")):
            for f in FIELDS:
                t = T.get("%s_%s" % (own or k, f))
                if t and (own or not p.get(f)): p[f] = t
            changed = True
    return changed


def carry(it, old):
    """No text file today: reuse what an earlier day filled in."""
    if it.get("name") not in (None, "", it["class_name"]) or old.get("name") in (None, "", it["class_name"]): return False
    it["name"] = old["name"]
    if not it.get("description"): it["description"] = old.get("description")
    for s, os_ in zip(it.get("tooltip_sections") or [], old.get("tooltip_sections") or []):
        for a, oa in zip(s.get("section_attributes") or [], os_.get("section_attributes") or []):
            if oa.get("loc_string"): a.setdefault("loc_string", oa["loc_string"])
    for k, p in (it.get("properties") or {}).items():
        o = (old.get("properties") or {}).get(k)
        if isinstance(p, dict) and isinstance(o, dict) and o.get("label") and (not p.get("label") or p.get("loc_token_override")):
            for f in FIELDS:
                if o.get(f): p[f] = o[f]
    return True


def main():
    prev, data = sys.argv[1], sys.argv[2]
    path = os.path.join(data, "items.json")
    items = json.load(open(path, encoding="utf-8"))
    shop = [i for i in items if i.get("type") == "upgrade" and i.get("class_name") and i.get("shopable") is not False and not i.get("disabled")]
    try: T = json.load(open(sys.argv[3], encoding="utf-8"))
    except Exception as e: print("itemtext: no text file (%s)" % e); T = None
    if T:
        forms = attr_forms(items, T)
        # only items the API has no name for: a named item is one the API has the text of
        done = [i["class_name"] for i in shop if i.get("name") in (None, "", i["class_name"]) and fill(i, T, forms)]
        # two items with one name (White Elephant and the stand-in its victim is left holding): the longer id says which is which
        for i in shop:
            for o in shop:
                if i["class_name"] in done and i is not o and i["name"] == o["name"] and i["class_name"].startswith(o["class_name"] + "_"):
                    i["name"] += " (%s)" % i["class_name"][len(o["class_name"]) + 1:].replace("_", " ").title()
    else:
        try: old = {i.get("class_name"): i for i in itemicons.expand(json.load(open(os.path.join(prev, "items.json"), encoding="utf-8")), prev)}  # the saved copy holds icon tokens
        except Exception: old = {}
        done = [i["class_name"] for i in shop if i["class_name"] in old and carry(i, old[i["class_name"]])]
    if done: json.dump(items, open(path, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    print("itemtext: filled in %d item(s)" % len(done))


if __name__ == "__main__":
    main()
