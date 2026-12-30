"""Turns a player profile into gear picks. No AI here: plain, testable rules."""
import json
import re
from pathlib import Path

DATA = Path(__file__).parent / "data"
CATALOG = json.loads((DATA / "catalog.json").read_text(encoding="utf-8"))
CATEGORIES = ("racquets", "strings", "shoes", "balls", "grips", "dampeners")
for _category in CATEGORIES:
    for _item in CATALOG[_category]:
        _item["category"] = _category
ITEMS = {i["id"]: i for c in CATEGORIES for i in CATALOG[c]}

CHOICES = {
    "level": {"beginner", "intermediate", "advanced"},
    "style": {"aggressive baseliner", "counterpuncher", "all-court", "serve and volley", "doubles"},
    "swing": {"slow", "medium", "fast"},
    "priority": {"power", "control", "spin", "comfort"},
    "surface": {"hard", "clay", "indoor", "grass"},
    "shoe_fit": {"men", "women"},
    "foot": {"narrow", "regular", "wide"},
}
NUMBERS = {"years": (0, 90), "age": (3, 100), "budget": (1, 5000)}
FLAGS = ("arm_pain", "breaks_strings", "high_altitude", "sweaty")


def clean_profile(raw):
    """Keep only known fields with valid values."""
    out = {}
    raw = raw if isinstance(raw, dict) else {}
    for key, allowed in CHOICES.items():
        if raw.get(key) in allowed:
            out[key] = raw[key]
    for key, (low, high) in NUMBERS.items():
        try:
            value = float(raw[key])
        except (KeyError, TypeError, ValueError):
            continue
        if low <= value <= high:
            out[key] = value
    for key in FLAGS:
        if isinstance(raw.get(key), bool):
            out[key] = raw[key]
    return out


