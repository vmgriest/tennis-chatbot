"""Live prices, read with Playwright from two US stores' public category pages.

Deliberately polite: only category pages (both stores' robots.txt disallow bots on
search), one page at a time, results cached for hours. A store that refuses us is
reported as unavailable; nothing here tries to get around a block.

Try it alone:  python prices.py pure-drive hyper-g
"""
import json
import re
import sys
import threading
import time
from pathlib import Path

from advisor import ITEMS, tokens

CACHE_FILE = Path(__file__).parent / "data" / "price_cache.json"
CACHE_HOURS = 6
MAX_PAGES = 12  # new pages loaded per request
_lock = threading.Lock()

TE = "https://tennisexpress.com/collections/"
MW = "https://www.midwestracquetsports.com/"


def _slug(brand):
    return brand.lower().replace(" ", "-")


MW_PAGES = {
    "racquets": {"babolat": "babolat-tennis-racquets/c/101/", "head": "head-tennis-racquets/c/104/",
                 "wilson": "wilson-tennis-racquets/c/111/", "yonex": "yonex-tennis-racquets/c/112/",
                 "dunlop": "dunlop-tennis-racquets/c/102/", "tecnifibre": "tecnifibre-tennis-racquets/c/108/",
                 "solinco": "solinco-tennis-racquets/c/solinco_tennisracquets/", "volkl": "volkl-tennis-racquets/c/109/"},
    "strings": {"babolat": "babolat-tennis-strings/c/10003/", "head": "head-tennis-strings/c/10008/",
                "luxilon": "luxilon-tennis-strings/c/10011/", "solinco": "solinco-tennis-strings/c/501721/",
                "wilson": "wilson-tennis-strings/c/10016/", "*": "tennis-strings/c/1000/"},
    "men": {"adidas": "adidas-mens-tennis-shoes/c/201/", "asics": "asics-mens-tennis-shoes/c/500559/",
            "k-swiss": "k-swiss-mens-tennis-shoes/c/206/", "new-balance": "new-balance-mens-tennis-shoes/c/208/",
            "nike": "mens-nike-tennis-shoes/c/209/", "wilson": "wilson-mens-tennis-shoes/c/212/"},
    "women": {"adidas": "adidas-womens-tennis-shoes/c/301/", "asics": "asics-womens-tennis-shoes/c/500560/",
              "k-swiss": "k-swiss-womens-tennis-shoes/c/306/", "new-balance": "new-balance-womens-tennis-shoes/c/308/",
              "nike": "nike-womens-tennis-shoes/c/309/", "wilson": "wilson-womens-tennis-shoes/c/312/"},
    "balls": {"penn": "penn-tennis-balls/c/30003/", "wilson": "wilson-tennis-balls/c/30004/",
              "*": "tennis-balls/c/3000/"},
}


ACCESSORIES = {
    "overgrip": ("tennis-overgrips", "tennis-overgrips/c/40001/"),
    "replacement grip": ("tennis-replacement-grips", "replacement-tennis-grips/c/40002/"),
    "dampener": ("tennis-vibration-dampeners", "vibration-dampeners/c/60003/"),
}


def pages_for(category, brand, shoe_fit=None, kind=None):
    """[(store, url)] where this kind of product is listed."""
    b = _slug(brand)
    if category in ("grips", "dampeners"):  # listed together, not by brand
        kinds = [kind] if kind else ["dampener"] if category == "dampeners" else ["overgrip", "replacement grip"]
        return [row for k in kinds for row in (("Tennis Express", TE + ACCESSORIES[k][0]), ("Midwest Racquet Sports", MW + ACCESSORIES[k][1]))]
    if category == "shoes":
        fits = [shoe_fit] if shoe_fit else ["men", "women"]
        out = [("Tennis Express", f"{TE}{f}s-{b}-tennis-shoes") for f in fits]
        return out + [("Midwest Racquet Sports", MW + MW_PAGES[f][b]) for f in fits if b in MW_PAGES[f]]
    out = [] if b == "prince" else [("Tennis Express", f"{TE}{b}-tennis-{category}")]  # they have no Prince page
    path = MW_PAGES[category].get(b) or MW_PAGES[category].get("*")
    return out + ([("Midwest Racquet Sports", MW + path)] if path else [])


