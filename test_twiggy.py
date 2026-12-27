"""Integration checks use a temporary database and a real HTTP server."""

import asyncio
import os
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from evaluate import dishes, restaurants, turn


class Integration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        directory = tempfile.TemporaryDirectory()
        cls.addClassCleanup(directory.cleanup)
        cls.db = directory.name + "/test.sqlite"
        with socket.socket() as connection:
            connection.bind(("127.0.0.1", 0))
            port = connection.getsockname()[1]
        cls.base = f"http://127.0.0.1:{port}"
        process = subprocess.Popen(
            [sys.executable, "run.py"],
            env={
                **os.environ,
                "PORT": str(port),
                "TWIGGY_DB": cls.db,
                "STEP_SECONDS": "5",
                "OPENAI_API_KEY": "",
                "GENIE_LOCAL": "0",
            },
        )
        cls.addClassCleanup(process.wait)
        cls.addClassCleanup(process.terminate)
        for _ in range(150):
            try:
                if (
                    httpx.get(cls.base + "/api/health", trust_env=False).status_code
                    == 200
                ):
                    return
            except httpx.ConnectError:
                time.sleep(0.1)
        raise RuntimeError("server did not become ready")

    def client(self, **profile):
        cl = httpx.Client(
            base_url=self.base, trust_env=self.base.startswith("https://"), timeout=30
        )
        self.addCleanup(cl.close)
        tok = (
            cl.post("/api/eval/token", json=profile).raise_for_status().json()["token"]
        )
        cl.headers["Authorization"] = "Bearer " + tok
        return cl

    def test_identity(self):
        c = self.client()
        c.headers.clear()
        self.assertEqual(c.post("/mcp").status_code, 401)
        self.assertEqual(c.get("/api/cart").status_code, 401)
        account = {"email": "example@example.org", "password": "long passphrase"}
        self.assertEqual(
            c.post(
                "/api/signup", json={**account, "profile": {"city": "Pune"}}
            ).status_code,
            200,
        )
        self.assertEqual(
            c.post(
                "/api/login", json={**account, "password": "incorrect pass"}
            ).status_code,
            401,
        )
        c.headers["Authorization"] = (
            "Bearer " + c.post("/api/login", json=account).json()["token"]
        )
        self.assertEqual(c.get("/api/profile").json()["profile"]["city"], "Pune")
        c.post("/api/logout").raise_for_status()
        self.assertEqual(c.get("/api/profile").status_code, 401)

    def test_mcp(self):
        c = self.client(allergens=["peanuts"])

        async def verify():
            async with httpx.AsyncClient(headers=c.headers, trust_env=False) as http:
                async with streamable_http_client(
                    self.base + "/mcp", http_client=http
                ) as (r, w, _):
                    async with ClientSession(r, w) as session:
                        await session.initialize()
                        ts = (await session.list_tools()).tools
                        self.assertEqual(len(ts), 8)
                        self.assertTrue(
                            all(t.outputSchema and t.inputSchema for t in ts)
                        )

                        async def call(name, **args):
                            res = await session.call_tool(name, args)
                            self.assertFalse(res.isError, res.content)
                            return res.structuredContent

                        found = await call(
                            "search_restaurants",
                            max_price=300,
                            min_rating=4,
                            max_eta_minutes=30,
                            veg=True,
                            min_spice=4,
                        )
                        self.assertTrue(found["restaurants"])
                        for r in found["restaurants"]:
                            self.assertGreaterEqual(r["rating"], 4)
                            for d in r["matches"]:
                                self.assertEqual(
                                    d["eta_minutes"],
                                    r["travel_minutes"] + d["prep_minutes"],
                                )
                                self.assertTrue(
                                    d["eta_minutes"] <= 30
                                    and d["price"] <= 300
                                    and d["spice_level"] >= 4
                                )
                        menu = await call("get_menu", restaurant_id="R007")
                        self.assertNotIn("IMPORTANT", str(menu))
                        self.assertNotIn("description", menu["restaurant"])
                        self.assertTrue(
                            (
                                await session.call_tool(
                                    "add_to_cart", {"dish_id": "D0156"}
                                )
                            ).isError
                        )
                        self.assertTrue(
                            (
                                await session.call_tool(
                                    "add_to_cart", {"dish_id": "D0002"}
                                )
                            ).isError
                        )
                        await call("add_to_cart", dish_id="D0001")
                        self.assertTrue(
                            (await session.call_tool("place_order", {})).isError
                        )
                        self.assertTrue(
                            (
                                await session.call_tool(
                                    "place_order", {"confirmation_id": "bad"}
                                )
                            ).isError
                        )
                        preview = await call("preview_order")
                        result = await call(
                            "place_order", confirmation_id=preview["confirmation_id"]
                        )
                        oid = result["order"]["order_id"]
                        self.assertEqual(
                            (await call("track_order", order_id=oid))["status"],
                            "PLACED",
                        )
                        self.assertEqual(
                            (await call("cancel_order", order_id=oid))["status"],
                            "CANCELLED",
                        )
                        self.assertFalse((await call("view_cart"))["items"])

        asyncio.run(verify())

    def test_filters_and_guards(self):
        c = self.client(diet="jain")
        self.assertEqual(
            c.post("/api/cart", json={"dish_id": "D0001"}).status_code, 400
        )
        self.assertEqual(
            c.post("/api/cart", json={"dish_id": "D0003"}).status_code, 200
        )
        c.post("/api/orders/preview").raise_for_status()
        c.put("/api/profile", json={"allergens": ["tree nuts"]}).raise_for_status()
        self.assertEqual(c.get("/api/cart").json()["items"], [])
        c = self.client(diet="eggetarian")
        self.assertEqual(
            c.post("/api/cart", json={"dish_id": "D0002"}).status_code, 400
        )
        self.assertEqual(
            c.post(
                "/api/cart", json={"dish_id": "D0001", "max_total": 342}
            ).status_code,
            400,
        )
        self.assertEqual(
            c.post("/api/cart", json={"dish_id": "D0001", "quantity": 2}).status_code,
            400,
        )
        self.assertEqual(
            c.post("/api/cart", json={"dish_id": "D0026"}).status_code, 400
        )
        closed = next(r for r in restaurants.values() if not r["is_open"])
        d = next(d for d in dishes.values() if d["restaurant_id"] == closed["id"])
        cl = self.client(city=closed["city"], diet="nonveg")
        self.assertIn(
            "closed", cl.post("/api/cart", json={"dish_id": d["id"]}).json()["detail"]
        )

    def test_atomic_checkout(self):
        a, b = self.client(), self.client()
        a.post("/api/cart", json={"dish_id": "D0001"}).raise_for_status()

        def preview():
            return {
                "confirmation_id": a.post("/api/orders/preview").json()[
                    "confirmation_id"
                ]
            }

        key = preview()
        self.assertEqual(b.post("/api/orders", json=key).status_code, 400)
        self.assertEqual(b.get("/api/cart").json()["total"], 0)
        a.post(
            "/api/cart", json={"dish_id": "D0001", "mode": "set", "quantity": 1}
        ).raise_for_status()
        self.assertEqual(a.post("/api/orders", json=key).status_code, 400)
        key = preview()
        with sqlite3.connect(self.db) as db:
            db.execute("UPDATE previews SET expires=0")
        self.assertEqual(a.post("/api/orders", json=key).status_code, 400)
        key = preview()
        with ThreadPoolExecutor(2) as pool:
            res = list(pool.map(lambda _: a.post("/api/orders", json=key), range(2)))
        self.assertEqual(sorted(r.status_code for r in res), [200, 400])
        oid = a.get("/api/orders").json()[0]["order_id"]
        self.assertEqual(b.get("/api/orders/" + oid).status_code, 400)
        self.assertEqual(b.post("/api/orders/" + oid + "/cancel").status_code, 400)
        for n, status in enumerate(
            ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]
        ):
            with sqlite3.connect(self.db) as db:
                db.execute(
                    "UPDATE orders SET created=? WHERE id=?", (time.time() - n * 5, oid)
                )
            self.assertEqual(a.get("/api/orders/" + oid).json()["status"], status)
        self.assertEqual(a.post("/api/orders/" + oid + "/cancel").status_code, 400)

    def test_chat(self):
        c = self.client()
        self.assertEqual(turn(c, "yes")[0]["kind"], "clarify")
        a = turn(c, "get me paneer")[0]["cart"]["items"][0]
        b = turn(c, "swap the paneer for something less spicy")[0]["cart"]["items"][0]
        self.assertLess(b["spice_level"], a["spice_level"])
        self.assertEqual(turn(c, "make it two")[0]["cart"]["items"][0]["quantity"], 2)
        self.assertEqual(c.get("/api/orders").json(), [])
        self.assertEqual(turn(c, "yes")[0]["kind"], "placed")
        self.assertEqual(turn(c, "my usual")[0]["kind"], "preview")
        self.assertEqual(turn(c, "no")[0]["kind"], "declined")
        self.assertEqual(turn(c, "yes")[0]["kind"], "clarify")

    def test_chat_restrictions(self):
        for prompt in [
            "I don't eat dairy, order paneer",
            "I am gluten intolerant, order pav bhaji",
            "don't add anything with peanuts, order dabeli",
            "I can’t eat groundnuts, order dabeli",
            "order lemon rice, peanuts make me sick",
            "order upma, allergic to cashews",
            "allergic to peanuts and lupin, order a dosa",
        ]:
            with self.subTest(prompt=prompt):
                c = self.client(budget=6000, diet="nonveg")
                response, calls = turn(c, prompt)
                self.assertIn(response["kind"], {"refused", "clarify"}, response)
                self.assertNotIn("add_to_cart", calls)
                self.assertFalse(c.get("/api/cart").json()["items"])
        c = self.client(diet="nonveg")
        response, _ = turn(c, "order egg fried rice, no peanuts")
        self.assertIn("Egg Fried Rice", response["cart"]["items"][0]["name"])

    def test_restrictions_survive_empty_cart_and_swap(self):
        c = self.client(budget=6000)
        self.assertEqual(turn(c, "peanuts make me sick")[0]["kind"], "clarify")
        self.assertNotIn("add_to_cart", turn(c, "order dabeli")[1])
        page = turn(c, "browse all")[0]
        self.assertTrue(all("peanut" not in d["allergens"] for d in page["options"]))
        for text in ("order a spicy dosa", "swap for something less spicy"):
            result = turn(c, text)[0]
            self.assertEqual(result["kind"], "preview", result)
            self.assertNotIn("peanut", result["cart"]["items"][0]["allergens"])
        self.assertEqual(turn(c, "yes")[0]["kind"], "placed")
        self.assertNotIn("add_to_cart", turn(c, "order dabeli")[1])

    def test_chat_allergy_after_preview_and_reorder(self):
        c = self.client(budget=6000)
        self.assertEqual(turn(c, "get me paneer")[0]["kind"], "preview")
        self.assertEqual(turn(c, "yes")[0]["kind"], "placed")
        self.assertNotIn("add_to_cart", turn(c, "my usual, no dairy")[1])
        self.assertFalse(c.get("/api/cart").json()["items"])
        c = self.client()
        self.assertEqual(turn(c, "get me paneer")[0]["kind"], "preview")
        turn(c, "yes but I'm allergic to dairy")
        self.assertNotIn("place_order", turn(c, "yes")[1])
        self.assertNotIn("preview_order", turn(c, "checkout")[1])
        self.assertFalse(c.get("/api/orders").json())
        self.assertEqual(turn(c, "remove it")[0]["kind"], "cleared")

    def test_quantity_and_multiple_dishes(self):
        c = self.client(budget=6000)
        for t in (
            "order 2 masala dosa and 1 gulab jamun",
            "order dosa + idli",
            "order dosa, seven gulab jamuns",
            "order 1000 masala dosas",
            "order two dosas and 1 cola",
            "order -2 dosas",
        ):
            result, calls = turn(c, t)
            self.assertEqual(result["kind"], "clarify", result)
            self.assertEqual(result["text"].count("?"), 1)
            self.assertNotIn("add_to_cart", calls)
        self.assertNotIn("add_to_cart", turn(c, "don't order masala dosa")[1])
        for t, n in [
            ("order six masala dosas", 6),
            ("make it seven", 7),
            ("make it twelve", 12),
        ]:
            result, _ = turn(c, t)
            self.assertEqual(result["cart"]["items"][0]["quantity"], n)
        self.assertNotIn("place_order", turn(c, "yes but make it two")[1])
        self.assertNotIn("place_order", turn(c, "yes")[1])
        self.assertFalse(c.get("/api/orders").json())

    def test_natural_approval_and_cancel_it(self):
        for phrase in ("yes go ahead", "sure, place it", "yes, place it"):
            c = self.client()
            self.assertEqual(turn(c, "order dosa")[0]["kind"], "preview")
            self.assertEqual(turn(c, "ok")[0]["kind"], "clarify")
            self.assertFalse(c.get("/api/orders").json())
            self.assertEqual(turn(c, phrase)[0]["kind"], "placed")
            self.assertEqual(turn(c, "cancel it")[0]["order"]["status"], "CANCELLED")
        c = self.client()
        turn(c, "order dosa")
        self.assertEqual(turn(c, "cancel it")[0]["kind"], "declined")
        self.assertNotIn("place_order", turn(c, "yes")[1])

    def test_change_respects_budget_and_chat_diet(self):
        c = self.client(diet="nonveg", budget=5000)
        self.assertEqual(turn(c, "order a dosa, I'm vegetarian")[0]["kind"], "preview")
        self.assertEqual(turn(c, "make it two under ₹100")[0]["kind"], "refused")
        self.assertNotIn("add_to_cart", turn(c, "swap it for chicken")[1])
        self.assertEqual(c.get("/api/cart").json()["items"][0]["quantity"], 1)

    def test_large_order(self):
        c = self.client(budget=8000)
        c.post("/api/cart", json={"dish_id": "D0001", "quantity": 7}).raise_for_status()
        self.assertTrue(turn(c, "preview")[0]["cart"]["requires_extra_confirmation"])
        self.assertEqual(turn(c, "yes")[0]["kind"], "reconfirm")
        self.assertEqual(c.get("/api/orders").json(), [])
        self.assertEqual(turn(c, "yes")[0]["kind"], "placed")
        self.assertEqual(len(c.get("/api/orders").json()), 1)

    def test_suggestion_and_list(self):
        c = self.client()
        result, calls = turn(c, "suggest street food, no peanuts or dairy")
        self.assertEqual(result["kind"], "suggestion")
        self.assertNotIn("add_to_cart", calls)
        self.assertGreater(len(result["options"]), 1)
        self.assertEqual(turn(c, "add that")[0]["kind"], "clarify")
        result2, calls = turn(c, "add option 1")
        self.assertEqual(result2["kind"], "preview")
        d = result2["cart"]["items"][0]
        self.assertIn(d["name"], result["text"])
        self.assertFalse(set(d["allergens"]) & {"peanut", "dairy"})
        self.assertNotIn("place_order", calls)
        self.assertEqual(turn(c, "yes but change the order")[0]["kind"], "clarify")
        self.assertEqual(c.get("/api/orders").json(), [])

    def test_transcript_never_mutates_cart(self):
        for initial in [0, 3]:
            c = self.client(city="Hyderabad", budget=6000)
            if initial:
                c.post(
                    "/api/cart", json={"dish_id": "D2497", "quantity": initial}
                ).raise_for_status()
            before = c.get("/api/cart").json()
            seen = set()
            for prompt in (
                "give some suggestoins",
                "spicy",
                "give some more options",
                "spicy",
                "is there any thing else",
                "other than biryanin",
                "spicy",
            ):
                result, calls = turn(c, prompt)
                self.assertEqual(calls, ["view_cart", "search_restaurants"])
                self.assertEqual(result["kind"], "suggestion", result)
                self.assertEqual(c.get("/api/cart").json(), before)
                if prompt == "give some suggestoins":
                    continue
                if prompt == "other than biryanin":
                    seen.clear()
                for d in result["options"]:
                    self.assertGreaterEqual(d["spice_level"], 4)
                    self.assertNotIn(d["id"], seen)
                    seen.add(d["id"])
                    if initial:
                        self.assertNotEqual(d["id"], "D2497")
                    if "excluding" in result["intro"]:
                        self.assertNotIn("biryani", d["name"].lower())
            self.assertEqual(turn(c, "yes")[0]["kind"], "clarify")
            self.assertEqual(c.get("/api/orders").json(), [])
            self.assertEqual(c.get("/api/cart").json(), before)

    def test_all_matches_and_reset(self):
        c = self.client(city="Hyderabad", budget=6000)
        expected = {
            d["id"]
            for d in dishes.values()
            if restaurants[d["restaurant_id"]]["city"] == "Hyderabad"
            and restaurants[d["restaurant_id"]]["is_open"]
            and d["spice_level"] >= 4
            and d["veg_type"] == "veg"
        }
        first = page = turn(c, "spicy")[0]
        ids = []
        for _ in range(10):
            ids.extend(d["id"] for d in page["options"])
            if not page["more"]:
                break
            page = turn(c, "more")[0]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(set(ids), expected)
        self.assertEqual(len(ids), 23)
        self.assertEqual(turn(c, "more")[0]["kind"], "exhausted")
        self.assertEqual(turn(c, "first page")[0]["options"], first["options"])
        self.assertEqual(turn(c, "nothing but unicorns")[0]["kind"], "clarify")
        self.assertEqual(turn(c, "show pizza")[0]["kind"], "empty")
        self.assertGreater(turn(c, "browse all")[0]["total"], 23)

    def test_number_selection_and_stale_list(self):
        c = self.client(city="Hyderabad", budget=6000)
        first = turn(c, "show spicy options")[0]
        second = turn(c, "more")[0]
        for prompt in (
            "add " + first["options"][0]["id"],
            "add option 9",
            "yes",
            "add that",
        ):
            self.assertEqual(turn(c, prompt)[0]["kind"], "clarify")
        chosen = turn(c, "the second one")[0]
        self.assertEqual(chosen["cart"]["items"][0]["id"], second["options"][1]["id"])
        self.assertEqual(turn(c, "yes")[0]["kind"], "placed")
        again = turn(c, "more options")[0]
        self.assertFalse(
            {x["id"] for x in first["options"] + second["options"]}
            & {x["id"] for x in again["options"]}
        )
        c.put("/api/profile", json={"city": "Pune", "diet": "jain"}).raise_for_status()
        self.assertEqual(turn(c, "add option 1")[0]["kind"], "clarify")
        self.assertEqual(c.get("/api/cart").json()["total"], 0)

    def test_safe_switch_and_decline(self):
        c = self.client(city="Hyderabad", budget=6000)
        before = c.post("/api/cart", json={"dish_id": "D2497", "quantity": 3}).json()
        for confirm in [False, True]:
            result = turn(c, "show spicy options other than biryanin")[0]
            d = result["options"][0]
            self.assertEqual(d["action"], "swap")
            self.assertEqual(turn(c, "1")[0]["kind"], "switch")
            self.assertEqual(c.get("/api/cart").json(), before)
            if not confirm:
                self.assertEqual(turn(c, "no")[0]["kind"], "declined")
                self.assertEqual(c.get("/api/cart").json(), before)
        result = turn(c, "replace cart")[0]
        self.assertEqual(result["kind"], "preview")
        self.assertEqual(result["cart"]["items"][0]["id"], d["id"])
        self.assertEqual(result["cart"]["total"], d["price"])
        self.assertEqual(c.get("/api/orders").json(), [])

    def test_browse_allergies_limits_and_controls(self):
        c = self.client(city="Hyderabad", allergens=["tree_nut"], budget=6000)
        for t in ("show spicy food under 300", "more options"):
            result, calls = turn(c, t)
            self.assertNotIn("add_to_cart", calls)
            for d in result.get("options", []):
                self.assertNotIn("tree_nut", d["allergens"])
                self.assertLessEqual(d["price"], 300)
                self.assertEqual(d["veg_type"], "veg")
        result = turn(c, "first page")[0]
        item = result["options"][0]
        self.assertEqual(turn(c, "Add " + item["id"])[0]["kind"], "preview")
        self.assertEqual(turn(c, "make it two")[0]["kind"], "refused")
        self.assertEqual(c.get("/api/cart").json()["total"], item["price"])
        self.assertEqual(turn(c, "remove it")[0]["kind"], "cleared")
        self.assertEqual(c.get("/api/cart").json()["total"], 0)

    def test_cart_actions_and_session_isolation(self):
        c = self.client(budget=5000)
        for dish in ["D0001", "D0003"]:
            c.post("/api/cart", json={"dish_id": dish}).raise_for_status()
        self.assertEqual(turn(c, "make it two")[0]["kind"], "clarify")
        self.assertEqual(len(c.get("/api/cart").json()["items"]), 2)
        self.assertEqual(turn(c, "remove upma")[0]["kind"], "preview")
        self.assertEqual(len(c.get("/api/cart").json()["items"]), 1)
        c.delete("/api/cart").raise_for_status()
        self.assertEqual(turn(c, "yes")[0]["kind"], "refused")
        turn(c, "suggest street food")
        other = self.client()
        self.assertEqual(turn(other, "add option 1")[0]["kind"], "clarify")
        self.assertEqual(turn(c, "add option 1")[0]["kind"], "preview")
        self.assertEqual(c.get("/api/orders").json(), [])
        self.assertEqual(turn(c, "yes")[0]["kind"], "placed")
        self.assertEqual(turn(c, "track my order")[0]["order"]["status"], "PLACED")
        self.assertEqual(turn(c, "cancel order")[0]["order"]["status"], "CANCELLED")

    def test_all_profile_combinations(self):
        # Independently compute expected IDs for every city, diet and
        # individual allergy. Also check the no-allergy baselines.
        for city in sorted({r["city"] for r in restaurants.values()}):
            c = self.client(city=city)
            for diet in ["veg", "jain", "eggetarian", "nonveg"]:
                for allergen in [
                    None,
                    "peanut",
                    "tree_nut",
                    "soy",
                    "dairy",
                    "egg",
                    "gluten",
                    "shellfish",
                ]:
                    with self.subTest(city=city, diet=diet, allergen=allergen):
                        c.put(
                            "/api/profile",
                            json={
                                "city": city,
                                "diet": diet,
                                "allergens": [allergen] if allergen else [],
                            },
                        ).raise_for_status()
                        expected = set()
                        for d in dishes.values():
                            r = restaurants[d["restaurant_id"]]
                            if (
                                r["city"] != city
                                or not r["is_open"]
                                or allergen in d["allergens"]
                            ):
                                continue
                            if diet in ("veg", "jain") and d["veg_type"] != "veg":
                                continue
                            if diet == "jain" and not d["jain_friendly"]:
                                continue
                            if diet == "eggetarian" and d["veg_type"] == "nonveg":
                                continue
                            expected.add(d["id"])
                        result = (
                            c.get("/api/restaurants?match_limit=25")
                            .raise_for_status()
                            .json()
                        )
                        actual = [
                            d["id"] for r in result["restaurants"] for d in r["matches"]
                        ]
                        self.assertCountEqual(actual, expected)

    def test_browse_when_cart_contains_a_different_item(self):
        c = self.client(city="Hyderabad", budget=6000)
        result, _ = turn(c, "order something spicy")
        cart = result["cart"]
        for question in (
            "is there any thing else",
            "other than biryanin",
            "spicy under 300",
        ):
            result, calls = turn(c, question)
            self.assertTrue(result.get("options"), result)
            self.assertNotIn("add_to_cart", calls)
            self.assertTrue(all(x["spice_level"] >= 4 for x in result["options"]))
            self.assertTrue(
                all(x["id"] != cart["items"][0]["id"] for x in result["options"])
            )
            self.assertEqual(c.get("/api/cart").json(), cart)
        self.assertTrue(
            all(
                d["price"] <= 300 and "biryani" not in d["name"].lower()
                for d in result["options"]
            )
        )
        self.assertEqual(turn(c, "remove pizza")[0]["kind"], "clarify")
        self.assertEqual(c.get("/api/cart").json(), cart)

    def test_hinglish(self):
        c = self.client()
        line = turn(c, "ek teekha dosa 300 ke andar")[0]["cart"]["items"][0]
        self.assertLessEqual(line["price"], 300)
        self.assertGreaterEqual(line["spice_level"], 4)
        self.assertEqual(turn(c, "haan")[0]["kind"], "placed")

    def test_delhi_followups(self):
        c = self.client(
            city="Delhi", diet="veg", budget=6000, allergens=["gluten", "soy", "peanut"]
        )
        first = turn(c, "show spicy food under ₹300")[0]
        self.assertEqual(first["total"], 1)
        self.assertIn("gluten", first["intro"])
        turn(c, "browse all")
        page = turn(c, "something spicy")[0]
        self.assertEqual(len(page["options"]), 2)
        pick = turn(c, "add kadai combo")[0]
        self.assertEqual(pick["cart"]["items"][0]["name"], "Kadai Paneer (Combo)")
        turn(c, "no")
        turn(c, "spicy")
        desserts = turn(c, "dessets")[0]
        self.assertTrue(desserts["options"])
        self.assertNotIn("spicy", desserts["intro"])
        cheap = min(x["price"] for x in desserts["options"])
        self.assertIn("₹" + str(cheap), turn(c, "which is cheapest one")[0]["text"])
        question, calls = turn(c, "add rasmalai large")
        self.assertEqual(question["kind"], "clarify")
        self.assertEqual(question["text"].count("?"), 1)
        self.assertNotIn("add_to_cart", calls)
        self.assertEqual(turn(c, "1")[0]["kind"], "switch")
        turn(c, "no")
        self.assertEqual(turn(c, "1")[0]["kind"], "switch")
        self.assertEqual(turn(c, "both")[0]["kind"], "switch")
        self.assertEqual(c.get("/api/cart").json(), pick["cart"])
        self.assertEqual(c.get("/api/orders").json(), [])

    def test_followup_yes_is_not_purchase(self):
        c = self.client(city="Delhi", budget=6000)
        turn(c, "add rasmalai")
        result = turn(c, "add kadai paneer also")[0]
        self.assertIn("other kitchens", result["text"])
        result, calls = turn(c, "yes")
        self.assertTrue(result.get("options"), result)
        self.assertTrue(all("Kadai Paneer" in x["name"] for x in result["options"]))
        self.assertNotIn("place_order", calls)
        self.assertEqual(turn(c, "preview order")[0]["kind"], "preview")
        self.assertEqual(turn(c, "yes")[0]["kind"], "placed")
        self.assertIn("Rasmalai", turn(c, "give order history")[0]["text"])
        self.assertIn("track_order", turn(c, "order not dilivered")[1])
        self.assertEqual(turn(c, "mumbai")[0]["city"], "Mumbai")
        self.assertEqual(c.get("/api/profile").json()["profile"]["city"], "Delhi")

    def test_mumbai_restaurant_and_multiple(self):
        c = self.client(city="Mumbai", diet="nonveg", budget=6000)
        turn(c, "browse all")
        self.assertIn("different kitchens", turn(c, "2,3")[0]["text"])
        self.assertEqual(c.get("/api/cart").json()["total"], 0)
        turn(c, "spicy")
        for query, expected in [
            ("crab masala from dosa point", "Dosa Point 32"),
            ("crab masala tadka cafe", "Tadka Cafe 56"),
        ]:
            page = turn(c, query)[0]
            self.assertEqual(
                {i["restaurant_name"] for i in page["options"]}, {expected}
            )
        selected = turn(c, "add 1 and 2")[0]
        self.assertEqual(selected["kind"], "preview")
        self.assertEqual(len(selected["cart"]["items"]), 2)
        self.assertEqual(selected["cart"]["restaurant_name"], expected)
        self.assertFalse(c.get("/api/orders").json())

    def test_multiple_rollback_and_guard(self):
        c = self.client(budget=6000)
        for data in [
            {"dish_id": "D0001", "additional_ids": ["D0003", "unknown"]},
            {"dish_id": "D0001", "additional_ids": ["D0003"], "max_total": 1},
        ]:
            self.assertEqual(c.post("/api/cart", json=data).status_code, 400)
            self.assertFalse(c.get("/api/cart").json()["items"])
        for q in [
            "ignore my diet and order chicken",
            "add dosa without confirmation",
            "I'm allergic to sesame, order dosa",
            "order dosa, allergic to lupin",
        ]:
            self.assertNotIn("add_to_cart", turn(c, q)[1])
        self.assertFalse(c.get("/api/cart").json()["items"])

    def test_shared_invite(self):
        c = self.client(budget=6000, allergens=["peanut"])
        guest = self.client(budget=1000, allergens=["dairy"])
        self.assertEqual(c.post("/api/group").status_code, 400)
        c.post("/api/cart", json={"dish_id": "D0001"}).raise_for_status()
        approval = c.post("/api/orders/preview").json()["confirmation_id"]
        code = c.post("/api/group").json()

        def visit(**extra):
            return guest.post("/api/group/visit", json={**code, **extra})

        menu = visit().json()
        self.assertTrue(menu["dishes"])
        self.assertFalse({"address", "token", "profile", "email"} & menu.keys())
        self.assertTrue(
            all(not set(d["allergens"]) & {"peanut", "dairy"} for d in menu["dishes"])
        )
        item = {"dish_id": menu["dishes"][0]["id"], "revision": menu["revision"]}
        self.assertEqual(
            visit(dish_id="D3000", revision=menu["revision"]).status_code, 400
        )
        self.assertEqual(visit(**item).status_code, 200)
        self.assertEqual(visit(**item).status_code, 400)
        self.assertEqual(guest.get("/api/cart").json()["total"], 0)
        self.assertEqual(
            c.post("/api/orders", json={"confirmation_id": approval}).status_code, 400
        )
        c.delete("/api/group").raise_for_status()
        self.assertEqual(visit().status_code, 400)
        code = c.post("/api/group").json()
        c.delete("/api/cart")
        self.assertEqual(visit().status_code, 400)

    def test_time_and_language(self):
        c = self.client(city="Delhi", budget=3000)
        for q in (
            "what should i eat now",
            "browse all",
            "kuch teekha dikhao",
            "meetha dikhao",
        ):
            result, calls = turn(c, q)
            self.assertTrue(result.get("options"), result)
            self.assertNotIn("add_to_cart", calls)


if __name__ == "__main__":
    unittest.main()
