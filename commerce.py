"""Commerce operations. Every entry point uses these same checks."""

import math
import os
import secrets
import time
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from store import (
    DISHES,
    MENUS,
    RESTAURANTS,
    Allergen,
    Diet,
    changed,
    connect,
    digest,
    distance,
    normalize_allergens,
    user,
)


class Dish(BaseModel):
    id: str
    name: str
    restaurant_id: str
    price: int
    rating: float
    veg_type: Literal["veg", "egg", "nonveg"]
    jain_friendly: bool
    spice_level: int
    allergens: list[Allergen]
    prep_minutes: int
    eta_minutes: int


class Restaurant(BaseModel):
    id: str
    name: str
    city: str
    cuisine: str
    rating: float
    is_open: bool
    open_hours: str
    price_band: int
    distance_km: float
    travel_minutes: int
    eta_minutes: int | None
    min_price: int | None
    matches: list[Dish]


class SearchResult(BaseModel):
    restaurants: list[Restaurant]


class Menu(BaseModel):
    restaurant: Restaurant
    dishes: list[Dish]


class Filters(BaseModel, extra="forbid"):
    query: str = Field("", max_length=100, description="Dish or restaurant name")
    cuisine: str = ""
    city: str = ""
    veg: bool = False
    diet: Diet | None = None
    exclude_allergens: list[Allergen] = []
    max_price: int | None = Field(None, ge=0, description="Per dish in INR")
    min_rating: float = Field(0, ge=0, le=5, description="Restaurant rating")
    max_eta_minutes: int | None = Field(None, ge=0)
    min_spice: int = Field(0, ge=0, le=5)
    max_spice: int = Field(5, ge=0, le=5)
    match_limit: int = Field(3, ge=1, le=25)
    open_only: bool = True
    restaurant_id: str | None = None
    _norm = field_validator("exclude_allergens", mode="before")(normalize_allergens)


class Line(Dish):
    quantity: int


class Cart(BaseModel):
    items: list[Line]
    total: int
    budget: int
    over_budget: bool
    requires_extra_confirmation: bool
    restaurant_id: str | None
    restaurant_name: str | None
    eta_minutes: int
    revision: int


class Preview(BaseModel):
    cart: Cart
    confirmation_id: str
    expires_at: float
    message: str


class Order(BaseModel):
    order_id: str
    cart: Cart
    created_at: float
    status: Literal[
        "PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED", "CANCELLED"
    ]


class Placement(BaseModel):
    order: Order | None = None
    confirmation_id: str | None = None
    requires_reconfirmation: bool = False
    message: str


def allowed(d, diet):
    return (
        diet in (None, "nonveg")
        or (diet == "eggetarian" and d["veg_type"] != "nonveg")
        or (d["veg_type"] == "veg" and (diet != "jain" or d["jain_friendly"]))
    )


def check(d, p):
    if not allowed(d, p.diet):
        raise ValueError("This dish conflicts with your diet.")
    if set(p.allergens).intersection(d["allergens"]):
        raise ValueError("This dish contains a blocked allergen.")
    r = RESTAURANTS[d["restaurant_id"]]
    if p.city != r["city"]:
        raise ValueError("Restaurant outside your city.")
    if not r["is_open"]:
        raise ValueError("Restaurant closed.")


def travel(r, p):
    km = distance(p.point(), (r["lat"], r["lng"]))
    return round(km, 2), math.ceil(km * 60 / 25)


def menu_for(r, p, f):
    km, minutes = travel(r, p)
    q = f.query.strip().casefold()
    if q in r["name"].casefold() or q == r["cuisine"].casefold():
        q = ""
    items = []
    for d in MENUS[r["id"]]:
        eta = d["prep_minutes"] + minutes
        if (
            q not in d["name"].casefold()
            or not allowed(d, p.diet)
            or not allowed(d, f.diet)
            or (f.veg and d["veg_type"] != "veg")
            or set(d["allergens"]).intersection(p.allergens + f.exclude_allergens)
            or (f.max_price is not None and d["price"] > f.max_price)
            or (f.max_eta_minutes is not None and eta > f.max_eta_minutes)
            or not f.min_spice <= d["spice_level"] <= f.max_spice
        ):
            continue
        items.append(Dish(**d, eta_minutes=eta))
    items.sort(key=lambda i: (-i.rating, i.eta_minutes, i.price))
    return Menu(
        restaurant=Restaurant(
            **r,
            distance_km=km,
            travel_minutes=minutes,
            eta_minutes=min((i.eta_minutes for i in items), default=None),
            min_price=min((i.price for i in items), default=None),
            matches=items[: f.match_limit],
        ),
        dishes=items,
    )


