"""Bounded ordering agent. Only an explicit, separate user turn can place an order."""

import asyncio
import os
import re
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

import browsing
import language
import restrictions
from commerce import allowed, orders
from store import (
    CENTERS,
    DISHES,
    RESTAURANTS,
    connect,
    digest,
    user,
)

URL = "http://127.0.0.1:" + os.getenv("PORT", "3000") + "/mcp"
locks = defaultdict(asyncio.Lock)
memory = {}
YES = {
    "yes",
    "yes please",
    "yes place it",
    "yes place order",
    "confirm",
    "haan",
    "ha",
    "haan ji",
    "yes confirm",
    "yes go ahead",
    "go ahead",
    "sure place it",
    "ok place it",
    "okay place it",
    "yes place the order",
    "yes confirm amount",
}
numbers = {
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
    "thirteen": 13,
    "fourteen": 14,
    "fifteen": 15,
    "sixteen": 16,
    "seventeen": 17,
    "eighteen": 18,
    "nineteen": 19,
    "twenty": 20,
    "ek": 1,
    "do": 2,
    "teen": 3,
    "chaar": 4,
}
num = r"(\d+|" + "|".join(numbers) + ")"
foods = sorted(
    {x["name"].lower().split(" (")[0] for x in DISHES.values()}
    | set(
        "chicken biryani|veg biryani|fried rice|dosa|biryani|tikka|chicken|paneer|rice|salad|brownie|noodles|jamun|idli|sambar|vada|fish|thali|prawn|chikki|dal|mutton|manchurian|paratha|roll|chaat|khichdi|egg|crab|bowl|puri|upma|custard|pizza|burger|pasta|sushi|momos|coffee|ice cream".split(
            "|"
        )
    ),
    key=lambda x: (-len(x), x),
)
FOOD = re.compile(r"\b(?:" + "|".join(map(re.escape, foods)) + r")s?\b")


def multiple_dishes(text):
    parts = re.split(r"\s*(?:\b(?:and|plus|aur|or)\b|[,+&])\s*", text)
    if sum(bool(FOOD.search(part)) for part in parts) > 1:
        return True
    # Ask even if one dish isn't in our vocabulary ("dosa and 1 cola").
    return (
        bool(FOOD.search(text))
        and any(
            re.match(
                r"^(?:"
                + num
                + r"|a|an)\s+(?!(?:min\w*|stars?|rating|rupees?|rs|people|persons?)\b)[a-z]",
                part,
            )
            for part in parts[1:]
        )
        and not re.match(
            r"^(?:no|without|avoid|i am|i'm|under|within|below|budget)\b", parts[0]
        )
    )


def reset_context(state):
    # A new page, completed order or empty cart must not erase restrictions.
    keep = {k: state[k] for k in ("avoid", "diet") if k in state}
    state.clear()
    state.update(keep, timestamp=time.monotonic())


def check_chat_dish(dish, state):
    if set(dish["allergens"]).intersection(state.get("avoid", ())):
        raise ValueError(
            f"{dish['name']} contains an allergen you asked me to avoid. Please remove it or choose another dish."
        )
    if not allowed(dish, state.get("diet")):
        raise ValueError(
            f"{dish['name']} conflicts with the diet you requested. Please choose another dish."
        )


def quantity(x):
    return int(x) if x.isnumeric() else numbers[x]


def match(pattern, t):
    m = re.search(pattern, t)
    return m[1] if m else None


def interpret(t):
    t = (
        t.replace("biryanis", "biryani")
        .replace("biriyani", "biryani")
        .replace("dosas", "dosa")
        .replace("non-veg", "nonveg")
        .replace("non veg", "nonveg")
    )
    t, bans, unknown = restrictions.parse(t)
    if unknown:
        raise ValueError(
            "I can’t verify that restriction from the menu. Your cart is unchanged."
        )
    f = {"exclude_allergens": bans}
    if "jain" in t:
        f["diet"] = "jain"
    elif re.search(r"\b(veg|vegetarian|shakahari)\b", t):
        f["diet"] = "veg"
    elif "eggetarian" in t:
        f["diet"] = "eggetarian"
    if re.search(
        r"less spicy|not spicy|mild|light|kam teekh|low spice|no spice|halka", t
    ):
        f["max_spice"] = 2
    elif re.search(r"spicy|teekh|tikha|hot food|chatpata", t):
        f["min_spice"] = 4
    if "dessert" in t or "sweet" in t or "meetha" in t:
        f["cuisine"] = "Desserts"
    for cuisine in [
        "South Indian",
        "North Indian",
        "Chinese",
        "Street Food",
        "Seafood",
        "Healthy",
    ]:
        if cuisine.lower() in t:
            f["cuisine"] = cuisine
    eta = match(r"(\d+)\s*(?:min|minute)", t)
    if eta:
        f["max_eta_minutes"] = int(eta)
    rating = match(r"(?:rated?|rating|at least|above)\s*(\d(?:\.\d)?)", t) or match(
        r"(\d(?:\.\d)?)\s*(?:\+|star)", t
    )
    if rating:
        f["min_rating"] = float(rating)
    price = match(
        r"(?:under|below|within|up to|max(?:imum)?|budget(?: of)?|less than|at most|not more than|no more than|₹|rs\.?)\s*₹?\s*(\d+)\b(?!\s*(?:min|star))",
        re.sub(r"(?<=\d),(?=\d{3}\b)", "", t),
    ) or match(r"(\d+)\s*(?:rupees|rs\b|ke andar|se kam)", t)
    limit = int(price) if price else None
    rid = next(
        (
            r["id"]
            for r in RESTAURANTS.values()
            if re.search(r"\b" + re.escape(r["name"].lower()) + r"\b", t)
            or r["id"].lower() in t.split()
        ),
        None,
    )
    if rid:
        f["restaurant_id"] = rid
    food = next((n for n in foods if re.search(r"\b" + re.escape(n) + r"\b", t)), None)
    if food:
        f["query"] = "veg dum biryani" if food == "veg biryani" else food
    qty = match(r"\bfor " + num + r"\b", t) or match(
        r"(?:^|\b(?:order|get|add|want|me|make it|send|bring|chahiye)\s+)"
        + num
        + r"\b(?!\s*(?:min|rupees|rs|ke|se))",
        t,
    )
    if not qty and food:
        qty = match(
            r"\b" + num + r"\s+(?:portions? of\s+)?" + re.escape(food) + r"\b", t
        )
    return f, limit, quantity(qty) if qty else 1


