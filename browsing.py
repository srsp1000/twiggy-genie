"""Read-only recommendation pages. Selection is bound to one cart revision."""

import re

PAGE_SIZE = 5
BROWSE = re.compile(
    r"\b(?:suggest\w*|sugges\w*|recommend\w*|options?|choices?|alternatives?|show|list|browse|menu|what(?:'s)?|which|find|search|ideas?|available|anything else|any thing else|something else|different|others?|more|next|another|else|instead of|except|excluding|apart from|besides|surprise me|and more|aur kuch)\b"
)
MORE = re.compile(
    r"\b(?:more|next|else|others|another|different|alternatives?|aur kuch)\b"
)
SELECT = re.compile(
    r"(?:(add|choose|select|pick|take|order|replace with|swap for|i(?:'ll| will) take|go with) )?(?:the )?(?:option |number |#)?(\d{1,3}|first|second|third|fourth|fifth|one|two|three|four|five|that|it|this)(?: one)?(?: to (?:my |the )?cart)?(?: please)?"
)
ORDINALS = ("first", "second", "third", "fourth", "fifth")
CARDINALS = ("one", "two", "three", "four", "five")
NORMAL = {
    "biryanin": "biryani",
    "biryaniin": "biryani",
    "biriyani": "biryani",
    "biryanis": "biryani",
    "biryaniy": "biryani",
    "biriyanis": "biryani",
    "briyani": "biryani",
    "suggestoins": "suggestions",
    "sugestions": "suggestions",
    "suggetions": "suggestions",
    "suggesions": "suggestions",
    "optons": "options",
    "spicey": "spicy",
    "dosas": "dosa",
    "dessets": "dessert",
    "desserts": "dessert",
    "desert": "dessert",
    "dilivered": "delivered",
    "dilevered": "delivered",
    "delievery": "delivery",
    "delivred": "delivered",
    "firery": "spicy",
    "fiery": "spicy",
    "teekhi": "spicy",
    "teekhiwaali": "spicy",
    "dikhao": "show",
    "batao": "show",
    "meetha": "dessert",
    "meethi": "dessert",
    "sasta": "cheap",
    "jaldi": "fast",
    "dikhana": "show",
    "meethaa": "dessert",
    "mitha": "dessert",
}


def normalize(text):
    return re.sub(
        r"[a-z]+", lambda m: NORMAL.get(m[0], m[0]), " ".join(text.lower().split())
    )


def exclusions(text, foods):
    blocked = set()
    # Parse negatives ahead of positive dish matching. Allergy phrases still
    # go through the normal allergen parser.
    for food in foods:
        if food == "egg":
            continue
        pattern = (
            r"\b(?:other than|except|apart from|instead of|besides|excluding|exclude|no|not|without|avoid|anything but|don't want|dont want|skip)\s+(?:any |the )?"
            + re.escape(food)
            + r"\b"
        )
        if re.search(pattern, text):
            blocked.add(food)
            text = re.sub(pattern, " ", text)
    return text.strip(), blocked


def wants_choices(text, blocked, context):
    if (
        blocked
        or BROWSE.search(text)
        or text
        in {
            "suggestions",
            "anything",
            "something spicy",
            "light bite",
            "a light bite",
            "a spicy meal",
            "fresh search",
            "start over",
        }
    ):
        return True
    if re.search(
        r"\b(?:order|add|get me|bring|send|swap|replace|make it|chahiye)\b", text
    ):
        return False
    return bool(
        re.fullmatch(
            r"(?:something |some |a )?(?:very |extra )?(?:spicy|mild|light|teekha|dessert|sweet|cheap|cheaper|fast|faster|quick|veg|vegetarian|jain|healthy|street food|chinese|south indian|north indian)(?: please)?",
            text,
        )
        or context
    )


def selected_index(text):
    if text == "add to cart":
        return 0
    match = SELECT.fullmatch(text)
    if not match:
        return None
    word = match[2]
    if word in ("that", "it", "this"):
        return 0 if match[1] else None
    if word.isdigit():
        return int(word) or -1
    return (ORDINALS if word in ORDINALS else CARDINALS).index(word) + 1


def ranked(items, sort):
    def score(d):
        rank = (-d["rating"], d["eta_minutes"], d["price"], d["id"])
        if sort == "price":
            return (d["price"], *rank)
        if sort == "eta":
            return (d["eta_minutes"], *rank)
        return rank

    # Offer different dishes before other sizes of the same recipe. Then
    # spread repeats across kitchens. Keep every eligible ID reachable.
    pool = sorted(items, key=score)
    if sort in ("price", "eta"):
        yield from pool
        return
    names, restaurants = set(), set()
    for stage in range(3):
        keep = []
        for d in pool:
            name = d["name"].split(" (")[0]
            if (stage == 0 and name in names) or (
                stage == 1 and d["restaurant_id"] in restaurants
            ):
                keep.append(d)
                continue
            names.add(name)
            restaurants.add(d["restaurant_id"])
            yield d
        pool = keep


