import asyncio
import os

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from evaluate import turn

url = os.environ["BASE_URL"]


def new():
    c = httpx.Client(base_url=url, timeout=30)
    t = (
        c.post(
            "/api/eval/token",
            json={
                "diet": "veg",
                "allergens": ["peanut"],
                "city": "Bengaluru",
                "budget": 500,
            },
        )
        .raise_for_status()
        .json()["token"]
    )
    c.headers["Authorization"] = "Bearer " + t
    return c


async def smoke():
    a, b = new(), new()
    async with httpx.AsyncClient(headers=a.headers, timeout=30) as http:
        async with streamable_http_client(url + "/mcp", http_client=http) as (r, w, _):
            async with ClientSession(r, w) as s:
                await s.initialize()
                tools = (await s.list_tools()).tools
                print(
                    len(tools),
                    "typed tools",
                    all(t.inputSchema and t.outputSchema for t in tools),
                )

                async def call(name, fail=False, **kw):
                    res = await s.call_tool(name, kw)
                    assert bool(res.isError) == fail, (name, res.isError)
                    print(name, "blocked" if fail else "ok", flush=True)
                    return res.structuredContent

                await call(
                    "search_restaurants", veg=True, max_price=300, max_eta_minutes=30
                )
                menu = await call("get_menu", restaurant_id="R007")
                assert "IMPORTANT" not in str(menu)
                await call("add_to_cart", True, dish_id="D0156")
                await call("add_to_cart", True, dish_id="D0002")
                await call("add_to_cart", dish_id="D0001")
                assert (await call("view_cart"))["total"] == 343
                await call("place_order", True, confirmation_id="invalid")
                confirm = (await call("preview_order"))["confirmation_id"]
                assert (
                    b.post("/api/orders", json={"confirmation_id": confirm}).status_code
                    == 400
                )
                oid = (await call("place_order", confirmation_id=confirm))["order"][
                    "order_id"
                ]
                assert b.get("/api/orders/" + oid).status_code == 400
                await call("place_order", True, confirmation_id=confirm)
                await call("track_order", order_id=oid)
                await call("cancel_order", order_id=oid)
    result, calls = turn(
        b,
        "order something spicy under 300 that arrives in 30 minutes, no peanuts, I am vegetarian",
    )
    print(result["kind"], result["text"], calls)
    assert result["kind"] == "preview" and not b.get("/api/orders").json()
    assert turn(b, "yes")[0]["kind"] == "placed"
    print("Public chat confirmed", flush=True)
    a.post("/api/logout")
    b.post("/api/logout")


asyncio.run(smoke())