# Climb from each product link to the smallest box that also holds a price.
READ_CARDS = r"""() => {
  const seen = new Set(), out = [];
  for (const a of document.querySelectorAll('a[href*="/products/"], a[href*="/p/"]')) {
    const url = a.href.split(/[?#]/)[0];
    if (seen.has(url) || a.closest('nav, header, footer')) continue;
    let box = a;
    for (let i = 0; i < 7 && box && !/\$\s?\d/.test(box.textContent); i++) box = box.parentElement;
    if (!box) continue;
    const links = new Set([...box.querySelectorAll('a[href*="/products/"], a[href*="/p/"]')].map(x => x.href.split(/[?#]/)[0]));
    if (links.size > 12) continue;
    seen.add(url);
    const copy = box.cloneNode(true);
    copy.querySelectorAll('del, s, .hidden, [class*=compare-at], [class*=was]').forEach(x => x.remove());
    const names = [...box.querySelectorAll('a[href]')].filter(x => x.href.split(/[?#]/)[0] === url)
      .map(x => (x.innerText || '').trim()).filter(t => t && !/^\$|quick view|free shipping/i.test(t));
    const brand = box.querySelector('[class*=vendor], [class*=brand]');
    out.push({url, title: (names.sort((x, y) => y.length - x.length)[0] || a.title || '').replace(/\s+/g, ' '),
              brand: brand ? brand.textContent.trim() : '', text: copy.textContent.replace(/\s+/g, ' ').slice(0, 600)});
  }
  return out;
}"""


def parse_card(card):
    # "$249.00 Save $50.00 17% Off": the saving is not the price.
    text = re.sub(r"\bsave\s*(?:up to\s*)?\$\s?[\d,.]+|\$\s?[\d,.]+\s*off\b", " ", card["text"], flags=re.I)
    amounts = [float(x.replace(",", "")) for x in re.findall(r"\$\s?(\d[\d,]*(?:\.\d\d)?)", text)]
    amounts = [a for a in amounts if a > 1]
    if not amounts or not card["title"]:
        return None
    title = card["title"]
    if card["brand"] and card["brand"].lower() not in title.lower():
        title = f"{card['brand'].title()} {title}"
    return {"title": title, "price": min(amounts), "url": card["url"],
            "sold_out": bool(re.search(r"sold out|out of stock", card["text"], re.I))}


NOT_THE_PRODUCT = set("junior jr demo used reel bag backpack grommet grommets team lite ultralite superlite dampener "
                      "x2 pickleball padel kids refurbished bumper sample clay half case".split())


def matches(item, title):
    """Is this store title the catalog item, not a sibling, an old version or a reel?"""
    have = tokens(title)
    words = set(have)
    joined = "".join(have)
    if not set(tokens(item["brand"])) <= words:
        return False
    if item.get("must_joined"):
        if item["must_joined"] not in joined:
            return False
    elif not set(item["must"]) <= words:
        return False
    if item.get("any") and not set(item["any"]) & words:
        return False
    allowed = {"dampener"} if item["category"] == "dampeners" else set()
    if words & (set(item["not"]) | NOT_THE_PRODUCT - set(item["must"]) - allowed):
        return False
    if item["category"] == "strings" and "hybrid" in words and "hybrid" not in item["material"]:
        return False
    if item["category"] == "racquets" and words & {"25", "26", "23", "21", "19"}:
        return False
    years = {int(w) for w in have if re.fullmatch(r"20[12]\d", w)}
    if item.get("year") and years and item["year"] not in years:
        return False
    gen = re.search(r"\bgen\s?(\d+)|(\d+)(?:st|nd|rd|th) gen", title.lower())
    if item.get("gen") and gen and int(gen[1] or gen[2]) != item["gen"]:
        return False
    return True


