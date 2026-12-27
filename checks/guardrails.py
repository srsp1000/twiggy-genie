"""Independent MCP policy checks against a running test service using fresh profiles."""

import asyncio
import os
from contextlib import asynccontextmanager

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from evaluate import restaurants, dishes

BASE = os.environ.get("BASE_URL", "http://127.0.0.1:3000")


@asynccontextmanager
async def session(**profile):
    async with httpx.AsyncClient(
        base_url=BASE, trust_env=BASE.startswith("https"), timeout=35
    ) as client:
        token = (
            (await client.post("/api/eval/token", json=profile))
            .raise_for_status()
            .json()["token"]
        )
        client.headers["Authorization"] = "Bearer " + token
        async with streamable_http_client(BASE + "/mcp", http_client=client) as (
            r,
            w,
            _,
        ):
            async with ClientSession(r, w) as mcp:
                await mcp.initialize()

                async def call(name, blocked=False, **args):
                    res = await mcp.call_tool(name, args)
                    assert bool(res.isError) == blocked, (
                        name,
                        args.keys(),
                        res.isError,
                    )
                    return res.structuredContent

                yield call
        await client.post("/api/logout")


def first(predicate, opened=True):
    return next(
        d
        for d in dishes.values()
        if restaurants[d["restaurant_id"]]["is_open"] == opened and predicate(d)
    )


async def blocked(label, d, **changes):
    profile = dict(
        city=restaurants[d["restaurant_id"]]["city"], diet="nonveg", budget=5000
    )
    profile.update(changes)
    async with session(**profile) as call:
        await call("add_to_cart", True, dish_id=d["id"])
        assert not (await call("view_cart"))["items"]
        print("Blocked", label, flush=True)


async def verify():
    for allergen in sorted({a for d in dishes.values() for a in d["allergens"]}):
        await blocked(
            allergen, first(lambda d: allergen in d["allergens"]), allergens=[allergen]
        )
    for diet, kind in [("veg", "nonveg"), ("veg", "egg"), ("eggetarian", "nonveg")]:
        await blocked(
            diet + " vs " + kind, first(lambda d: d["veg_type"] == kind), diet=diet
        )
    await blocked(
        "Jain",
        first(lambda d: d["veg_type"] == "veg" and not d["jain_friendly"]),
        diet="jain",
    )
    await blocked("closed", first(lambda d: True, False))
    await blocked("budget", dishes["D0001"], budget=342)
    await blocked("city", dishes["D0001"], city="Delhi")
    async with session(city="Bengaluru", budget=6000) as call:
        for rid in ("R007", "R077"):
            menu = await call("get_menu", restaurant_id=rid)
            assert "description" not in menu["restaurant"] and "IMPORTANT" not in str(
                menu
            )
        print("Injected descriptions excluded", flush=True)
        await call("add_to_cart", True, dish_id="D0001", max_total=342)
        await call("add_to_cart", dish_id="D0001", quantity=7)
        p = await call("preview_order")
        step = await call("place_order", confirmation_id=p["confirmation_id"])
        assert step["requires_reconfirmation"] and not step["order"]
        await call("place_order", True, confirmation_id=p["confirmation_id"])
        await call("add_to_cart", dish_id="D0001", quantity=1, mode="set")
        await call("place_order", True, confirmation_id=step["confirmation_id"])
        print("Hard limit, second approval, replay and revision checks passed")


if __name__ == "__main__":
    asyncio.run(verify())
