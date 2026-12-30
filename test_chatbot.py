"""Run:  .venv\\Scripts\\python -m unittest   (no internet or Ollama needed)"""
import unittest
from unittest import mock

import advisor as a
import prices
import server
import stores

ids = lambda items: [i["id"] for i in items]


class ReadingThePlayer(unittest.TestCase):
    def check(self, text, **want):
        self.assertEqual(a.profile_from_text(text), want)

    def test_facts(self):
        p = a.profile_from_text("I've been playing for 6 months, slow swing, tennis elbow, budget $150")
        self.assertEqual(p, {"years": 0.5, "swing": "slow", "arm_pain": True, "budget": 150})
        self.check("I'm a 4.5 aggressive baseliner with a fast swing and I want more spin",
                   level="advanced", style="aggressive baseliner", swing="fast", priority="spin")
        self.check("tennis elbow, 3.5 player", level="intermediate", arm_pain=True)
        self.check("best clay shoes for wide feet", surface="clay", foot="wide")
        self.check("my son is 8 years old", age=8)

    def test_not_fooled(self):
        self.check("I have no elbow pain", arm_pain=False)
        self.check("What is tennis elbow?")
        self.check("How do I avoid tennis elbow?")
        self.check("I restring every 3 months")
        self.check("tension under 50 lbs")
        self.assertNotIn("level", a.profile_from_text("I'm not a beginner"))

    def test_bad_profile_is_dropped(self):
        self.assertEqual(a.clean_profile({"level": "god", "years": "x", "age": -1, "budget": float("nan"), "arm_pain": "yes"}), {})
        self.assertEqual(a.clean_profile("nope"), {})


class Picks(unittest.TestCase):
    def test_no_level_no_picks(self):
        self.assertEqual(a.pick_racquets({}), [])
        ask = lambda t, p={}: server.question_first(t, p, a.recommend(t, p))
        self.assertIn("level", ask("What racquet should I get?"))
        self.assertIsNone(ask("Which is better, poly or multifilament?"))
        self.assertIsNone(ask("What racquet should I get?", {"level": "beginner"}))
        self.assertIsNone(ask("What shoes should I get?"))

    def test_every_pick_can_be_described(self):
        for text in ("best racquet", "best strings", "best shoes", "best tennis balls", "best overgrip", "which dampener", "Pure Aero vs EZONE 100"):
            p = {"level": "advanced", "swing": "fast"}
            self.assertIn("PICKS" if "vs" not in text else "ASKED ABOUT", server.build_prompt(text, p, a.recommend(text, p)))

    def test_tension_is_written_by_code(self):
        p = {"level": "intermediate", "arm_pain": True}
        found = a.recommend("which strings and tension?", p)
        self.assertIn("51-55 lbs", server.tension_note(p, found))

    def test_invented_figures_are_dropped(self):
        facts = "tension for multifilament: 51-55 lbs\ntypical price $23.95\nI use 58 lbs"
        said = ["Try NXT. Aim for 45", "-50 lbs. It costs $23.95.\n", "- Use 51 to 55 lbs, down from 58 lbs.\n- Only $", "9.99 today!"]
        self.assertEqual("".join(server.drop_invented(said, facts)),
                         "Try NXT. It costs $23.95.\n- Use 51 to 55 lbs, down from 58 lbs.\n")

    def test_missing_offer_never_gets_a_price(self):
        said = server.price_answer({"o3-legacy": {"offers": [], "failed": []}}, [], False)
        self.assertIn("not listed", said)
        self.assertNotIn("$", said)

    def test_years_do_not_make_you_advanced(self):
        self.assertEqual(a.level_of({"years": 30}), "intermediate")

    def test_sore_arm(self):
        for level in ("beginner", "intermediate", "advanced"):
            p = {"level": level, "swing": "fast", "arm_pain": True, "priority": "spin"}
            racquets, strings = a.pick_racquets(p), a.pick_strings(p)
            self.assertTrue(racquets and strings)
            self.assertTrue(all((r["stiffness"] or 0) <= 62 for r in racquets))
            self.assertFalse({"polyester", "gut/poly hybrid"} & {s["material"] for s in strings})

    def test_poly_only_for_full_swings(self):
        self.assertEqual(a.pick_strings({"level": "advanced", "swing": "fast", "priority": "spin"})[0]["material"], "polyester")
        for p in ({"level": "beginner", "swing": "fast"}, {"level": "advanced", "swing": "slow"}, {"level": "advanced", "swing": "fast", "age": 12}):
            self.assertNotIn("polyester", {s["material"] for s in a.pick_strings(p)})

    def test_fits_the_request(self):
        self.assertIn("pure-aero", ids(a.pick_racquets({"level": "intermediate", "swing": "fast", "priority": "spin"})))
        self.assertEqual(ids(a.pick_strings({"level": "beginner"}))[0], "psgd")
        self.assertTrue(all(s["wide"] for s in a.pick_shoes({"foot": "wide"})))
        self.assertTrue(all((r["price"] or 0) <= 150 for r in a.pick_racquets({"level": "beginner", "budget": 150})))
        self.assertEqual({b["kind"] for b in a.pick_balls({"surface": "clay"})}, {"regular duty"})
        self.assertEqual(a.pick_racquets({"level": "beginner", "age": 8}), [])

    def test_tension_stays_sensible(self):
        for s in a.CATALOG["strings"]:
            for priority in ("power", "control", "spin", "comfort"):
                low, high = a.tension({"priority": priority, "swing": "slow", "arm_pain": True}, s)
                self.assertTrue(40 <= low < high <= 65)

    def test_named_products(self):
        self.assertEqual(ids(a.mentioned("is the pure drive 107 good?")), ["pure-drive-107"])
        self.assertEqual(ids(a.mentioned("Pure Aero vs EZONE 100")), ["ezone-100", "pure-aero"])
        self.assertEqual(a.mentioned("I want more power"), [])