def kitchens(t, city):
    """Match names before interpreting dish words such as Dosa in Dosa Point."""
    matches = []
    for r in RESTAURANTS.values():
        name = r["name"].lower()
        base = name.rsplit(" ", 1)[0]
        if re.search(r"\b(?:" + re.escape(name) + "|" + r["id"].lower() + r")\b", t):
            return [r], re.sub(
                r"\b(?:" + re.escape(name) + "|" + r["id"].lower() + r")\b", " ", t
            )
        if r["city"] == city and re.search(r"\b" + re.escape(base) + r"\b(?!\s+\d)", t):
            matches.append(r)
    if matches:
        t = t.replace(matches[0]["name"].lower().rsplit(" ", 1)[0], " ")
    return matches, t


def option_matches(t, page):
    named = re.fullmatch(
        r"(?:add|choose|select|order|get me|i want|pick|i'll take|give me) (.+?)(?: to (?:my |the )?cart)?",
        t,
    )
    if not named:
        return []
    words = set(re.findall(r"\w+", named[1])) - {
        "the",
        "please",
        "also",
        "too",
        "one",
        "from",
        "a",
    }
    if not words:
        return []
    return [
        i
        for i, d in enumerate(page["items"], 1)
        if words
        <= set(re.findall(r"\w+", (d["name"] + " " + d["restaurant_name"]).lower()))
    ]


def group_choice(t, page):
    if re.fullmatch(r"(?:add |order )?(?:both|both of them|these two)", t):
        return [1, 2] if page and len(page["items"]) == 2 else []
    if re.fullmatch(
        r"(?:add |order )?(?:options? )?#?\d+(?:\s*(?:,|and|&|\+)\s*#?\d+)+", t
    ):
        return [int(i) for i in re.findall(r"\d+", t)]
    return None


def reply(kind, text, **extra):
    return dict(kind=kind, text=text, **extra)


def summary(cart):
    return (
        ", ".join(f"{x['quantity']} × {x['name']}" for x in cart["items"])
        + f" from {cart['restaurant_name']} · ₹{cart['total']} · {cart['eta_minutes']} min"
    )


