"""Tennis gear chatbot. Run:  .venv\\Scripts\\python server.py   then open http://localhost:8000"""
import json
import os
import re
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import advisor
import prices
import stores

OLLAMA = os.environ.get("OLLAMA_URL", "http://localhost:11434")
PORT = int(os.environ.get("PORT", "8000"))
DEFAULT_MODEL = os.environ.get("TENNIS_MODEL", "llama3:8b")
PAGE = Path(__file__).parent / "static" / "index.html"

RULES = """You are a blunt knowledgeable tennis coach. Help players choose racquets, strings, shoes, balls, grips and dampeners.

Rules:
- First decide if what they need or is looking for can is a skill or technique issue before recommending gear.
- If you do decide it could possibly be a skill or technique give the advice, and then you can recommend products.
- Only recommend products listed under PICKS or ASKED ABOUT below. Never name other models as recommendations.
- Only state specs, tensions and prices that appear below. If something is not there, say you don't have it.
- If the player describes a problem with their shots (balls going long, no spin, no power, mishits), start your reply with "**Technique check:**" and give the likely cause and one thing to practice, using the GUIDE. Then recommend gear.
- If they don't describe a shot problem, go straight to the gear and don't mention technique.
- Explain why each pick fits THIS player, using their own details.- If QUESTIONS TO ASK is present, ask those at the end (at most two).
- Do not contradict the PLAYER details or the GUIDE.
- Live store prices and links are shown to the user separately. Never say which store sells something or write web addresses.
- The headings below are private notes. Never mention "PICKS", "GUIDE" or other headings; just talk naturally.
- Be concise: under 170 words, short bullets where useful. For questions unrelated to tennis, steer back politely.
"""


def describe(item):
    bits = [item["best_for"]]
    if item["category"] == "racquets":
        for label, key, unit in (("head", "head", " sq in"), ("strung weight", "weight_g", " g"), ("balance", "balance", ""),
                                 ("stiffness", "stiffness", " RA"), ("pattern", "pattern", "")):
            if item.get(key):
                bits.append(f"{label} {item[key]}{unit}")
    for key in ("material", "kind"):
        if item.get(key):
            bits.append(item[key])
    if item.get("price"):
        bits.append(f"typical price ${item['price']:g}")
    return f"- {item['name']}: " + "; ".join(bits)


def build_prompt(text, profile, found):
    lines = [RULES, "", "PLAYER"]
    shown = {**profile, **({"level": advisor.level_of(profile)} if advisor.level_of(profile) else {})}
    if "years" in shown:
        years = shown.pop("years")
        shown["has played for"] = f"{years:.0f} years" if years >= 1 else f"{years * 12:.0f} months"
    lines += [f"- {k.replace('_', ' ')}: {v}" for k, v in shown.items()] or ["- nothing known yet"]
    if found["named"]:
        lines += ["", "ASKED ABOUT"] + [describe(i) for i in found["named"][:4]]
    if found["picks"]:
        lines += ["", "PICKS (already filtered and ranked for this player, best first)"]
        for cat, items in found["picks"].items():
            lines += [f"{cat}:"] + [describe(i) for i in items]
        if "strings" in found["picks"]:
            lines += [f"- tension for {m}: {low}-{high} lbs (use exactly this)" for m, (low, high) in tensions(profile, found).items()]
            lines.append(f"- gauge: {advisor.gauge(profile)}")
            if not advisor.poly_ok(profile):
                lines.append("- polyester strings were ruled out for this player")
    ask = advisor.missing(profile)
    if ask and {"racquets", "strings"} & set(found["picks"]):
        lines += ["", "QUESTIONS TO ASK"] + [f"- {q}" for q in ask[:2]]
    if not found["picks"] and not found["named"]:
        lines += ["", "There are no picks for this message, so do not recommend any product by name. Answer from the GUIDE."]
    guide = advisor.guide_for(text, profile)
    if guide:
        lines += ["", "GUIDE"] + [f"[{title}] {body}" for title, body in guide]
    return "\n".join(lines)