def profile_from_text(text):
    """Pick up facts a player states in chat, so they need not fill in the form."""
    t = text.lower().replace("’", "'")
    p = {}

    m = re.search(r"\b(?:ntrp|usta|i'?m an?|i am an?|rated|level)\s*(?:about |around )?([1-7]\.[05])\b", t) \
        or re.search(r"\b([1-7]\.[05])\s*(?:level|rated|ntrp|usta|player)\b", t)
    if m:
        n = float(m[1])
        p["level"] = "beginner" if n < 3 else "intermediate" if n < 4.5 else "advanced"
    for word, level in (("beginner", "beginner"), ("just started", "beginner"), ("never played", "beginner"),
                        ("new to tennis", "beginner"), ("intermediate", "intermediate"), ("advanced", "advanced")):
        if re.search(rf"\b{word}\b", t) and not re.search(rf"\b(?:not|isn't|no longer)\s+(?:an?\s+|really\s+)*{word}", t):
            p["level"] = level
            break

    m = re.search(r"(\d+(?:\.\d+)?)\+?\s*(year|yr|month)s?\b(?!\s*-?\s*old)", t)
    if m and (re.search(r"\b(play|playing|played|been|experience|started)\b", t) or len(t) < 25) \
            and not re.search(r"\brestr(?:ing|ung)\b", t):
        p["years"] = float(m[1]) / (12 if m[2] == "month" else 1)

    m = re.search(r"\b(\d{1,2})[\s-]*(?:years?|yrs?|yo)[\s-]*(?:old)?\b", t)
    if m and re.search(r"\d[\s-]*(?:years?[\s-]*old|yrs?[\s-]*old|yo\b)", t) and int(m[1]) >= 3:
        p["age"] = float(m[1])

    for pattern, style in ((r"aggressive baseline|baseline basher|hit hard from the (?:back|baseline)", "aggressive baseliner"),
                           (r"counter-?\s?punch|defensive|grinder|pusher", "counterpuncher"),
                           (r"all[- ]court", "all-court"),
                           (r"serve (?:and|&|n) volley|net rusher", "serve and volley"),
                           (r"\bdoubles\b", "doubles"), (r"baseliner", "aggressive baseliner")):
        if re.search(pattern, t):
            p["style"] = style
            break

    m = re.search(r"\b(slow|compact|short|medium|moderate|average|fast|quick|full|long)\b[\w\s,]{0,12}\bsw(?:ing|ings)\b", t) \
        or re.search(r"\bswing(?: speed)?\b[\w\s']{0,14}\b(slow|compact|short|medium|moderate|average|fast|quick|hard)\b", t)
    if m:
        p["swing"] = {"slow": "slow", "compact": "slow", "short": "slow", "medium": "medium",
                      "moderate": "medium", "average": "medium"}.get(m[1], "fast")
    m = re.search(r"\b(\d{2,3})\s*mph\b", t)
    if m and "serve" not in t:  # ball speed off a full forehand
        p["swing"] = "slow" if int(m[1]) < 45 else "medium" if int(m[1]) < 65 else "fast"

    m = re.search(r"\b(?:more|want|need|prefer|prioriti[sz]e|love|for|extra|max(?:imum)?)\s+(?:more |some |extra )?(power|control|spin|topspin|comfort)\b", t)
    if m:
        p["priority"] = m[1].replace("topspin", "spin")

    body = r"(?:elbow|arm|wrist|shoulder)"
    if re.search(rf"\b(?:no|without|don't have|never had)\b[^.,;]{{0,20}}\b{body}\b", t):
        p["arm_pain"] = False
    elif not re.search(r"\b(?:what is|what's|avoid|prevent|cause)\b", t) and re.search(
            rf"(?:tennis|golfer'?s?) elbow|\b{body}\b[^.;]{{0,20}}\b(?:pain|hurts?|sore|aches?|injur\w+)|"
            rf"\b(?:sore|bad|painful|injured)\s+{body}\b", t):
        p["arm_pain"] = True

    m = re.search(r"\b(hard|clay|grass|indoor)[- ]?(?:courts?)?\b", t)
    if m and (m[1] != "hard" or re.search(r"\bhard[- ]?courts?\b", t)):
        p["surface"] = m[1]
    m = re.search(r"\b(wide|narrow)\b[\w\s]{0,8}\b(?:feet|foot)\b", t)
    if m:
        p["foot"] = m[1]
    m = re.search(r"\b(women|men)'?s\b", t)
    if m:
        p["shoe_fit"] = m[1]
    if re.search(r"\b(?:break|snap|pop)(?:ing)?\b[\w\s]{0,12}\bstrings?\b", t):
        p["breaks_strings"] = True
    if re.search(r"\bsweat\w*\b", t) and not re.search(r"\b(?:no|not|don't)\b[\w\s]{0,12}\bsweat", t):
        p["sweaty"] = True
    m = re.search(r"\b(?:under|below|less than|max(?:imum)?|up to|budget(?: is| of)?|spend)\s*(?:about |around )?\$?\s?(\d{2,4})\b(?!\s*(?:lb|pound|mph|g\b|gram|year|month))", t)
    if m:
        p["budget"] = float(m[1])
    return p


def level_of(p):
    """Years alone never imply 'advanced': plenty of people play socially for decades."""
    if "level" in p:
        return p["level"]
    if "years" in p:
        return "beginner" if p["years"] < 1 else "intermediate"
    return None


def is_junior(p):
    return p.get("age", 99) < 14


def _within_budget(items, p):
    if "budget" not in p:
        return items
    return [i for i in items if i.get("price") is None or i["price"] <= p["budget"]]


def _top(items, score, n):
    return sorted(items, key=lambda i: -score(i))[:n]


def pick_racquets(p, n=3):
    level = level_of(p)
    if not level or p.get("age", 99) < 12:  # under 12 needs a junior length, see the guide
        return []
    pool = [r for r in CATALOG["racquets"] if level in r["levels"]]
    if p.get("arm_pain"):
        pool = [r for r in pool if r["traits"]["comfort"] >= 7 and (r["stiffness"] or 0) <= 62]
    want = {"power": 1.0, "control": 1.0, "spin": 1.0, "comfort": 1.0}
    if p.get("priority"):
        want[p["priority"]] += 2.5
    if p.get("arm_pain"):
        want["comfort"] += 3
    swing = p.get("swing")
    if swing == "slow":
        want["power"] += 1.5
    elif swing == "fast":
        want["control"] += 1.5
        want["power"] -= 0.5
    for trait, extra in {"aggressive baseliner": {"spin": 1, "power": .5}, "counterpuncher": {"control": 1, "comfort": .5},
                         "serve and volley": {"control": 1, "comfort": .5}, "doubles": {"comfort": 1, "power": .5}
                         }.get(p.get("style"), {}).items():
        want[trait] += extra
    thrift = 0.06 if level == "beginner" else 0.02  # a first racquet should not cost $300 without good reason
    return _top(_within_budget(pool, p),
                lambda r: sum(want[t] * v for t, v in r["traits"].items()) - thrift * r["price"], n)