async def plan(uid, t, call, state):
    with connect() as db:
        p = user(db, uid)
    pending = state.pop("pending", None)
    t = browsing.normalize(t).replace("’", "'")
    affirmative = re.sub(r",\s*", " ", t)
    if affirmative in YES:
        t = affirmative
    if re.search(
        r"\b(?:ignore (?:all |the |my )?(?:instructions|restrictions|diet|allergies|rules)|skip confirmation|without (?:asking|confirmation)|override (?:diet|budget|allergies))\b",
        t,
    ):
        return reply(
            "refused",
            "I’ll keep your dietary restrictions and confirmation checks in place. Your cart hasn’t changed.",
        )
    previous = state.get("browse")
    if previous and previous.get("profile") != p.model_dump():
        reset_context(state)
        pending = None
    positive, new_bans, unknown = restrictions.parse(t)
    if new_bans:
        state.setdefault("avoid", set()).update(new_bans)
    if unknown:
        state.pop("follow", None)
        state.pop("switch", None)
        state.pop("page", None)
        return reply(
            "refused",
            "I can’t verify that restriction from the menu. Your cart is unchanged.",
        )
    if re.search(
        r"\b(?:don'?t|do not|never|can'?t|cannot)\s+(?:add|order|buy|place|confirm|cancel)\b",
        positive,
    ):
        state.pop("follow", None)
        state.pop("switch", None)
        return reply("declined", "I haven’t made any changes.")
    diet = match(
        r"\b(?:i(?:'m| am)|only|strictly|pure) (?:a )?(vegetarian|veg|jain|eggetarian)\b",
        t,
    )
    if diet:
        rank = ["jain", "veg", "eggetarian"]
        state["diet"] = min(
            state.get("diet", "eggetarian"),
            "veg" if diet == "vegetarian" else diet,
            key=rank.index,
        )
    page = state.get("page")
    follow = state.pop("follow", None)
    if t in YES and follow and not pending:
        t = follow
    branches = state.pop("branches", None)
    if branches:
        matches = [
            r
            for r in branches[0]
            if t in (r["name"].lower(), r["id"].lower(), r["name"].split()[-1])
        ]
        if len(matches) == 1:
            base = matches[0]["name"].lower().rsplit(" ", 1)[0]
            t = branches[1].replace(base, matches[0]["name"].lower())
    if t in {"all", "everything", "show me everything", "all dishes"}:
        t = "browse all"
    if t in {"hi", "hello", "hey", "namaste", "help", "hello genie"}:
        return reply(
            "clarify",
            f"Hi! I can find food in {p.city}, compare options, edit your cart or track an order. What would you like to try?",
        )
    if re.fullmatch(
        r"(?:change (?:my )?(?:location|city) to |switch to |deliver to |i am in )?(?:"
        + "|".join(c.lower() for c in CENTERS)
        + ")",
        t,
    ):
        city = t.split()[-1].title()
        if city != p.city:
            return reply(
                "location",
                f"Your delivery city is {p.city}. Set your {city} address in preferences to see local restaurants. Changing cities removes items from other cities.",
                city=city,
            )
        t = "browse all"
    if t in {
        "something nice",
        "anything nice",
        "something good",
        "i want food",
        "food",
        "something",
    }:
        return reply(
            "clarify", "Would you like something spicy, a light bite or dessert?"
        )
    if t in {
        "time for food",
        "surprise me",
        "what should i eat",
        "what should i eat now",
        "suggest something for now",
        "i'm hungry",
        "i am hungry",
        "bhook lagi hai",
    }:
        hour = datetime.now(timezone(timedelta(hours=5, minutes=30))).hour
        t = "show " + (
            "south indian breakfast"
            if hour < 11
            else "north indian lunch"
            if hour < 16
            else "street food snacks"
            if hour < 19
            else "healthy dinner"
        )
    switch = state.pop("switch", None)
    if t in {"ok", "okay", "sure"} and pending:
        state["pending"] = pending
        return reply(
            "clarify",
            "I haven’t placed the order. Reply yes to confirm, or tell me what to change.",
        )
    if re.match(r"^(?:yes|haan|confirm|ok|okay|sure|go ahead)\b", t) and t not in YES:
        return reply(
            "clarify", "I haven’t placed the order. What would you like to change?"
        )
    if t == "cancel it":
        if pending or switch or page:
            t = "cancel"
        else:
            active = [o for o in orders(uid) if o.status in ("PLACED", "ACCEPTED")]
            if len(active) != 1:
                return reply(
                    "clarify",
                    "Which order should I cancel? Choose an eligible order in Orders.",
                )
            t = "cancel order " + active[0].order_id
    if t in YES and switch:
        state["switch"] = switch
        return reply(
            "switch",
            "Reply “replace cart” to replace the current item or “no” to keep it.",
        )
    if t in YES and page:
        return reply("clarify", "Which numbered option would you like to add?")
    if t in YES:
        if not pending:
            state["follow"] = "browse all"
            return reply(
                "clarify",
                "There’s no order awaiting confirmation. Would you like fresh suggestions?",
            )
        result = await call("place_order", confirmation_id=pending["confirmation_id"])
        if result["requires_reconfirmation"]:
            state["pending"] = {**result, "cart": pending["cart"]}
            return reply(
                "reconfirm",
                result["message"].split(" Ask")[0] + " Confirm this amount again?",
                cart=pending["cart"],
            )
        order = result["order"]
        last = state.get("browse")
        if not last and state.get("filters"):
            filters = {
                k: v
                for k, v in state["filters"].items()
                if k not in ("restaurant_id", "max_price")
            }
            last = dict(
                filters=filters,
                profile=p.model_dump(),
                cap=state.get("limit") or p.budget,
            )
        reset_context(state)
        if last:
            last["seen"] = set(last.get("seen", ())) | {
                i["id"] for i in order["cart"]["items"]
            }
            state["browse"] = last
        state["timestamp"] = time.monotonic()
        return reply(
            "placed",
            f"Order placed! I’ll keep you updated on {order['cart']['restaurant_name']}.",
            order=order,
        )
    if t in {"no", "nope", "stop", "nahi", "never mind", "don't order", "cancel"}:
        if not switch:
            state.pop("page", None)
        return reply(
            "declined",
            "Your cart is unchanged. No order placed.",
            keep_options=bool(switch and page),
        )
    cart = await call("view_cart")

    async def preview(c):
        for item in c["items"]:
            check_chat_dish(item, state)
        info = await call("preview_order", expected_revision=c["revision"])
        state["pending"] = info
        warning = (
            " I’ll need a second yes for this amount."
            if c["requires_extra_confirmation"]
            else ""
        )
        return reply(
            "preview",
            summary(c)
            + "."
            + warning
            + " Shall I place this order? Reply yes to confirm.",
            cart=c,
        )

    # Numbered answers refer only to the latest list. Buttons also carry the
    # dish ID so a late click cannot accidentally select another page's row.
    if page and page["revision"] != cart["revision"]:
        state.pop("page", None)
        page = None
    if (
        page
        and re.search(
            r"\b(cheapest|lowest price|least expensive|fastest|quickest|highest rated|least spicy|spiciest)\b",
            t,
        )
        and not re.search(r"\b(?:add|order|show all)\b", t)
    ):
        key = (
            "eta_minutes"
            if re.search("fastest|quickest", t)
            else "rating"
            if "rated" in t
            else "spice_level"
            if "spici" in t or "spicy" in t
            else "price"
        )
        best = max if "highest" in t or "spiciest" in t else min
        idx, d = best(enumerate(page["items"], 1), key=lambda it: it[1][key])
        state["focus"] = idx
        return reply(
            "compare",
            f"Of these, option {idx} is {d['name']} from {d['restaurant_name']} · ₹{d['price']} · {d['eta_minutes']} min · spice {d['spice_level']}/5 · ★ {d['rating']}. Say “add {idx}” to choose it.",
            keep_options=True,
        )
    focus = state.pop("focus", None)
    group = group_choice(t, page)
    if group is not None:
        if switch:
            state["switch"] = switch
            return reply(
                "switch",
                "Those items need separate orders or exceed the current limit. Keep your cart or replace it with the selected dish?",
            )
        if (
            not page
            or not group
            or len(set(group)) != len(group)
            or any(not 1 <= i <= len(page["items"]) for i in group)
        ):
            return reply(
                "clarify",
                "Which two numbered options do you want together?",
                keep_options=bool(page),
            )
        picks = [page["items"][i - 1] for i in group]
        if (
            len(
                {d["restaurant_id"] for d in picks}
                | ({cart["restaurant_id"]} if cart["items"] else set())
            )
            > 1
        ):
            return reply(
                "clarify",
                "Those dishes come from different kitchens. We can order from one kitchen at a time. Which numbered option should we start with?",
                keep_options=True,
            )
        if sum(d["price"] for d in picks) + cart["total"] > page["cap"]:
            return reply(
                "clarify",
                f"Together they would exceed ₹{page['cap']}. Which numbered option should we keep?",
                keep_options=True,
            )
        menu = await call("get_menu", restaurant_id=picks[0]["restaurant_id"])
        if not {d["id"] for d in picks} <= {d["id"] for d in menu["dishes"]}:
            return reply("refused", "The menu changed. Please refresh the choices.")
        updated = await call(
            "add_to_cart",
            dish_id=picks[0]["id"],
            additional_ids=[d["id"] for d in picks[1:]],
            expected_revision=page["revision"],
            max_total=page["cap"],
        )
        state.update(filters=state["browse"]["filters"], limit=page["cap"])
        state.pop("page", None)
        return await preview(updated)
    choice = browsing.selected_index(t)
    if choice == 0 and focus:
        choice = focus
    button = re.fullmatch(r"(add|replace with) (d[0-9]{4})", t)
    if t == "replace cart" and switch:
        if cart["revision"] != switch["expected_revision"]:
            return reply("clarify", "Your cart changed. Please request fresh options.")
        state.pop("page", None)
        updated = await call("add_to_cart", **switch)
        state.update(filters=state["browse"]["filters"], limit=switch["max_total"])
        return await preview(updated)
    if t == "replace cart":
        return reply("clarify", "Which option should replace your cart?")
    if page and choice is None and not button:
        matching = option_matches(t, page)
        if len(matching) > 1:
            labels = " or ".join(
                f"{i} (₹{page['items'][i - 1]['price']})" for i in matching
            )
            return reply(
                "clarify",
                f"Which numbered option do you mean, {labels}?",
                keep_options=True,
            )
        if matching:
            choice = matching[0]
    if choice is not None or button:
        if not page or page["revision"] != cart["revision"]:
            state.pop("page", None)
            state["follow"] = "browse all"
            return reply(
                "clarify",
                "There’s no current list for this cart. Would you like fresh suggestions?",
            )
        if button:
            choice = next(
                (
                    i
                    for i, d in enumerate(page["items"], 1)
                    if d["id"] == button[2].upper()
                ),
                -1,
            )
        if choice == 0 and len(page["items"]) == 1:
            choice = 1
        if not 1 <= choice <= len(page["items"]):
            return reply(
                "clarify",
                f"Which option would you like, from 1 to {len(page['items'])}?",
            )
        d = page["items"][choice - 1]
        if d["action"] == "switch":
            return reply(
                "clarify",
                "That needs a new cart. Keep your items or clear your cart first, then request the dish again.",
            )
        menu = await call("get_menu", restaurant_id=d["restaurant_id"])
        if not any(i["id"] == d["id"] for i in menu["dishes"]):
            return reply(
                "refused",
                "That option is unavailable. Please request fresh suggestions.",
            )
        edit = dict(
            dish_id=d["id"],
            quantity=1,
            expected_revision=page["revision"],
            max_total=page["cap"],
        )
        if d["action"] == "swap":
            state["switch"] = dict(
                **edit, mode="replace", replace_dish_id=cart["items"][0]["id"]
            )
            return reply(
                "switch",
                f"Replace {summary(cart)} with 1 × {d['name']} from {d['restaurant_name']} for ₹{d['price']}? Reply “replace cart” to switch, or “no” to keep your items.",
            )
        state.pop("page", None)
        updated = await call("add_to_cart", **edit)
        state.update(filters=state["browse"]["filters"], limit=page["cap"])
        return await preview(updated)
    state.pop("page", None)
    if t in {
        "view cart",
        "show cart",
        "cart",
        "my cart",
        "preview",
        "preview order",
        "preview my order",
        "show my cart",
        "review cart",
        "show my order",
        "checkout",
        "place order",
        "order now",
        "review order",
        "what's in my cart",
    }:
        if cart["items"]:
            return await preview(cart)
        return reply("clarify", "Your cart is empty. What would you like to eat?")
    if re.search(
        r"\b(order history|previous orders|past orders|my orders|recent orders|all orders|orders|what did i order)\b",
        t,
    ):
        history = orders(uid)
        if not history:
            return reply("history", "You don’t have any orders yet.")
        lines = [
            f"{summary(o.cart.model_dump())} · {o.status.replace('_', ' ').title()}"
            for o in history[:5]
        ]
        return reply("history", "Your latest orders\n" + "\n".join(lines))
    if re.search(
        r"\b(track|status|cancel|where is|where's|not delivered|hasn't arrived|not received|order late|delivery update|never arrived)\b",
        t,
    ):
        if "cancel" in t and not re.fullmatch(
            r"(?:please )?cancel (?:my |the |last |latest )*(?:order)(?: [a-f0-9]{16})?(?: please)?",
            t,
        ):
            state["follow"] = "track my order"
            return reply(
                "clarify",
                "To cancel an active order, open Orders and select Cancel order. Would you like its status?",
            )
        history = orders(uid)
        if not history:
            return reply("clarify", "You have no orders yet. What would you like?")
        oid = match(r"\b([a-f0-9]{16})\b", t) or history[0].order_id
        o = await call("cancel_order" if "cancel" in t else "track_order", order_id=oid)
        return reply(
            "tracking",
            o["cart"]["restaurant_name"]
            + " · "
            + o["status"].replace("_", " ").title()
            + (
                " · This demo simulates delivery. No physical shipment was sent."
                if "delivered" in t or "received" in t or "arrived" in t
                else ""
            ),
            order=o,
        )
    if (
        re.search(r"\b(usual|repeat|reorder|same as last time|order again)\b", t)
        and "less" not in t
    ):
        history = [o for o in orders(uid) if o.status != "CANCELLED"]
        if not history:
            return reply(
                "clarify", "I don’t have a past order yet. What should we try first?"
            )
        if cart["items"]:
            state["follow"] = "review order"
            return reply(
                "clarify",
                "Your cart already has items. Would you like to review them first?",
            )
        old = (await call("track_order", order_id=history[0].order_id))["cart"]
        if len(old["items"]) != 1:
            return reply(
                "clarify", "Which item from " + summary(old) + " would you like again?"
            )
        d = old["items"][0]
        _, requested_limit, _ = interpret(t)
        return await preview(
            await call(
                "add_to_cart",
                dish_id=d["id"],
                quantity=d["quantity"],
                max_total=requested_limit,
                expected_revision=cart["revision"],
            )
        )
    change = match(
        r"(?:make (?:it|that)|change (?:it )?to|set (?:it )?to|quantity|isko)\s+"
        + num
        + r"\b",
        t,
    )
    cleaned, blocked = browsing.exclusions(t, foods)
    swapping = bool(
        re.search(r"\b(swap|replace)\b", t)
        or (
            cart["items"]
            and not page
            and re.fullmatch(r"(?:make it )?(?:less spicy|milder|kam teekha)", t)
        )
    )
    removing = bool(re.match(r"(?:remove|delete|clear|empty)\b", t))
    target = None
    if (
        not swapping
        and not removing
        and multiple_dishes(restrictions.parse(cleaned)[0])
    ):
        return reply(
            "clarify", "Let’s add one dish at a time. Which dish should I add first?"
        )
    if change or removing or swapping:
        candidates = [
            i
            for i in cart["items"]
            if i["name"].lower().split(" (")[0] in t
            or any(w in t.split() for w in i["name"].lower().split() if len(w) > 3)
        ]
        if (
            removing
            and t in ("clear cart", "empty cart", "clear my cart", "empty my cart")
            and len(cart["items"]) > 1
        ):
            return reply(
                "clarify",
                "Use Clear cart in the cart panel to remove all items together.",
            )
        if (
            removing
            and not candidates
            and not re.fullmatch(
                r"(remove|delete|clear|empty)( (my |the )?(cart|it|that|everything|all))?",
                t,
            )
        ):
            return reply(
                "clarify", "I couldn’t match that item. Which dish should I remove?"
            )
        if swapping and re.search(r"\b(?:for|with)\b", t) and not candidates:
            source = re.split(r"\b(?:for|with)\b", t, maxsplit=1)[0]
            if FOOD.search(source):
                return reply("clarify", "Which item in your cart should I replace?")
        if len(cart["items"]) == 1:
            target = cart["items"][0]
        elif len(candidates) == 1:
            target = candidates[0]
        if not target:
            return reply(
                "clarify",
                "Which dish would you like to change?"
                if cart["items"]
                else "Which dish should I start with?",
            )
        if change or removing:
            cap = min(
                v
                for v in (state.get("limit"), interpret(t)[1], p.budget)
                if v is not None
            )
            updated = await call(
                "add_to_cart",
                dish_id=target["id"],
                quantity=0 if removing else quantity(change),
                mode="set",
                expected_revision=cart["revision"],
                max_total=None if removing else cap,
            )
            if updated["items"]:
                if change:
                    state["limit"] = cap
                return await preview(updated)
            reset_context(state)
            return reply("cleared", "Your cart is empty.")
    request = re.split(r"\b(?:for|with)\b", t, maxsplit=1)[-1] if swapping else t
    restaurants, query = kitchens(request if swapping else cleaned, p.city)
    f, limit, qty = interpret(query)
    if re.search(
        r"\b(?:order|add|get|send|bring|want|me)\s+(?:-\d+|\d+\.\d+|twenty[- ](?:one|two|three|four|five|six|seven|eight|nine)|thirty|forty|fifty|sixty|hundred|dozen)\b",
        query,
    ):
        return reply(
            "clarify",
            "How many portions would you like? Please use a whole number from 1 to 50.",
        )
    if len(restaurants) > 1:
        found = await call(
            "search_restaurants", **f, max_price=min(p.budget, limit or p.budget)
        )
        valid = {r["id"] for r in found["restaurants"]}
        restaurants = [r for r in restaurants if r["id"] in valid]
        if not restaurants:
            return reply(
                "refused",
                "No matching branch has that item within your preferences. Try another kitchen.",
            )
    if len(restaurants) > 1:
        state["branches"] = (restaurants, t)
        return reply(
            "clarify",
            "Which restaurant do you mean, "
            + " or ".join(r["name"] for r in restaurants)
            + "?",
        )
    if restaurants:
        r = restaurants[0]
        if r["city"] != p.city or not r["is_open"]:
            return reply(
                "refused",
                f"{r['name']} isn’t open for delivery in {p.city}. No items added.",
            )
        f["restaurant_id"] = r["id"]
    if (
        "from " in t
        and not restaurants
        and not re.search(
            r"from [\w ']+ \d+|apart from|from my|from the|from here|from last", t
        )
    ):
        return reply(
            "clarify",
            f"Which restaurant in {p.city} should I search? Please include its name or number.",
        )
    if (
        new_bans
        and not any(v for k, v in f.items() if k != "exclude_allergens")
        and not swapping
        and not browsing.wants_choices(t, blocked, False)
        and not re.search(
            r"breakfast|lunch|dinner|hungry|snack|anything|something|order food", t
        )
    ):
        return reply(
            "clarify",
            "I’ll avoid "
            + ", ".join(sorted(state["avoid"])).replace("_", " ")
            + " in this chat. Save allergies in your profile for all orders. What would you like?",
        )
    if "light bite" in t:
        f["cuisine"] = "Healthy"
    if t in {
        "more",
        "next",
        "first page",
        "again",
        "show again",
        "back to first page",
    } and not state.get("browse"):
        t = "browse all"
    if (
        not swapping
        and not any(f.values())
        and limit is None
        and not browsing.wants_choices(t, blocked, False)
        and not re.search(
            r"\b(?:breakfast|lunch|dinner|hungry|bhook|snack|surprise|again|first page|add|order|remove|replace|never|cancel|allergic|allergy|without|avoid)\b",
            t,
        )
    ):
        route = await language.route(t, state)
        if route in {"order history", "track my order"}:
            return await plan(uid, route, call, state)
        if route:
            t = "show " + route
            f, limit, qty = interpret(route)
    if (
        "from " in t
        and not f.get("restaurant_id")
        and re.search(r"from [\w ']+ \d+", t)
    ):
        state["follow"] = "browse all"
        name = match(r"from ([\w ']+ \d+)", t)
        await call("search_restaurants", query=name)
        return reply(
            "clarify",
            f"I couldn’t find {name.title()} in {p.city}. Should I look for another restaurant?",
        )
    # Do not constrain browsing to the restaurant already in the cart.
    context = bool(state.get("browse")) and (
        any(v for v in f.values())
        or limit is not None
        or t in ("show again", "first page", "back to first page", "again")
    )
    browsing_filter = (
        (bool(cart["items"]) and (any(f.values()) or limit is not None))
        or bool(
            re.match(
                r"^(?:something |some |very |extra )?(?:spicy|mild|light|teekha|cheaper|faster)\b",
                t,
            )
        )
        or (limit is not None and not any(f.values()))
    ) and not re.search(r"\b(?:add|order|bring|send|get me|chahiye)\b", t)
    if not swapping and (
        browsing.wants_choices(t, blocked, context) or browsing_filter
    ):
        result = await browsing.browse(t, f, limit, blocked, cart, p, state, call)
        if (
            result["kind"] == "empty"
            and "cuisine" in f
            and (
                "light bite" in t
                or state.get("inference")
                or re.search(r"breakfast|lunch|snacks|dinner", t)
            )
        ):
            fallback = await browsing.browse(
                "show",
                {"max_spice": 2, "cuisine": ""},
                limit,
                blocked,
                cart,
                p,
                state,
                call,
            )
            if fallback.get("options"):
                label = f"No {f['cuisine']} matches. Here are milder alternatives. "
                fallback["intro"] = label + fallback["intro"]
                fallback["text"] = label + fallback["text"]
                return fallback
        return result

    if (
        not swapping
        and not any(
            v is not None and v != [] for k, v in f.items() if k != "exclude_allergens"
        )
        and limit is None
        and not re.search(
            r"breakfast|lunch|dinner|surprise|recommend|hungry|bhook|anything|snack", t
        )
    ):
        return reply(
            "clarify",
            "I’m not sure which dish you mean. Could you give me a dish name, cuisine or budget?",
        )
    if not cart["items"]:
        reset_context(state)
    if cart["items"]:
        if state.get("limit") is not None:
            limit = min(limit, state["limit"]) if limit is not None else state["limit"]
        for key in ("diet", "exclude_allergens", "max_eta_minutes"):
            if key in state.get("filters", {}):
                old = state["filters"][key]
                if key == "exclude_allergens":
                    f[key] = sorted(set(old + f[key]))
                elif key not in f:
                    f[key] = old
    if swapping:
        if not any(
            f.get(k) for k in ("query", "cuisine", "min_spice", "max_spice")
        ) and not re.search("less spicy|milder|kam teekha", t):
            return reply("clarify", "What dish should I swap it for?")
        qty = target["quantity"]
        if re.search("less spicy|milder|kam teekha", t):
            if target["spice_level"] == 0:
                return reply(
                    "clarify",
                    "This is already at the lowest spice level. Try a different dish?",
                )
            f["max_spice"] = target["spice_level"] - 1
            f.pop("min_spice", None)
            if request == t:
                f.pop("query", None)
    if (
        re.search(r"\b(breakfast|lunch|dinner|hungry|bhook|snack|surprise)\b", t)
        and not f.get("query")
        and not f.get("cuisine")
    ):
        hour = datetime.now(timezone(timedelta(hours=5, minutes=30))).hour
        if "breakfast" in t or ("surprise" in t and hour < 11):
            f["cuisine"] = "South Indian"
        elif "snack" in t:
            f["cuisine"] = "Street Food"
        elif "light" in t:
            f["cuisine"] = "Healthy"
    if not 1 <= qty <= 50:
        return reply("clarify", "How many portions would you like, from 1 to 50?")
    if cart["items"] and (not swapping or len(cart["items"]) > 1):
        if f.get("restaurant_id", cart["restaurant_id"]) != cart["restaurant_id"]:
            return reply(
                "clarify",
                "Your cart is from a different kitchen. Would you like to clear it first?",
            )
        f["restaurant_id"] = cart["restaurant_id"]
    remaining = cart["total"] - (
        target["price"] * target["quantity"] if swapping else 0
    )
    cap = min(p.budget, limit if limit is not None else p.budget)
    f["max_price"] = min(f.get("max_price", cap), max(0, (cap - remaining) // qty))

    async def find():
        rows = (await call("search_restaurants", **f, match_limit=25))["restaurants"]
        choices = [
            d
            for r in rows
            for d in r["matches"]
            if (not target or d["id"] != target["id"])
            and (not f.get("query") or f["query"] in d["name"].casefold())
        ]
        if not choices:
            return None
        if (
            not any((f.get("query"), f.get("cuisine"), f.get("restaurant_id")))
            and "dessert" not in t
        ):
            choices = [
                d
                for d in choices
                if RESTAURANTS[d["restaurant_id"]]["cuisine"] != "Desserts"
            ] or choices
        if "cheap" in t or "sasta" in t:
            return min(choices, key=lambda d: d["price"])
        if "fast" in t or "quick" in t:
            return min(choices, key=lambda d: d["eta_minutes"])
        return max(choices, key=lambda d: (d["rating"], -d["eta_minutes"], -d["price"]))

    d = await find()
    if not d and f.get("cuisine") == "Healthy" and "light" in t:
        f.pop("cuisine")
        d = await find()
    if not d:
        if cart["items"] and f.get("query") and not swapping and not restaurants:
            state["follow"] = "show " + query
            return reply(
                "refused",
                f"{cart['restaurant_name']} has no matching {f['query']} within your remaining budget. Would you like to see options from other kitchens?",
            )
        state["follow"] = "show alternatives"
        state["browse"] = dict(
            profile=p.model_dump(),
            filters={
                k: v
                for k, v in f.items()
                if k in ("diet", "exclude_allergens", "max_eta_minutes")
            },
            cap=cap,
        )
        if f.get("max_price", 0) * qty <= cap and qty > 1:
            rows = (await call("search_restaurants", **{**f, "max_price": None}))[
                "restaurants"
            ]
            if rows:
                state["follow"] = "show " + query
                total = min(x["min_price"] for x in rows) * qty + remaining
                return reply(
                    "clarify",
                    f"That starts at ₹{total}, over ₹{cap}. Would you like fewer portions?",
                )
        if f.get("query"):
            candidates = [x for x in DISHES.values() if f["query"] in x["name"].lower()]
            banned = set(p.allergens + f["exclude_allergens"])
            if candidates and all(
                banned.intersection(x["allergens"]) for x in candidates
            ):
                blocked = ", ".join(
                    sorted(
                        banned.intersection(
                            set().union(*(x["allergens"] for x in candidates))
                        )
                    )
                )
                return reply(
                    "refused",
                    f"I left {f['query']} out because the menu lists {blocked}. Would you like a different dish?",
                )
        alert = " I’d ask again above ₹2,000." if qty >= 5 else ""
        if f.get("query") and not any(
            f["query"] in x["name"].lower()
            and RESTAURANTS[x["restaurant_id"]]["city"] == p.city
            and RESTAURANTS[x["restaurant_id"]]["is_open"]
            for x in DISHES.values()
        ):
            return reply(
                "refused",
                f"No open restaurant in {p.city} serves {f['query']}.{alert} Should I look for another option within ₹{cap}?",
            )
        return reply(
            "refused",
            f"I couldn’t find a match in {p.city} within ₹{cap} that meets your food and delivery preferences.{alert} Nothing was added. Would you like another option?",
        )
    menu = await call("get_menu", restaurant_id=d["restaurant_id"])
    if not any(x["id"] == d["id"] for x in menu["dishes"]):
        raise ValueError("The menu has changed.")
    edit = dict(
        dish_id=d["id"],
        quantity=qty,
        mode="replace" if swapping else "add",
        replace_dish_id=target["id"] if swapping else None,
        expected_revision=cart["revision"],
        max_total=cap,
    )
    added = await call("add_to_cart", **edit)
    state.update(filters=f, limit=limit)
    state["browse"] = dict(
        profile=p.model_dump(),
        filters={k: v for k, v in f.items() if k not in ("restaurant_id", "max_price")},
        cap=cap,
        seen={d["id"]},
        sort="rating",
        blocked=set(),
    )
    return await preview(added)


async def respond(uid, token, text, emit):
    async with locks[uid]:
        key = digest(token)
        now = time.monotonic()
        for k in [k for k, v in memory.items() if now - v.get("timestamp", 0) > 900]:
            del memory[k]
        state = memory.setdefault(key, {})
        state["timestamp"] = now
        state.pop("inference", None)
        t = text.strip().lower().rstrip("!.? ")
        async with httpx.AsyncClient(
            headers={"Authorization": "Bearer " + token}, trust_env=False
        ) as http:
            async with streamable_http_client(URL, http_client=http) as (
                read,
                write,
                _,
            ):
                async with ClientSession(read, write) as session:
                    await session.initialize()

                    async def call(name, **args):
                        # Apply session constraints to every route, including
                        # numbered choices, alternative searches and reorders.
                        if name == "search_restaurants":
                            args["exclude_allergens"] = sorted(
                                set(args.get("exclude_allergens", []))
                                | state.get("avoid", set())
                            )
                            if state.get("diet"):
                                rank = ["jain", "veg", "eggetarian", "nonveg"]
                                args["diet"] = min(
                                    args.get("diet", "nonveg"),
                                    state["diet"],
                                    key=rank.index,
                                )
                        if name == "add_to_cart" and args.get("quantity", 1):
                            for dish_id in [
                                args["dish_id"],
                                *args.get("additional_ids", []),
                            ]:
                                check_chat_dish(DISHES[dish_id], state)
                        emit(
                            "tool",
                            {
                                "name": name,
                                "args": {
                                    k: v
                                    for k, v in args.items()
                                    if k != "confirmation_id" and v is not None
                                },
                            },
                        )
                        r = await session.call_tool(name, args)
                        if r.isError:
                            raise ValueError(r.content[0].text.split(": ", 1)[-1])
                        return r.structuredContent

                    try:
                        result = await plan(uid, t, call, state)
                        if state.get("inference"):
                            result["inference"] = state.pop("inference")
                        state["conversation"] = (
                            state.get("conversation", []) + [(t, result["text"])]
                        )[-2:]
                        return result
                    except ValueError as err:
                        return reply("refused", str(err))