def price_answer(offers, others, exact):
    """Written by code, not the model, so a price or shop is never made up."""
    lines = []
    for key, row in offers.items():
        name = advisor.ITEMS[key]["name"]
        deals = "; ".join(f"${o['price']:.2f} at {o['store']}{' (sold out)' if o['sold_out'] else ''}" for o in row["offers"])
        lines.append(f"- **{name}**: {deals or 'not listed on the store pages I checked'}")
    if others:
        lines.append("Here's what I found:" if exact else "I couldn't find that exact model. The closest listings were:")
        lines += [f"- **{o['title']}**: ${o['price']:.2f} at {o['store']}" for o in others]
    if not lines:
        return "I couldn't find that product on the store pages I can check. Try the full name with the brand, such as \"Yonex EZONE 100\"."
    return "\n".join(lines) + "\nPrices can vary by size, colour and version, so confirm on the store page. Links are below."


def stores_answer(result):
    count = {k: sum(s["kind"] == k for s in result["shops"]) for k in ("tennis", "club", "general")}
    if not result["shops"]:
        if result["kinds"] == ["club"]:
            return "I found no tennis clubs mapped within 25 miles. The Google Maps link below may know more."
        return "I found no tennis or major sports stores mapped within 25 miles. The Google Maps link below may know more."
    names = [f"{n} {word if n == 1 else words}" for n, word, words in (
        (count["tennis"], "tennis specialist", "tennis specialists"), (count["club"], "tennis club", "tennis clubs"),
        (count["general"], "general sports store", "general sports stores")) if n]
    if result["kinds"] == ["club"]:
        return f"Within 25 miles I found {names[0]}. Some may be members-only, so call before you go."
    tip = "Start with the specialists for racquets, strings, grips and restringing." if count["tennis"] else \
        "No tennis specialist is mapped here. Sports stores usually carry basics such as grips, dampeners and balls."
    return f"Within 25 miles I found {', '.join(names)}. {tip} I can't see their stock, so call before you go."


def tensions(profile, found):
    return {s["material"]: advisor.tension(profile, s) for s in found["picks"].get("strings", [])}


def tension_note(profile, found):
    """Also written by code: small models invent their own tension numbers."""
    ranges = ", ".join(f"{low}-{high} lbs for {m}" for m, (low, high) in tensions(profile, found).items())
    return ranges and (f"\n\n**Suggested tension:** {ranges}. Gauge {advisor.gauge(profile)}. "
                       "Stay inside the range printed on your racquet.")


FIGURES = re.compile(r"\$\s?(\d+(?:\.\d+)?)|(\d+(?:\.\d+)?)(?:\s*(?:-|–|to|and)\s*(\d+(?:\.\d+)?))?\s*(?:lbs?|pounds)\b", re.I)


def figures(text):
    """Dollar amounts and tensions in a text, as {("$", 299.0), ("lbs", 51.0)}."""
    found = set()
    for dollars, low, high in FIGURES.findall(text):
        found |= {("$", float(dollars))} if dollars else {("lbs", float(n)) for n in (low, high) if n}
    return found


def drop_invented(chunks, facts):
    """Pass sentences through as they complete, leaving out any with a price or tension not in the facts."""
    allowed, buffer = figures(facts), ""
    for chunk in chunks:
        buffer += chunk
        while m := re.search(r"[.!?:]\s+|\n+", buffer):
            sentence, buffer = buffer[:m.end()], buffer[m.end():]
            if figures(sentence) <= allowed:
                yield sentence
            elif "\n" in sentence:
                yield "\n"
    if figures(buffer) <= allowed:
        yield buffer


def question_first(text, profile, found):
    """If a racquet or string request can't be answered safely yet, ask instead of guessing."""
    if found["picks"] or found["named"] or advisor.level_of(profile) or advisor.is_junior(profile):
        return None
    wanted = set(found["asked"]) & {"racquets", "strings"}
    if not wanted or not advisor.wants_picks(text) or not re.search(r"\b(?:i|i'm|i've|me|my|should|recommend|suggest)\b", text.lower()):
        return None
    return "\n".join(["Happy to help. So I can match you to the right gear, tell me:"]
                     + [f"- {q[0].upper()}{q[1:]}" for q in advisor.missing(profile)[:4]]
                     + ["Rough answers are fine, for example \"2 years, medium swing, more control, no arm pain\"."])