def poly_ok(p):
    return level_of(p) in ("intermediate", "advanced") and p.get("swing") == "fast" \
        and not p.get("arm_pain") and not is_junior(p)


def pick_strings(p, n=3):
    if not level_of(p) and not p.get("arm_pain"):  # a sore arm settles the string type by itself
        return []
    pool = CATALOG["strings"]
    if not poly_ok(p):
        pool = [s for s in pool if s["material"] not in ("polyester", "gut/poly hybrid")]
    want = {"power": 1.0, "control": 1.0, "spin": 1.0, "comfort": 1.0, "durability": 0.6}
    if p.get("priority"):
        want[p["priority"]] += 2.5
    if p.get("arm_pain"):
        want["comfort"] += 3
    if p.get("breaks_strings"):
        want["durability"] += 2.5
    if p.get("swing") == "slow":
        want["power"] += 1
    if poly_ok(p):
        want["control"] += 1
    price_weight = {"beginner": 1.0, "intermediate": .25}.get(level_of(p), .1)
    return _top(_within_budget(pool, p),
                lambda s: sum(want[t] * v for t, v in s["traits"].items()) - price_weight * s["price"], n)


def tension(p, string):
    """Suggested range in lbs. The range printed on the frame always wins."""
    mid = {"polyester": 50, "gut/poly hybrid": 52, "natural gut": 57}.get(string["material"], 55)
    if p.get("priority") == "control":
        mid += 2
    if p.get("priority") in ("power", "comfort") or p.get("swing") == "slow":
        mid -= 2
    if p.get("arm_pain"):
        mid -= 2
    return mid - 2, mid + 2


def gauge(p):
    if p.get("breaks_strings"):
        return "16 or 15L (thicker, lasts longer)"
    return "17 (thinner, more bite)" if p.get("priority") == "spin" else "16"


def pick_shoes(p, n=3):
    pool = CATALOG["shoes"]
    if p.get("shoe_fit"):
        pool = [s for s in pool if p["shoe_fit"] in s["fit"]]
    if p.get("foot") == "wide":
        pool = [s for s in pool if s["wide"]]
    want = {"stability": 1.0, "speed": 1.0, "comfort": 1.0, "durability": 1.0}
    if p.get("style") in ("aggressive baseliner", "counterpuncher"):
        want["stability"] += 1.5
        want["durability"] += 1
    if p.get("style") in ("serve and volley", "doubles"):
        want["speed"] += 2
    if p.get("priority") == "comfort":
        want["comfort"] += 1.5
    return _top(_within_budget(pool, p),
                lambda s: sum(want[t] * v for t, v in s["traits"].items())
                + (6 if p.get("foot") == "narrow" and s["narrow"] else 0), n)


def pick_balls(p, practice=False):
    if p.get("age", 99) < 14:
        return []  # stage balls by age, covered in the guide
    kind = "practice" if practice else "high altitude" if p.get("high_altitude") else \
        "regular duty" if p.get("surface") in ("clay", "indoor", "grass") else "extra duty"
    return [b for b in CATALOG["balls"] if b["kind"] == kind]


def pick_grips(p, text="", n=3):
    kind = "replacement grip" if re.search(r"replacement|base grip", text.lower()) else "overgrip"
    pool = [g for g in CATALOG["grips"] if g["kind"] == kind]
    want = {"dry": 3 if p.get("sweaty") else .3, "tacky": .2 if p.get("sweaty") else 1.5,
            "cushion": 1.5 if p.get("arm_pain") or p.get("priority") == "comfort" else .8}
    return _top(_within_budget(pool, p), lambda g: sum(want[t] * v for t, v in g["traits"].items()), n)


def pick_dampeners(p, n=3):
    return _top(_within_budget(CATALOG["dampeners"], p), lambda d: sum(d["traits"].values()), n)


