"""Catalogue, user identity, and transaction boundaries."""

import hashlib
import json
import math
import os
import secrets
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

ROOT = Path(__file__).parent
DB = os.getenv("TWIGGY_DB", "twiggy.sqlite")
CENTERS = {
    "Bengaluru": (12.9716, 77.5946),
    "Mumbai": (19.076, 72.8777),
    "Delhi": (28.6139, 77.209),
    "Hyderabad": (17.385, 78.4867),
    "Chennai": (13.0827, 80.2707),
    "Pune": (18.5204, 73.8567),
}
# Whitelist restaurant fields before exposing the catalogue to any consumer.
RESTAURANTS = {
    r["id"]: {
        k: v
        for k, v in r.items()
        if k
        in (
            "id",
            "name",
            "cuisine",
            "rating",
            "city",
            "open_hours",
            "is_open",
            "price_band",
            "lat",
            "lng",
        )
    }
    for r in json.loads((ROOT / "data/restaurants.json").read_text())
}
DISHES = {d["id"]: d for d in json.loads((ROOT / "data/dishes.json").read_text())}
MENUS = {
    rid: [d for d in DISHES.values() if d["restaurant_id"] == rid]
    for rid in RESTAURANTS
}
Diet = Literal["veg", "eggetarian", "jain", "nonveg"]
Allergen = Literal["egg", "peanut", "tree_nut", "shellfish", "soy", "gluten", "dairy"]


ALLERGEN_ALIASES = {
    "eggs": "egg",
    "peanuts": "peanut",
    "tree_nuts": "tree_nut",
    "milk": "dairy",
    "lactose": "dairy",
    "wheat": "gluten",
    "soya": "soy",
    **{
        word + suffix: label
        for label, words in {
            "tree_nut": ("cashew", "almond", "walnut", "pistachio", "hazelnut"),
            "shellfish": ("prawn", "shrimp", "crab", "lobster"),
            "peanut": ("groundnut", "moongfali", "mungfali"),
        }.items()
        for word in words
        for suffix in ("", "s")
    },
}


def normalize_allergens(values):
    result = set()
    if not isinstance(values, list):
        raise ValueError("Use a list of allergens")
    for a in values:
        key = str(a).strip().lower().replace(" ", "_").replace("-", "_")
        if key in ("nuts", "nut"):
            result.update(["peanut", "tree_nut"])
        else:
            result.add(ALLERGEN_ALIASES.get(key, key))
    return sorted(result)


class Profile(BaseModel, extra="forbid"):
    city: str = "Bengaluru"
    diet: Diet = "veg"
    allergens: list[Allergen] = []
    address: str = Field(default="City centre", min_length=1, max_length=160)
    budget: int = Field(default=500, gt=0, le=100000)
    lat: float | None = Field(None, ge=-90, le=90)
    lng: float | None = Field(None, ge=-180, le=180)
    _norm = field_validator("allergens", mode="before")(normalize_allergens)

    @model_validator(mode="after")
    def valid(self):
        self.city = self.city.strip().title().replace("Bangalore", "Bengaluru")
        if self.city not in CENTERS:
            raise ValueError("Unsupported city")
        if (self.lat is None) != (self.lng is None):
            raise ValueError("Supply both coordinates")
        if self.lat is not None and distance(self.point(), CENTERS[self.city]) > 60:
            raise ValueError("Coordinates outside delivery city")
        if not self.address.strip():
            raise ValueError("Address required")
        return self

    def point(self):
        return CENTERS[self.city] if self.lat is None else (self.lat, self.lng)


def distance(a, b):
    p, q = map(math.radians, (a[0], b[0]))
    h = (
        math.sin((p - q) / 2) ** 2
        + math.cos(p) * math.cos(q) * math.sin(math.radians(a[1] - b[1]) / 2) ** 2
    )
    return 12742 * math.asin(math.sqrt(h))


@contextmanager
def connect(write=False):
    db = sqlite3.connect(DB, timeout=5)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    try:
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        yield db
        db.commit()
    finally:
        db.close()


def init():
    with connect() as db:
        db.commit()
        db.executescript("""
        PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY,email TEXT UNIQUE, password BLOB,profile TEXT NOT NULL,revision INTEGER DEFAULT 0);
        CREATE TABLE IF NOT EXISTS sessions(digest TEXT PRIMARY KEY,uid INTEGER REFERENCES users,expires REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS cart(uid INTEGER REFERENCES users,dish TEXT,qty INTEGER CHECK(qty BETWEEN 1 AND 50),PRIMARY KEY(uid,dish));
        CREATE TABLE IF NOT EXISTS invites(uid INTEGER PRIMARY KEY REFERENCES users,digest TEXT UNIQUE,restaurant TEXT,expires REAL);
        CREATE TABLE IF NOT EXISTS previews(uid INTEGER PRIMARY KEY REFERENCES users,digest TEXT,revision INTEGER,total INTEGER,expires REAL,stage INTEGER);
        CREATE TABLE IF NOT EXISTS orders(id TEXT PRIMARY KEY,uid INTEGER REFERENCES users,snapshot TEXT,created REAL,cancelled INTEGER DEFAULT 0);
        CREATE INDEX IF NOT EXISTS by_user ON orders(uid,created DESC);
        """)


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def password_hash(pwd, salt):
    return salt + hashlib.scrypt(
        pwd.encode(), salt=salt, n=2**15, r=8, p=3, maxmem=64 * 1024**2
    )


def issue(profile=None, email=None, password=None):
    if profile:
        pw = password_hash(password, secrets.token_bytes(16)) if password else None
        with connect(True) as db:
            uid = db.execute(
                "INSERT INTO users(email,password,profile) VALUES (?,?,?)",
                (email, pw, profile.model_dump_json()),
            ).lastrowid
    else:
        with connect() as db:
            row = db.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
        saved = row["password"] if row else bytes(80)
        if (
            not secrets.compare_digest(saved, password_hash(password, saved[:16]))
            or not row
        ):
            raise ValueError("Invalid login")
        uid = row["id"]
    token = secrets.token_urlsafe(32)
    with connect(True) as db:
        db.execute(
            "INSERT INTO sessions VALUES(?,?,?)",
            (digest(token), uid, time.time() + 86400),
        )
    return {"token": token}


def identify(token):
    with connect() as db:
        row = db.execute(
            "SELECT uid FROM sessions WHERE digest=? AND expires>?",
            (digest(token), time.time()),
        ).fetchone()
        return row["uid"] if row else None


def user(db, uid):
    return Profile.model_validate_json(
        db.execute("SELECT profile FROM users WHERE id=?", (uid,)).fetchone()[0]
    )


def changed(db, uid, keep_invite=False):
    if not keep_invite:
        db.execute("DELETE FROM invites WHERE uid=?", (uid,))
    db.execute("UPDATE users SET revision=revision+1 WHERE id=?", (uid,))
    db.execute("DELETE FROM previews WHERE uid=?", (uid,))