def ollama(path, body=None, timeout=600):
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(OLLAMA + path, data, {"Content-Type": "application/json"})
    return urllib.request.urlopen(request, timeout=timeout)


def read_reply(reply):
    for line in reply:
        part = json.loads(line)
        if part.get("error"):
            raise RuntimeError(part["error"])
        yield part.get("message", {}).get("content") or ""


def chat_models():
    with ollama("/api/tags", timeout=5) as r:
        found = json.load(r)["models"]
    return {m["name"]: m.get("capabilities", ["completion"]) for m in found if "completion" in m.get("capabilities", ["completion"])}


def answer(body):
    """Yield events for one chat turn."""
    history = [{"role": m["role"], "content": str(m["content"])[:4000]} for m in body.get("messages", [])
               if isinstance(m, dict) and m.get("role") in ("user", "assistant") and m.get("content")][-8:]
    if not history or history[-1]["role"] != "user":
        raise ValueError("Send a message first.")
    text = history[-1]["content"]
    profile = {**advisor.clean_profile(body.get("profile")), **advisor.profile_from_text(text)}
    profile = advisor.clean_profile(profile)
    yield {"type": "profile", "profile": profile}

    if stores.wants_nearby(text):
        kinds = stores.kinds_asked(text)
        what = "tennis clubs" if kinds == stores.CLUBS else "tennis shops and clubs" if "club" in kinds else "tennis shops"
        place = stores.place_in(text) or str(body.get("location") or "").strip()[:100]
        if not place:
            yield {"type": "text", "text": f"Tell me a ZIP code, or a city and state, and I'll look for {what} near there."}
        else:
            yield {"type": "status", "text": f"Looking for {what} near {place}…"}
            try:
                result = stores.nearby(place, kinds=kinds)
                yield {"type": "stores", **result}
                yield {"type": "text", "text": stores_answer(result)}
            except (ValueError, RuntimeError, OSError) as e:
                yield {"type": "text", "text": str(e) if not isinstance(e, OSError) else "I couldn't reach the map service. Try again in a minute."}
        yield {"type": "done"}
        return

    found = advisor.recommend(text, profile)
    offers, others, exact, direct = {}, [], False, None
    if advisor.wants_prices(text):
        last = [i for i in body.get("last_ids", []) if i in advisor.ITEMS]
        ids = [i["id"] for i in found["named"]]
        brand_named = any(b.lower() in text.lower() for b in prices.BRANDS)
        if not ids and not brand_named:
            if last and not found["asked"]:  # "where can I buy it?"
                ids = last[:4]
                found = {"asked": [], "named": [advisor.ITEMS[i] for i in ids], "picks": {}}
            else:
                ids = [i["id"] for items in found["picks"].values() for i in items[:2]][:4]
        chosen_by_player = bool(found["named"] or brand_named)
        yield {"type": "status", "text": "Checking store prices…"}
        try:
            if ids:
                offers = prices.find_prices(ids, profile.get("shoe_fit"))
            elif brand_named:
                others, exact = prices.search_other(text, (found["asked"] or ["racquets"])[0], profile.get("shoe_fit"))
                found["picks"] = {}
            if chosen_by_player and not re.search(r"\b(?:vs|versus|better|compare|should i|or)\b", text.lower()):
                direct = price_answer(offers, others, exact)
        except Exception as e:
            print("price lookup failed:", e)
            direct = f"The store price lookup failed: {str(e)[:200]}"
    direct = direct or question_first(text, profile, found)

    items = [i for i in found["named"]] + [i for group in found["picks"].values() for i in group]
    cards = [{k: i.get(k) for k in ("id", "name", "category", "best_for", "price", "head", "weight_g", "stiffness", "pattern",
                                    "material", "kind")} for i in {i["id"]: i for i in items}.values()]
    yield {"type": "cards", "cards": cards, "offers": offers, "others": others}
    if direct:
        yield {"type": "text", "text": direct}
        yield {"type": "done"}
        return

    yield {"type": "status", "text": "Thinking… (the first answer is slower while the model loads)"}
    models = chat_models()
    if not models:
        raise RuntimeError("Ollama has no chat models. Run: ollama pull llama3:8b")
    model = body.get("model") if body.get("model") in models else DEFAULT_MODEL if DEFAULT_MODEL in models else next(iter(models))
    prompt = build_prompt(text, profile, found)
    facts = "\n".join([prompt, *(m["content"] for m in history if m["role"] == "user")])
    request = {"model": model, "stream": True, "keep_alive": "30m",
               "messages": [{"role": "system", "content": prompt}, *history],
               "options": {"temperature": 0.3, "num_ctx": 8192, "num_predict": 600}}
    if "thinking" in models[model]:
        request["think"] = False
    with ollama("/api/chat", request) as reply:
        for piece in drop_invented(read_reply(reply), facts):
            yield {"type": "text", "text": piece}
    if note := tension_note(profile, found):
        yield {"type": "text", "text": note}
    yield {"type": "done"}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send(self, status, content, kind="application/json"):
        data = content if isinstance(content, bytes) else json.dumps(content).encode()
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def local(self):
        """Refuse requests that other websites could trigger through the browser."""
        return (self.headers.get("Host") or "").split(":")[0] in ("localhost", "127.0.0.1")

    def do_GET(self):
        if not self.local():
            return self.send(403, {"error": "local use only"})
        if self.path == "/":
            return self.send(200, PAGE.read_bytes(), "text/html; charset=utf-8")
        if self.path == "/api/models":
            try:
                names = list(chat_models())
                return self.send(200, {"models": names, "default": DEFAULT_MODEL if DEFAULT_MODEL in names else (names or [""])[0]})
            except (OSError, ValueError):
                return self.send(503, {"error": "Can't reach Ollama. Start the Ollama app, then reload."})
        self.send(404, {"error": "not found"})

    def do_POST(self):
        if not self.local() or "application/json" not in (self.headers.get("Content-Type") or ""):
            return self.send(403, {"error": "local JSON requests only"})
        try:
            size = int(self.headers.get("Content-Length") or 0)
            if size > 200_000:
                return self.send(413, {"error": "too large"})
            body = json.loads(self.rfile.read(size))
            if not isinstance(body, dict):
                raise ValueError
        except ValueError:
            return self.send(400, {"error": "bad JSON"})
        if self.path == "/api/prices":
            try:
                ids = [i for i in body.get("ids", []) if i in advisor.ITEMS][:4]
                return self.send(200, prices.find_prices(ids, advisor.clean_profile(body.get("profile")).get("shoe_fit")))
            except Exception as e:
                return self.send(502, {"error": str(e)[:300]})
        if self.path == "/api/stores":
            try:
                if "lat" in body:
                    result = stores.nearby(lat=body["lat"], lon=body.get("lon"))
                else:
                    place = str(body.get("place") or "").strip()
                    if not place:
                        raise ValueError("Enter a ZIP code, or a city and state.")
                    result = stores.nearby(place)
                return self.send(200, {**result, "summary": stores_answer(result)})
            except (TypeError, ValueError, RuntimeError) as e:
                return self.send(400, {"error": str(e)[:200]})
            except OSError:
                return self.send(502, {"error": "I couldn't reach the map service. Try again in a minute."})
        if self.path != "/api/chat":
            return self.send(404, {"error": "not found"})
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson")
        self.end_headers()
        try:
            try:
                for event in answer(body):
                    self.emit(event)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                raise
            except urllib.error.HTTPError as e:
                self.emit({"type": "error", "text": f"Ollama error: {e.read().decode(errors='replace')[:300]}"})
            except urllib.error.URLError:
                self.emit({"type": "error", "text": "Can't reach Ollama. Start the Ollama app and try again."})
            except Exception as e:
                self.emit({"type": "error", "text": str(e)[:300]})
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass  # the user pressed Stop

    def emit(self, event):
        self.wfile.write((json.dumps(event) + "\n").encode())
        self.wfile.flush()


if __name__ == "__main__":
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    print(f"Tennis gear chatbot: http://localhost:{PORT}   (Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