def search(uid, f: Filters) -> SearchResult:
    with connect() as db:
        p = user(db, uid)
    results = []
    for r in RESTAURANTS.values():
        if (
            p.city != r["city"]
            or (f.city and f.city.casefold() != p.city.casefold())
            or (f.restaurant_id and f.restaurant_id != r["id"])
            or (f.open_only and not r["is_open"])
            or r["rating"] < f.min_rating
            or f.cuisine.casefold() not in r["cuisine"].casefold()
        ):
            continue
        m = menu_for(r, p, f)
        if m.dishes:
            results.append(m.restaurant)
    return SearchResult(
        restaurants=sorted(results, key=lambda r: (-r.rating, r.eta_minutes))
    )


def menu(uid, restaurant_id: str) -> Menu:
    with connect() as db:
        p = user(db, uid)
    if restaurant_id not in RESTAURANTS:
        raise ValueError("Unknown restaurant")
    return menu_for(RESTAURANTS[restaurant_id], p, Filters())


def read_cart(db, uid):
    p = user(db, uid)
    items = []
    r = {}
    for row in db.execute("SELECT * FROM cart WHERE uid=? ORDER BY rowid", (uid,)):
        d = DISHES[row["dish"]]
        check(d, p)
        r = RESTAURANTS[d["restaurant_id"]]
        items.append(
            Line(
                **d,
                quantity=row["qty"],
                eta_minutes=d["prep_minutes"] + travel(r, p)[1],
            )
        )
    total = sum(i.price * i.quantity for i in items)
    return Cart(
        items=items,
        total=total,
        budget=p.budget,
        over_budget=total > p.budget,
        requires_extra_confirmation=total > min(p.budget, 2000),
        restaurant_id=r.get("id"),
        restaurant_name=r.get("name"),
        eta_minutes=max((i.eta_minutes for i in items), default=0),
        revision=db.execute("SELECT revision FROM users WHERE id=?", (uid,)).fetchone()[
            0
        ],
    )


def view(uid) -> Cart:
    with connect() as db:
        return read_cart(db, uid)


class Edit(BaseModel, extra="forbid"):
    dish_id: str
    quantity: int = Field(1, ge=0, le=50, strict=True)
    mode: Literal["add", "set", "replace"] = "add"
    replace_dish_id: str | None = None
    expected_revision: int | None = None
    max_total: int | None = Field(
        None, ge=0, description="Optional hard spending limit"
    )
    allow_over_budget: bool = False
    additional_ids: list[str] = Field(default_factory=list, max_length=4)


def add_one(db, uid, dish_id):
    """Append one portion in the caller's transaction, including shared carts."""
    d = DISHES.get(dish_id)
    if not d:
        raise ValueError("Unknown dish")
    check(d, user(db, uid))
    current = read_cart(db, uid)
    if current.items and current.restaurant_id != d["restaurant_id"]:
        raise ValueError("Choose dishes from one restaurant.")
    if any(i.id == dish_id and i.quantity >= 50 for i in current.items):
        raise ValueError("Maximum 50 per dish.")
    db.execute(
        "INSERT INTO cart VALUES(?,?,1) ON CONFLICT(uid,dish) DO UPDATE SET qty=qty+1",
        (uid, dish_id),
    )


def edit(uid, e: Edit) -> Cart:
    with connect(True) as db:
        before = read_cart(db, uid)
        if e.expected_revision is not None and before.revision != e.expected_revision:
            raise ValueError("Cart changed. Please review it again.")
        if e.additional_ids:
            if e.mode != "add" or e.quantity != 1:
                raise ValueError("Choose single portions for a group of options.")
            if len(set([e.dish_id, *e.additional_ids])) != len(e.additional_ids) + 1:
                raise ValueError("Select each dish once.")
            for dish_id in e.additional_ids:
                add_one(db, uid, dish_id)
        d = DISHES.get(e.dish_id)
        if not d:
            raise ValueError("Unknown dish")
        check(d, user(db, uid))
        if e.mode == "replace":
            if not db.execute(
                "DELETE FROM cart WHERE uid=? AND dish=?", (uid, e.replace_dish_id)
            ).rowcount:
                raise ValueError("Select a dish to replace.")
        if e.quantity == 0:
            if e.mode != "set":
                raise ValueError("Use set with zero to remove an item.")
            db.execute("DELETE FROM cart WHERE uid=? AND dish=?", (uid, e.dish_id))
        else:
            if any(
                DISHES[x[0]]["restaurant_id"] != d["restaurant_id"]
                for x in db.execute("SELECT dish FROM cart WHERE uid=?", (uid,))
            ):
                raise ValueError(
                    "Choose dishes from one restaurant or clear the cart first."
                )
            existing = db.execute(
                "SELECT qty FROM cart WHERE uid=? AND dish=?", (uid, e.dish_id)
            ).fetchone()
            qty = e.quantity + (existing[0] if existing and e.mode != "set" else 0)
            if qty > 50:
                raise ValueError("Maximum 50 per dish.")
            db.execute(
                "INSERT OR REPLACE INTO cart VALUES(?,?,?)", (uid, e.dish_id, qty)
            )
        changed(db, uid)
        after = read_cart(db, uid)
        if e.max_total is not None and after.total > e.max_total:
            raise ValueError("That exceeds the requested total.")
        if after.over_budget and after.total > before.total and not e.allow_over_budget:
            raise ValueError(
                f"₹{after.total} exceeds your ₹{after.budget} budget. Ask before increasing it."
            )
        return after


