"""Nearby tennis shops from OpenStreetMap (free, no key).

The place you type goes to Nominatim, and approximate coordinates go to Overpass.
OpenStreetMap is volunteer-made, so shops can be missing, closed or out of date.
Try it alone:  python stores.py "Austin, TX"
"""
import json
import math
import re
import sys
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path

AGENT = {"User-Agent": "TennisGearAdvisor/1.0"}
OVERPASS = ("https://overpass-api.de/api/interpreter", "https://overpass.kumi.systems/api/interpreter")
MILES = 25
EXTRA = Path(__file__).parent / "data" / "extra_stores.json"  # stores OpenStreetMap is missing
SHOP_TYPES = {"sports", "golf", "outdoor", "clothes", "shoes", "yes"}  # volunteers label tennis shops in all these ways
TENNIS = re.compile(r"tennis|racquet|racket", re.I)
NOT_TENNIS = re.compile(r"table tennis|ping.?pong|\bski\b|badminton|squash", re.I)
# General stores that normally have a racquet section.
CHAINS = re.compile(r"dick'?s (?:sporting|house)|academy sports|pga tour super|play it again sports|big 5 sport|scheels|"
                    r"paragon sports|decathlon|sport chek|sports direct|intersport", re.I)
STORES, CLUBS = ("tennis", "general"), ("club",)
_cache, _lock, _last = {}, threading.Lock(), [0.0]


def _get(url, form=None):
    data = urllib.parse.urlencode(form).encode() if form else None
    with urllib.request.urlopen(urllib.request.Request(url, data, AGENT), timeout=30) as r:
        return json.load(r)


def locate(place):
    """(label, lat, lon), or None if the place is unknown."""
    query = {"q": place, "format": "jsonv2", "limit": 1}
    if re.fullmatch(r"\d{5}", place.strip()):
        query["countrycodes"] = "us"  # a bare 5-digit code is read as a US ZIP
    time.sleep(max(0, 1.1 - (time.time() - _last[0])))  # Nominatim allows one request a second
    _last[0] = time.time()
    found = _get("https://nominatim.openstreetmap.org/search?" + urllib.parse.urlencode(query))
    if not found:
        return None
    return found[0]["display_name"], float(found[0]["lat"]), float(found[0]["lon"])


def miles(a, b, c, d):
    a, b, c, d = map(math.radians, (a, b, c, d))
    h = math.sin((c - a) / 2) ** 2 + math.cos(a) * math.cos(c) * math.sin((d - b) / 2) ** 2
    return 3958.8 * 2 * math.asin(math.sqrt(h))


def kind_of(tags):
    name, sport = tags.get("name", ""), tags.get("sport", "")
    if not name or tags.get("disused") == "yes":
        return None
    if tags.get("shop"):
        if CHAINS.search(name):
            return "general"
        sports = sport.split(";")
        if re.search(r"\bclub\b", name, re.I) and not re.search(r"\b(?:shop|store)\b", name, re.I):
            return "club"
        if tags["shop"] in SHOP_TYPES and ("tennis" in sports or TENNIS.search(name)) and not NOT_TENNIS.search(name):
            return "tennis"
        return None
    return "club" if TENNIS.search(name) and not NOT_TENNIS.search(name) else None


def tidy(element, lat, lon):
    tags = element.get("tags", {})
    kind = kind_of(tags)
    spot = element.get("center", element)
    if not kind or "lat" not in spot:
        return None
    street = " ".join(filter(None, (tags.get("addr:housenumber"), tags.get("addr:street"))))
    site = tags.get("website") or tags.get("contact:website") or ""
    address = ", ".join(filter(None, (street, tags.get("addr:city"))))
    where = f"{tags['name']}, {address}" if address else f"{tags['name']} {spot['lat']:.5f},{spot['lon']:.5f}"
    return {"name": tags["name"], "kind": kind, "miles": round(miles(lat, lon, spot["lat"], spot["lon"]), 1),
            "address": address, "phone": tags.get("phone") or tags.get("contact:phone") or "",
            "hours": tags.get("opening_hours", ""), "website": site if site.startswith(("https://", "http://")) else "",
            "map": "https://www.google.com/maps/search/?api=1&query=" + urllib.parse.quote(where)}


def extras(lat, lon):
    """Hand-added stores in range. The file is read on every search, so edits show up without a restart."""
    listed = json.loads(EXTRA.read_text(encoding="utf-8")) if EXTRA.exists() else []
    found = [tidy({"lat": s["lat"], "lon": s["lon"], "tags": {
        "name": s["name"], "shop": "sports", "sport": "tennis", "addr:street": s.get("address", ""), "phone": s.get("phone", ""),
        "opening_hours": s.get("hours", ""), "website": s.get("website", "")}}, lat, lon) for s in listed]
    return [s for s in found if s and s["miles"] <= MILES]