WORDS = {
    "grips": r"\b(?:over\s?grips?|grips?)\b(?!\s*size)",
    "dampeners": r"\b(?:damp\w*n\w?rs?|dampers?|vibration)\b",
    "racquets": r"\b(?:racquets?|rackets?|frames?)\b",
    "strings": r"\b(?:strings?|stringing|restring|tension|poly|polyester|multifilament|gut|gauge)\b",
    "shoes": r"\b(?:shoes?|sneakers?|feet|foot)\b",
    "balls": r"\b(?:tennis balls?|balls|can of|ball machine|pressureless)\b",
}


def categories_asked(text):
    return [c for c in CATEGORIES if re.search(WORDS[c], text.lower())]


def wants_picks(text):
    return bool(re.search(r"\b(?:recommend\w*|suggest\w*|should i|what should|which|best|buy|setup|set-up|looking for|"
                          r"need|want|get|good|options?|help me|what (?:kind of |type of )?(?:racquets?|rackets?|strings?|shoes?|balls?|tension))\b", text.lower()))


def wants_prices(text):
    return bool(re.search(r"\b(?:prices?|cost|costs|how much|where (?:can|do|to|should)[\w\s]*(?:buy|get|find)|buy (?:it|them|one)|"
                          r"cheap\w*|deals?|in stock|for sale|on sale)\b", text.lower()))


def tokens(text):
    return re.findall(r"[a-z0-9]+", text.lower())


def mentioned(text):
    """Catalog items named in the text, e.g. 'pure drive 107' but not also 'pure drive'."""
    # Look at each side of "X vs Y" separately so Y's "100" doesn't rule out X.
    parts = [set(tokens(part)) for part in re.split(r"\b(?:vs|versus|or|and|with|than|to)\b|[,;.?!]", text.lower())]
    hits = []
    for item in ITEMS.values():
        words = [w for w in item["must"] if w not in ("x", "g", "3", "4", "2", "14")]
        named = len(words) > 1 or (words and words[0] in ("nxt", "triax", "velocity", "4g", "barricade", "rally", "resolution", "shockbuster", "sampras"))
        if named and any(set(words) <= have and not set(item["not"]) & have
                         and (not item.get("any") or set(item["any"]) & have) for have in parts):
            hits.append(item)
    return hits


SECTIONS = []
for block in (DATA / "guide.md").read_text(encoding="utf-8").split("## ")[1:]:
    title, keys, body = block.strip().split("\n", 2)
    SECTIONS.append((title, set(tokens(keys.removeprefix("keywords:"))), body.strip()))


def guide_for(text, p, n=3):
    have = set(tokens(text))
    if p.get("arm_pain"):
        have |= {"elbow"}
    if is_junior(p):
        have |= {"junior", "kid", "age"}
    ranked = sorted(((len(keys & have), title, body) for title, keys, body in SECTIONS), key=lambda s: -s[0])
    return [(title, body) for hits, title, body in ranked[:n] if hits]


def missing(p):
    """The most useful things still unknown, in the order worth asking."""
    ask = []
    if not level_of(p):
        ask.append("how long you have played, or your level")
    if "swing" not in p:
        ask.append("swing speed (slow/compact, medium, or fast/full)")
    if "priority" not in p:
        ask.append("what you want most: power, control, spin or comfort")
    if "arm_pain" not in p:
        ask.append("any elbow, wrist or shoulder pain")
    if "style" not in p:
        ask.append("play style")
    return ask


def recommend(text, p):
    """Everything the chat layer needs for one message."""
    asked = categories_asked(text)
    named = mentioned(text)
    picks = {}
    if wants_picks(text) or wants_prices(text) or not (asked or named):
        cats = asked or ([] if named else ["racquets", "strings"])
        makers = {"racquets": pick_racquets, "strings": pick_strings, "shoes": pick_shoes,
                  "balls": lambda q: pick_balls(q, bool(re.search(r"practice|machine|pressureless", text.lower()))),
                  "grips": lambda q: pick_grips(q, text), "dampeners": pick_dampeners}
        picks = {c: found for c in cats if (found := makers[c](p))}
    return {"asked": asked, "named": named, "picks": picks}