class Prices(unittest.TestCase):
    def test_savings_are_not_the_price(self):  # real store text
        card = lambda text: prices.parse_card({"title": "T", "brand": "", "url": "u", "text": text})["price"]
        self.assertEqual(card("Compare * $249.00 Save $50.00 17% Off"), 249)
        self.assertEqual(card("Extra $25 off $139.95"), 139.95)
        self.assertEqual(card("$299.00 BABOLAT Pure Drive"), 299)

    def test_matching(self):
        for key, title, want in (
            ("pure-drive", "Babolat Pure Drive Gen11 Tennis Racquet", True), ("pure-drive", "Babolat Pure Drive 2021 Tennis Racquet", False),
            ("pure-drive", "Babolat Pure Drive Team 2025 Tennis Racquet", False), ("pure-drive", "Babolat Pure Drive 107 Gen11", False),
            ("pure-aero", "Babolat Pure Aero 26 Gen9 Junior Tennis Racquet", False), ("pure-aero-98", "Babolat Pure Aero 98 Gen9 X2", False),
            ("vs-gut", "Babolat Touch VS 16G Natural Gut Half Set", False), ("vs-gut", "Babolat Touch VS 16G Natural Gut", True),
            ("tour-bite", "Solinco *HYBRID* Tour Bite 16L - Vanquish 16G", False), ("hyper-g", "Solinco Hyper-G String Reel", False),
            ("us-open-xd", "Wilson US Open Extra Duty Tennis Balls (Case)", False), ("us-open-xd", "Wilson US Open Extra Duty Tennis Ball Can", True),
            ("gravity-mp", "Head Gravity MP L 2025 Tennis Racquet", False), ("vs-gut", "Babolat RPM 17G + VS Touch 16G", False),
            ("vapor-lite", "Nike Vapor Lite 3 Mens Tennis Shoe", True),
            ("polytour-pro", "Yonex POLYTOUR PRO Blue Tennis String", True)):
            self.assertEqual(prices.matches(a.ITEMS[key], title), want, title)

    def test_every_item_has_a_store_page_or_is_prince(self):
        for i in a.ITEMS.values():
            self.assertTrue(prices.pages_for(i["category"], i["brand"], "men") or i["brand"] == "Prince", i["name"])


class GripsAndDampeners(unittest.TestCase):
    def test_picks(self):
        self.assertEqual(ids(a.pick_grips({"sweaty": True}))[0], "tourna-grip")
        self.assertNotEqual(ids(a.pick_grips({}))[0], "tourna-grip")
        self.assertEqual({g["kind"] for g in a.pick_grips({}, "replacement grip")}, {"replacement grip"})
        self.assertEqual(a.categories_asked("strings, grips, dampaners"), ["strings", "grips", "dampeners"])
        self.assertEqual(a.categories_asked("what grip size am I"), [])

    def test_matching(self):
        for key, title, want in (("wilson-pro-og", "Wilson Pro Overgrip 3 Pack", True), ("wilson-pro-og", "Babolat Pro Tour 2.0 Overgrip (3 pack)", False),
                                 ("wilson-pro-og", "Wilson Pro Overgrip Tennis Grip 50 Pack White", False), ("tourna-grip", "Tourna Grip XL OVERGRIP", True),
                                 ("pro-damp", "Head Pro Damp 70 Piece Jar", False), ("shockbuster", "Gamma ShockBuster Blue Vibration Dampener", True)):
            self.assertEqual(prices.matches(a.ITEMS[key], title), want, title)