def nearby(place="", lat=None, lon=None, kinds=STORES):
    """{"label", "kinds", "shops": [...], "search": Google Maps link}. Clubs are left out unless kinds includes "club".
    Raises ValueError if the place is unknown."""
    label, at, found, center = _search(place, lat, lon)
    added = extras(*center)
    names = {s["name"].lower() for s in added}
    found = sorted(added + [s for s in found if s["name"].lower() not in names], key=lambda s: s["miles"])
    limit = {"tennis": 6, "general": 4, "club": 6}
    shops = [s for kind in limit if kind in kinds for s in [x for x in found if x["kind"] == kind][:limit[kind]]]
    what = "tennis clubs" if tuple(kinds) == CLUBS else "tennis shop racquet stringing"
    return {"label": label, "kinds": list(kinds), "shops": shops,
            "search": "https://www.google.com/maps/search/?api=1&query=" + urllib.parse.quote(f"{what} near {at}")}


def _search(place, lat, lon):
    """(label, place for a map link, every mapped shop and club, (lat, lon))"""
    with _lock:
        if lat is None:
            place = " ".join(place.split())[:100]
            key = place.lower()
            if key in _cache:
                return _cache[key]
            spot = locate(place)
            if not spot:
                raise ValueError(f"I couldn't find “{place}”. Try a ZIP code, or a city and state.")
            label, lat, lon = spot
        else:
            label, key = "your location", None
        lat, lon = round(float(lat), 2), round(float(lon), 2)  # about 1 km: close enough, and more private
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            raise ValueError("That location isn't valid.")
        key = key or (lat, lon)
        if key in _cache:
            return _cache[key]
        near = f"(around:{MILES * 1609},{lat},{lon})"
        query = f"""[out:json][timeout:25];(
            nwr{near}["shop"="sports"]["name"];
            nwr{near}["shop"]["name"~"tennis|racquet|racket",i];
            nwr{near}["shop"]["name"]["sport"~"tennis"];
            nwr{near}["leisure"~"sports_centre|sports_hall"]["name"~"tennis|racquet|racket",i];
            nwr{near}["club"]["name"~"tennis|racquet|racket",i];);out center tags 600;"""
        reply = None
        for server in OVERPASS:
            try:
                reply = _get(server, {"data": query})
                break
            except (OSError, ValueError) as e:
                print("map server failed:", server, e)
        if reply is None:
            raise RuntimeError("The map service is busy. Try again in a minute.")
        shops, seen = [], set()
        for shop in sorted(filter(None, (tidy(e, lat, lon) for e in reply["elements"])), key=lambda s: s["miles"]):
            mark = (shop["name"].lower(), round(shop["miles"]))
            if mark not in seen:
                seen.add(mark)
                shops.append(shop)
        _cache[key] = label, place or f"{lat},{lon}", shops, (lat, lon)
        return _cache[key]


NEAR = re.compile(r"\b(?:near(?:by|est|\s?by)?|local(?:ly)?|close (?:to|by)|closest|around here|in my (?:area|town|city)|"
                  r"in person|(?:tennis |pro )?(?:shops?|stores?|clubs?) (?:in|around|at))\b", re.I)


CLUB = re.compile(r"\bclubs?\b(?!\s+(?:players?|level|tennis|racquets?|rackets?|teams?|match(?:es)?|leagues?))", re.I)
# Clubs that are mentioned but not asked for: "my club", "I play at a club", "stores, not clubs".
CLUB_ASIDE = re.compile(r"\b(?:my|our|at (?:a|an|the)|the|joined (?:a|the)|belong to (?:a|the)|member of (?:a|the)|no|not|without|except|exclud\w+|"
                        r"don'?t want|do not want)\s+(?:(?:any|a|the|to|see|include|local|tennis|sports?|racquet|country|golf|or)\s+){0,4}clubs?\b", re.I)


def kinds_asked(text):
    """Stores only, unless the player asks for clubs."""
    if not CLUB.search(CLUB_ASIDE.sub(" ", text)):
        return STORES
    return STORES + CLUBS if re.search(r"\b(?:shops?|stores?)\b", text, re.I) else CLUBS


def wants_nearby(text):
    """'near the net' is not a shopping question, so a shop or purchase must be mentioned too."""
    return bool(NEAR.search(text) and ("club" in kinds_asked(text) or re.search(r"\b(?:shops?|stores?|buy|get|find|sells?|purchase|restrung|restring|stringer|stringing|"
                                               r"where|pick up)\b", text, re.I)))


def place_in(text):
    """'strings near Austin, TX?' -> 'Austin, TX'"""
    m = re.search(r"\b(\d{5})\b", text)
    if m:
        return m[1]
    m = re.search(r"\b(?:near(?:est)?(?: to)?|close to|closest to|around|in|at)\s+([A-Za-z][A-Za-z .'-]+(?:,\s*[A-Za-z][A-Za-z .]+)?)", text)
    place = re.split(r"\s+(?:for|that|to|which|who|and|with)\s", m[1])[0].strip(" .,'") if m else ""
    generic = re.match(r"(?:me|my|here|us|by|person|the|a|an|stock|tennis|racquets?|rackets?|strings?|shops?|stores?|clubs?|grips?|shoes?)\b", place, re.I)
    return "" if generic else place


if __name__ == "__main__":
    result = nearby(sys.argv[1], kinds=STORES + CLUBS if "--clubs" in sys.argv else STORES)
    print(result["label"], result["search"])
    for s in result["shops"]:
        print(f"{s['kind']:8} {s['miles']:5} mi  {s['name']}  {s['address']}  {s['phone']}  {s['website']}")
