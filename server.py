"""FastAPI and Streamable HTTP MCP share the same domain operations."""

import asyncio
import json
import re
import sqlite3
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from contextvars import ContextVar
from typing import Annotated, Literal

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from mcp.server.fastmcp import FastMCP
from pydantic import BaseModel, Field

import commerce as c
import group_cart
import store as s

identity = ContextVar("identity")
mcp = FastMCP(
    "Twiggy Genie",
    host="0.0.0.0",
    stateless_http=True,
    json_response=True,
    instructions="Only show profile-compatible options. Show preview before asking for approval. Never infer consent. Ask separately for any second confirmation.",
    log_level="WARNING",
)


@mcp.tool()
def search_restaurants(
    query: str = "",
    cuisine: str = "",
    city: str = "",
    veg: bool = False,
    diet: s.Diet | None = None,
    exclude_allergens: list[s.Allergen] = [],
    max_price: int | None = None,
    min_rating: float = 0,
    max_eta_minutes: int | None = None,
    min_spice: int = 0,
    max_spice: int = 5,
    match_limit: Annotated[int, Field(ge=1, le=25)] = 3,
    open_only: bool = True,
    restaurant_id: str | None = None,
) -> c.SearchResult:
    """Find restaurants in your delivery city. Query matches a dish or restaurant. Rating is for restaurants. Price (INR) and ETA apply to the same dish. Returns 3 matches per restaurant by default. Use match_limit=25 for all."""
    return c.search(identity.get(), c.Filters(**locals()))


@mcp.tool()
def get_menu(restaurant_id: str) -> c.Menu:
    """Profile-compatible dishes and ETA. Check city and is_open before ordering."""
    return c.menu(identity.get(), restaurant_id)


@mcp.tool()
def add_to_cart(
    dish_id: str,
    quantity: Annotated[int, Field(ge=0, le=50, strict=True)] = 1,
    mode: Literal["add", "set", "replace"] = "add",
    replace_dish_id: str | None = None,
    expected_revision: int | None = None,
    max_total: int | None = None,
    allow_over_budget: bool = False,
    additional_ids: Annotated[list[str], Field(max_length=4)] = [],
) -> c.Cart:
    """Add quantity or one each with additional_ids, set absolute quantity (zero removes), or replace a specified line. Pass max_total for a hard limit. Only allow over budget after permission. Edits invalidate previews."""
    return c.edit(identity.get(), c.Edit(**locals()))


@mcp.tool()
def view_cart() -> c.Cart:
    """Show your cart, total in INR, budget, revision and ETA."""
    return c.view(identity.get())


@mcp.tool()
def preview_order(expected_revision: int | None = None) -> c.Preview:
    """Issue a five-minute single-use confirmation. Show cart and total, then wait for an explicit yes."""
    return c.preview(identity.get(), expected_revision)


@mcp.tool()
def place_order(confirmation_id: str) -> c.Placement:
    """Only after explicit confirmation. If requires_reconfirmation is true, show the amount and ask again before using the replacement ID."""
    return c.place(identity.get(), confirmation_id)


@mcp.tool()
def track_order(order_id: str) -> c.Order:
    """Get your order's current delivery status."""
    return c.track(identity.get(), order_id)


@mcp.tool()
def cancel_order(order_id: str) -> c.Order:
    """Cancel your order before preparation begins."""
    return c.track(identity.get(), order_id, True)


remote = mcp.streamable_http_app()


@asynccontextmanager
async def lifespan(app):
    s.init()
    async with mcp.session_manager.run():
        yield


app = FastAPI(lifespan=lifespan, title="Twiggy Commerce")
public = {"/api/eval/token", "/api/signup", "/api/login", "/api/health"}
attempts = defaultdict(deque)


class Authenticate:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            req = Request(scope)
            path = req.url.path
            if path.startswith(("/mcp", "/api/")):
                error = None
                if path in public:
                    if path != "/api/health":
                        bucket = attempts[(req.client.host if req.client else "", path)]
                        now = time.monotonic()
                        while bucket and bucket[0] < now - 60:
                            bucket.popleft()
                        if len(bucket) >= (200 if path.endswith("token") else 20):
                            error = (429, "Try later")
                        bucket.append(now)
                else:
                    scheme, _, token = req.headers.get("authorization", "").partition(
                        " "
                    )
                    uid = s.identify(token) if scheme.lower() == "bearer" else None
                    if not uid:
                        error = (401, "Bearer token required")
                    else:
                        identity.set(uid)
                        req.state.token = token
                if error:
                    return await JSONResponse(
                        {"detail": error[1]},
                        status_code=error[0],
                        headers={"WWW-Authenticate": "Bearer"},
                    )(scope, receive, send)

            async def secure_send(message):
                if message["type"] == "http.response.start":
                    headers = message["headers"]
                    headers.append((b"x-content-type-options", b"nosniff"))
                    if path.startswith(("/api/", "/mcp")):
                        headers.append((b"cache-control", b"no-store"))
                    if path == "/":
                        headers.append(
                            (
                                b"content-security-policy",
                                b"default-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
                            )
                        )
                await send(message)

            return await self.app(scope, receive, secure_send)
        await self.app(scope, receive, send)


app.add_middleware(Authenticate)


@app.exception_handler(ValueError)
async def bad(request, exc):
    return JSONResponse({"detail": str(exc)}, 400)