def preview(uid, expected_revision: int | None = None) -> Preview:
    with connect(True) as db:
        cart = read_cart(db, uid)
        if not cart.items:
            raise ValueError("Your cart is empty.")
        if expected_revision is not None and cart.revision != expected_revision:
            raise ValueError("Cart changed. Review again.")
        token = secrets.token_urlsafe(32)
        expires = time.time() + 300
        db.execute(
            "INSERT OR REPLACE INTO previews VALUES(?,?,?,?,?,0)",
            (uid, digest(token), cart.revision, cart.total, expires),
        )
        message = "Show the cart and ask for explicit confirmation."
        if cart.requires_extra_confirmation:
            message += " Exceeds budget or ₹2,000. Two confirmations required."
        return Preview(
            cart=cart, confirmation_id=token, expires_at=expires, message=message
        )


def place(uid, confirmation_id: str) -> Placement:
    with connect(True) as db:
        row = db.execute("SELECT * FROM previews WHERE uid=?", (uid,)).fetchone()
        if (
            not row
            or not secrets.compare_digest(row["digest"], digest(confirmation_id))
            or row["expires"] <= time.time()
        ):
            raise ValueError("Invalid or expired confirmation. Request a new preview.")
        cart = read_cart(db, uid)
        if (
            not cart.items
            or cart.revision != row["revision"]
            or cart.total != row["total"]
        ):
            raise ValueError("Cart changed. Request a new preview.")
        if cart.requires_extra_confirmation and not row["stage"]:
            token = secrets.token_urlsafe(32)
            db.execute(
                "UPDATE previews SET stage=1,digest=? WHERE uid=?", (digest(token), uid)
            )
            return Placement(
                confirmation_id=token,
                requires_reconfirmation=True,
                message=f"₹{cart.total} exceeds your budget or ₹2,000. Ask again before using this new ID.",
            )
        oid = secrets.token_hex(8)
        now = time.time()
        snapshot = {"cart": cart.model_dump(), "delivery": user(db, uid).model_dump()}
        import json

        db.execute(
            "INSERT INTO orders(id,uid,snapshot,created) VALUES(?,?,?,?)",
            (oid, uid, json.dumps(snapshot), now),
        )
        db.execute("DELETE FROM cart WHERE uid=?", (uid,))
        changed(db, uid)
        return Placement(
            order=Order(order_id=oid, created_at=now, status="PLACED", cart=cart),
            message="Order placed.",
        )


STAGES = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]
STEP = float(os.getenv("STEP_SECONDS", "20"))


def order_of(row):
    import json

    if not row:
        raise ValueError("Order not found.")
    status = (
        "CANCELLED"
        if row["cancelled"]
        else STAGES[max(0, min(4, int((time.time() - row["created"]) / STEP)))]
    )
    return Order(
        order_id=row["id"],
        created_at=row["created"],
        status=status,
        cart=json.loads(row["snapshot"])["cart"],
    )


def orders(uid):
    with connect() as db:
        return [
            order_of(row)
            for row in db.execute(
                "SELECT * FROM orders WHERE uid=? ORDER BY created DESC LIMIT 30",
                (uid,),
            )
        ]


def track(uid, order_id: str, cancel=False) -> Order:
    with connect(cancel) as db:
        order = order_of(
            db.execute(
                "SELECT * FROM orders WHERE uid=? AND id=?", (uid, order_id)
            ).fetchone()
        )
        if cancel:
            if order.status not in STAGES[:2]:
                raise ValueError("Cancellation closes when preparation starts.")
            db.execute(
                "UPDATE orders SET cancelled=1 WHERE uid=? AND id=?", (uid, order_id)
            )
            order.status = "CANCELLED"
        return order