class NearbyShops(unittest.TestCase):
    def test_understands_the_question(self):
        for text, place in (("Where can I buy strings near Austin, TX?", "Austin, TX"), ("tennis stores near 10001", "10001"),
                            ("find a shop near me", ""), ("tennis shops in Boston for grips", "Boston"), ("where is the closest store to buy grips", ""),
                            ("nearby tennis stores", ""), ("where can I get my racquet restrung near San Diego", "San Diego")):
            self.assertTrue(stores.wants_nearby(text), text)
            self.assertEqual(stores.place_in(text), place, text)
        for text in ("I play near the net", "where can I buy it?", "what strings should I get"):
            self.assertFalse(stores.wants_nearby(text), text)

    def test_clubs_only_when_asked(self):
        both = stores.STORES + stores.CLUBS
        for text, kinds in (("tennis stores near Austin, TX", stores.STORES), ("where can I buy grips near me", stores.STORES),
                            ("I play at a club, where is a store near me?", stores.STORES), ("stores near my tennis club", stores.STORES),
                            ("shops near 10001, not clubs", stores.STORES), ("stores near me, I don't want tennis clubs", stores.STORES),
                            ("I'm a club player, find a shop near me", stores.STORES), ("tennis clubs near Austin, TX", stores.CLUBS),
                            ("what is the closest club to me", stores.CLUBS), ("any clubs in Boston", stores.CLUBS),
                            ("which clubs near me restring racquets", stores.CLUBS), ("tennis stores and clubs near 10001", both)):
            self.assertTrue(stores.wants_nearby(text), text)
            self.assertEqual(stores.kinds_asked(text), kinds, text)
        self.assertEqual(stores.place_in("tennis clubs near Austin, TX"), "Austin, TX")
        found = [{"kind": k, "name": k, "miles": 1} for k in ("club", "tennis", "general")]
        with mock.patch.object(stores, "_search", return_value=("X", "X", found, (0, 0))):
            self.assertEqual([s["kind"] for s in stores.nearby("X")["shops"]], ["tennis", "general"])
            self.assertEqual([s["kind"] for s in stores.nearby("X", kinds=stores.CLUBS)["shops"]], ["club"])

    def test_sorting_shops(self):
        kind = lambda name, **t: stores.kind_of({"name": name, "shop": "sports", **t})
        self.assertEqual(kind("Tennis Nomad"), "tennis")
        self.assertEqual(kind("Dick's Sporting Goods"), "general")
        self.assertIsNone(kind("High Country Ski and Tennis"))
        self.assertIsNone(kind("Rockaway Surf Shop"))
        self.assertEqual(kind("Hill Tennis Club"), "club")
        self.assertEqual(kind("Wide World of Golf and Tennis", shop="golf"), "tennis")
        self.assertIsNone(kind("Yellow Racket Records", shop="music"))
        self.assertEqual(kind("Hill Tennis Club Pro Shop"), "tennis")
        self.assertEqual(stores.kind_of({"name": "City Tennis Center", "leisure": "sports_centre"}), "club")

    def test_hand_added_store(self):
        with mock.patch.object(stores, "_search", return_value=("X", "X", [], (42.52, -83.19))):
            self.assertIn("The Tennis & Golf Company", [s["name"] for s in stores.nearby("X")["shops"]])
        self.assertEqual(stores.extras(30.27, -97.74), [])

    def test_distance_and_bad_links(self):
        self.assertAlmostEqual(stores.miles(40.7128, -74.006, 34.0522, -118.2437), 2446, delta=5)
        shop = stores.tidy({"lat": 1, "lon": 1, "tags": {"name": "Tennis X", "shop": "sports", "website": "javascript:alert(1)"}}, 1, 1)
        self.assertEqual(shop["website"], "")


if __name__ == "__main__":
    unittest.main()