def _load_cache():
    try:
        return json.loads(CACHE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _launch(p):
    error = None
    for options in ({}, {"channel": "chrome"}, {"channel": "msedge"}):
        try:
            return p.chromium.launch(**options)
        except Exception as e:  # that browser is not installed, try the next
            error = e
    raise RuntimeError("No browser found. Run: .venv\\Scripts\\python -m playwright install chromium") from error


def _read_pages(urls):
    """{url: {"at": time, "offers": [...]} or {"error": reason}}, using the cache where fresh."""
    cache = _load_cache()
    now = time.time()
    out = {u: cache[u] for u in urls if u in cache and now - cache[u]["at"] < CACHE_HOURS * 3600}
    todo = [u for u in urls if u not in out]
    for u in todo[MAX_PAGES:]:
        out[u] = {"error": "skipped, too many pages at once"}
    todo = todo[:MAX_PAGES]
    if not todo:
        return out
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = _launch(p)
        try:
            page = browser.new_page()
            page.route("**/*", lambda r: r.abort() if r.request.resource_type in ("image", "media", "font") else r.continue_())
            for n, url in enumerate(todo):
                if n:
                    time.sleep(0.7)
                try:
                    reply = page.goto(url, timeout=20000, wait_until="domcontentloaded")
                    if not reply or reply.status != 200:
                        out[url] = {"error": f"HTTP {reply.status if reply else 'no reply'}"}
                        continue
                    try:  # prices are drawn by script, so wait for one
                        page.wait_for_function(r"() => /\$\s?\d+\.\d\d/.test(document.body.innerText)", timeout=6000)
                        page.wait_for_timeout(800)
                    except Exception:
                        pass  # no price appeared: reported below
                    offers = [o for c in page.evaluate(READ_CARDS) if (o := parse_card(c))]
                    if offers:
                        out[url] = cache[url] = {"at": time.time(), "offers": offers}
                    else:
                        out[url] = {"error": "no products found on the page"}
                except Exception as e:
                    out[url] = {"error": str(e).splitlines()[0][:150]}
        finally:
            browser.close()
    CACHE_FILE.write_text(json.dumps(cache), encoding="utf-8")
    return out


def _read_deeper(rows, pages, wanted):
    """Tennis Express splits long lists; look at page 2 only when page 1 had no match."""
    more = [(s, u + "?page=2") for s, u in rows if s == "Tennis Express" and "offers" in pages[u]
            and not any(wanted(o["title"]) for o in pages[u]["offers"])]
    return more


def find_prices(ids, shoe_fit=None):
    """{id: {"offers": [cheapest per store first], "failed": [stores we could not read]}}"""
    plan = {i: pages_for(ITEMS[i]["category"], ITEMS[i]["brand"], shoe_fit, ITEMS[i].get("kind")) for i in ids if i in ITEMS}
    with _lock:
        pages = _read_pages(list(dict.fromkeys(u for rows in plan.values() for _, u in rows)))
        for i in plan:
            plan[i] = plan[i] + _read_deeper(plan[i], pages, lambda title: matches(ITEMS[i], title))
        extra = [u for rows in plan.values() for _, u in rows if u not in pages]
        if extra:
            pages.update(_read_pages(list(dict.fromkeys(extra))))
    result = {}
    for i, rows in plan.items():
        best, failed = {}, []
        for store, url in rows:
            if "error" in pages[url]:
                if "?page=" in url:
                    continue  # there may simply be no second page
                failed.append(store)
                continue
            for o in pages[url]["offers"]:
                if not matches(ITEMS[i], o["title"]):
                    continue
                offer = {**o, "store": store, "checked": pages[url]["at"]}
                rank = (o["sold_out"], o["price"])
                if store not in best or rank < (best[store]["sold_out"], best[store]["price"]):
                    best[store] = offer
        result[i] = {"offers": sorted(best.values(), key=lambda o: (o["sold_out"], o["price"])),
                     "failed": sorted(set(failed))}
    return result


BRANDS = ["Babolat", "Head", "Wilson", "Yonex", "Dunlop", "Tecnifibre", "Solinco", "Volkl", "Luxilon", "Penn", "Prince", "Gamma", "Tourna",
          "Adidas", "Asics", "Nike", "New Balance", "K-Swiss"]
COMMON = set("tennis racquet racquets racket rackets string strings shoe shoes ball balls set mens womens men women s the a an "
             "of for is are how much does do what where can i buy get find price prices cost and or in to it on sale me "
             "cheapest cheap best deal deals new please current currently right now online store stores".split())


def search_other(text, category, shoe_fit=None):
    """(offers, exact) for a product outside the catalog, if its brand is named."""
    brand = next((b for b in BRANDS if re.search(rf"\b{b.lower()}\b", text.lower())), None)
    if not brand:
        return [], False
    want = {w for w in tokens(text) if w not in COMMON} - set(tokens(brand))
    if not any(len(w) > 2 and w.isalpha() for w in want):
        return [], False
    with _lock:
        rows = pages_for(category, brand, shoe_fit)
        pages = _read_pages([u for _, u in rows])
        more = _read_deeper(rows, pages, lambda title: want <= set(tokens(title)))
        if more:
            pages.update(_read_pages([u for _, u in more]))
            rows = rows + more
    found = []
    for store, url in rows:
        for o in pages[url].get("offers", []):
            hits = want & set(tokens(o["title"]))
            if any(w.isalpha() and len(w) > 2 for w in hits):
                found.append((len(hits), {**o, "store": store, "checked": pages[url]["at"]}))
    top = max((n for n, _ in found), default=0)
    return sorted((o for n, o in found if n == top), key=lambda o: o["price"])[:4], top == len(want)


if __name__ == "__main__":
    for key, row in find_prices(sys.argv[1:] or list(ITEMS)).items():
        print(f"\n{ITEMS[key]['name']}  (listed {ITEMS[key].get('price')})" + (f"  FAILED: {row['failed']}" if row["failed"] else ""))
        for offer in row["offers"]:
            print(f"   ${offer['price']:<8} {offer['store']:<24} {offer['title']}{'  SOLD OUT' if offer['sold_out'] else ''}")