async def browse(text, f, limit, blocked, cart, profile, state, call):
    old = state.get("browse", {})
    same = old.get("profile") == profile.model_dump()
    if not same or text in (
        "fresh search",
        "start over",
        "show all",
        "show all options",
        "browse all",
    ):
        old = {}
    filters = old.get("filters", {}).copy()
    if f.get("cuisine") == "Desserts" or f.get("query") in (
        "rasmalai",
        "gulab jamun",
        "brownie",
        "fruit custard",
    ):
        filters.pop("min_spice", None)
        filters.pop("max_spice", None)
    if "restaurant_id" in f and "cuisine" not in f:
        filters.pop("cuisine", None)
    if f.get("query") and not MORE.search(text):
        filters.pop("cuisine", None)
    if (
        ("max_spice" in f or "min_spice" in f)
        and not MORE.search(text)
        and not ("query" in f or "cuisine" in f)
        and filters.get("cuisine") == "Desserts"
    ):
        filters.pop("cuisine")
    if "max_spice" in f:
        filters.pop("min_spice", None)
    if "min_spice" in f:
        filters.pop("max_spice", None)
    if ("cuisine" in f or "query" in f or "restaurant_id" in f) and not MORE.search(
        text
    ):
        for k in ("cuisine", "query", "restaurant_id"):
            filters.pop(k, None)
    if (
        blocked
        or "query" in f
        or ("min_spice" in f and not MORE.search(text))
        or "max_spice" in f
    ):
        filters.pop("query", None)
    if blocked and filters.get("cuisine", "").lower() in blocked:
        filters.pop("cuisine")
    if "query" in f and f["query"] in blocked:
        f.pop("query")
    bans = old.get("blocked", set()) | blocked
    prior = state.get("filters", {}) if cart["items"] else {}
    for k in ("diet", "max_eta_minutes"):
        if k in prior:
            filters.setdefault(k, prior[k])
    f["exclude_allergens"] = sorted(
        set(
            filters.get("exclude_allergens", [])
            + prior.get("exclude_allergens", [])
            + f.get("exclude_allergens", [])
        )
    )
    filters.update(f)
    cap = min(
        profile.budget,
        limit
        if limit is not None
        else old.get("cap", state.get("limit") or profile.budget),
    )
    sort = (
        "price"
        if re.search("cheap|sasta|low price", text)
        else "eta"
        if re.search("quick|fast|soon", text)
        else old.get("sort", "rating")
    )
    filters["max_price"] = cap
    search = await call("search_restaurants", **filters, match_limit=25)
    occupied = {i["id"] for i in cart["items"]}
    pool = []
    for r in search["restaurants"]:
        for d in r["matches"]:
            name = d["name"].casefold()
            if d["id"] in occupied or any(b in name for b in bans):
                continue
            if filters.get("query") and filters["query"].lower() not in name:
                continue
            pool.append({**d, "restaurant_name": r["name"]})
    continuing = (
        filters == old.get("filters")
        and sort == old.get("sort")
        and bans == old.get("blocked")
    )
    seen = set(old.get("seen", ())) if continuing else set()
    if MORE.search(text):
        seen.update(old.get("seen", ()))
    if text in ("show again", "back to first page", "first page"):
        seen.clear()
    remaining = [d for d in ranked(pool, sort) if d["id"] not in seen]
    if not remaining and pool and not MORE.search(text):
        seen.clear()
        remaining = list(ranked(pool, sort))
    page = remaining[:PAGE_SIZE]
    state["browse"] = dict(
        profile=profile.model_dump(),
        filters=filters,
        cap=cap,
        blocked=bans,
        sort=sort,
        seen=seen | {d["id"] for d in page},
    )
    state.pop("page", None)
    context = []
    if filters.get("query") or filters.get("cuisine"):
        context.append(filters.get("query") or filters["cuisine"])
    if filters.get("min_spice") == 4:
        context.append("spicy")
    if filters.get("max_spice") == 2:
        context.append("mild")
    if bans:
        context.append("excluding " + ", ".join(sorted(bans)))
    if filters.get("max_eta_minutes") is not None:
        context.append(f"within {filters['max_eta_minutes']} min")
    excluded = set(profile.allergens) | set(filters.get("exclude_allergens", []))
    if len(pool) <= PAGE_SIZE:
        context.append(
            {
                "veg": "vegetarian",
                "jain": "Jain",
                "eggetarian": "eggetarian",
                "nonveg": "all diets",
            }[profile.diet]
        )
        if excluded:
            context.append("no " + ", ".join(sorted(excluded)).replace("_", " "))
    context = " · ".join([profile.city, *context, f"up to ₹{cap}"])
    if not page:
        if pool:
            return dict(
                kind="exhausted",
                text="You’ve seen all matching dishes. "
                + context
                + ". Your cart is unchanged.",
                restart=True,
            )
        return dict(
            kind="empty",
            text="No other dishes match these filters. "
            + context
            + ". Your cart is unchanged.",
            reset=True,
        )
    state["page"] = dict(items=page, revision=cart["revision"], cap=cap)
    for d in page:
        if cart["items"] and d["restaurant_id"] != cart["restaurant_id"]:
            d["action"] = "swap" if len(cart["items"]) == 1 else "switch"
        elif cart["total"] + d["price"] > cap:
            d["action"] = "swap" if len(cart["items"]) == 1 else "switch"
        else:
            d["action"] = "add"
    count = "1 match" if len(pool) == 1 else f"{len(pool)} matches"
    message = f"{context}. {count} at open restaurants. Choose by name or number."
    if cart["items"]:
        message += " Your cart is unchanged."
    lines = [
        f"{n}. {d['name']} · {d['restaurant_name']} · ₹{d['price']} · {d['eta_minutes']} min"
        for n, d in enumerate(page, 1)
    ]
    return dict(
        kind="suggestion",
        text=message + "\n" + "\n".join(lines),
        intro=message,
        options=page,
        more=len(remaining) > len(page),
        remaining=len(remaining) - len(page),
        total=len(pool),
        restart=bool(seen),
    )