class Credentials(BaseModel):
    email: str = Field(pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$", max_length=254)
    password: str = Field(min_length=10, max_length=128)


class Signup(Credentials):
    profile: s.Profile


@app.get("/api/health")
def health():
    return {"ok": True}


@app.post("/api/eval/token")
def fresh(profile: s.Profile):
    return s.issue(profile)


@app.post("/api/signup")
def signup(account: Signup):
    try:
        return s.issue(account.profile, account.email.lower(), account.password)
    except sqlite3.IntegrityError:
        raise HTTPException(409, "Account already exists.")


@app.post("/api/login")
def login(account: Credentials):
    try:
        return s.issue(None, account.email.lower(), account.password)
    except ValueError:
        raise HTTPException(401, "Invalid email or password.")


@app.post("/api/logout")
def logout(request: Request):
    with s.connect(True) as db:
        db.execute(
            "DELETE FROM sessions WHERE digest=?", (s.digest(request.state.token),)
        )
    return {"ok": True}


@app.get("/api/profile")
def profile():
    with s.connect() as db:
        uid = identity.get()
        return {
            "profile": s.user(db, uid),
            "email": db.execute(
                "SELECT email FROM users WHERE id=?", (uid,)
            ).fetchone()[0],
        }


@app.put("/api/profile")
def update(profile: s.Profile):
    uid = identity.get()
    with s.connect(True) as db:
        db.execute(
            "UPDATE users SET profile=? WHERE id=?", (profile.model_dump_json(), uid)
        )
        s.changed(db, uid)
        for row in db.execute("SELECT dish FROM cart WHERE uid=?", (uid,)).fetchall():
            try:
                c.check(s.DISHES[row[0]], profile)
            except ValueError:
                db.execute("DELETE FROM cart WHERE uid=? AND dish=?", (uid, row[0]))
    return profile


@app.get("/api/restaurants")
def restaurants(filters: Annotated[c.Filters, Query()]):
    return c.search(identity.get(), filters)


@app.get("/api/restaurants/{restaurant_id}/menu")
def dishes(restaurant_id: str):
    return get_menu(restaurant_id)


@app.get("/api/cart")
def cart():
    return view_cart()


@app.post("/api/cart")
def edit(e: c.Edit):
    return c.edit(identity.get(), e)


@app.delete("/api/cart")
def clear():
    with s.connect(True) as db:
        db.execute("DELETE FROM cart WHERE uid=?", (identity.get(),))
        s.changed(db, identity.get())
    return view_cart()


@app.post("/api/orders/preview")
def preview():
    return preview_order()


class Approval(BaseModel):
    confirmation_id: str


@app.post("/api/orders")
def place(body: Approval):
    return place_order(body.confirmation_id)


@app.get("/api/orders")
def history():
    return c.orders(identity.get())


@app.get("/api/orders/{order_id}")
def track(order_id: str):
    return track_order(order_id)


@app.post("/api/orders/{order_id}/cancel")
def cancel(order_id: str):
    return cancel_order(order_id)


def event(kind, data):
    return "event: " + kind + "\ndata: " + json.dumps(data) + "\n\n"


def stream(gen):
    return StreamingResponse(
        gen,
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )


@app.get("/api/events")
async def events(request: Request):
    uid = identity.get()

    async def generate():
        last = None
        while s.identify(request.state.token) == uid:
            payload = {
                "cart": c.view(uid).model_dump(),
                "orders": [o.model_dump() for o in c.orders(uid)],
            }
            if payload != last:
                yield event("state", payload)
                last = payload
            else:
                yield ": heartbeat\n\n"
            await asyncio.sleep(2)

    return stream(generate())


class Invitation(BaseModel):
    invite: str = Field(min_length=40, max_length=60)
    dish_id: str | None = None
    revision: int | None = None


@app.post("/api/group")
def share():
    return group_cart.invite(identity.get())


@app.delete("/api/group")
def stop_sharing():
    return group_cart.revoke(identity.get())


@app.post("/api/group/visit")
def visit(body: Invitation):
    return group_cart.visit(identity.get(), body.invite, body.dish_id, body.revision)


@app.get("/api/agent")
async def agent_info():
    import language
    import httpx

    url, model = language.endpoint()
    if url and not language.os.getenv("OPENAI_API_KEY"):
        try:
            async with httpx.AsyncClient(trust_env=False, timeout=1) as client:
                (await client.get("http://127.0.0.1:3182/health")).raise_for_status()
        except httpx.HTTPError:
            model = None
    return {"model": model, "mode": "hybrid" if model else "rules"}


class Chat(BaseModel):
    text: str = Field(min_length=1, max_length=600)


@app.post("/api/chat")
async def chat(body: Chat, request: Request):
    from genie import respond

    uid = identity.get()

    async def generate():
        queue = asyncio.Queue()

        def emit(kind, data):
            queue.put_nowait(event(kind, data))

        async def run():
            try:
                result = await respond(uid, request.state.token, body.text, emit)
                for word in re.findall(r"\S+\s*", result.get("intro", result["text"])):
                    emit("delta", word)
                    await asyncio.sleep(0.012)
                emit("done", result)
            except Exception:
                import logging

                logging.exception("Agent turn failed")
                emit(
                    "error",
                    "I couldn't verify the result. Check your cart and orders before retrying.",
                )
            finally:
                queue.put_nowait(None)

        task = asyncio.create_task(run())
        try:
            while (item := await queue.get()) is not None:
                yield item
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    return stream(generate())


@app.get("/")
def home():
    return FileResponse(s.ROOT / "static/index.html")


app.mount("/static", StaticFiles(directory=s.ROOT / "static"))
app.mount("/", remote)
