"""One-kitchen, add-only invitations. No host token or delivery details leave the server."""

import secrets
import time

import commerce as c
from store import MENUS, RESTAURANTS, changed, connect, digest, user


def invite(uid):
    with connect(True) as db:
        cart = c.read_cart(db, uid)
        if not cart.items:
            raise ValueError("Choose your first dish before inviting friends.")
        token = secrets.token_urlsafe(32)
        db.execute(
            "INSERT OR REPLACE INTO invites VALUES (?,?,?,?)",
            (uid, digest(token), cart.restaurant_id, time.time() + 900),
        )
        return {"invite": token}


def revoke(uid):
    with connect(True) as db:
        db.execute("DELETE FROM invites WHERE uid=?", (uid,))
    return {"closed": True}


def visit(guest, token, dish_id=None, revision=None):
    with connect(dish_id is not None) as db:
        entry = db.execute(
            "SELECT * FROM invites WHERE digest=? AND expires>?",
            (digest(token), time.time()),
        ).fetchone()
        if not entry:
            raise ValueError("That invitation has expired or closed.")
        uid, rid = entry["uid"], entry["restaurant"]
        cart = c.read_cart(db, uid)
        if cart.restaurant_id != rid:
            raise ValueError("The host has changed kitchens.")
        owner = user(db, uid)
        visitor = user(db, guest)

        def eligible():
            return [
                d
                for d in MENUS[rid]
                if c.allowed(d, owner.diet)
                and c.allowed(d, visitor.diet)
                and not set(d["allergens"]).intersection(
                    owner.allergens + visitor.allergens
                )
                and d["price"] <= min(visitor.budget, cart.budget - cart.total)
            ]

        if dish_id is not None:
            if revision != cart.revision:
                raise ValueError("Someone edited the cart. Refresh the invitation.")
            if dish_id not in {d["id"] for d in eligible()}:
                raise ValueError("That item is unavailable for this invitation.")
            c.add_one(db, uid, dish_id)
            changed(db, uid, keep_invite=True)
            cart = c.read_cart(db, uid)
        return {
            "restaurant": RESTAURANTS[rid]["name"],
            "city": owner.city,
            "revision": cart.revision,
            "dishes": eligible(),
            "total": cart.total,
        }
