# Architecture and walkthrough

Twiggy runs three logical components in a single Python API process, plus an optional local inference process. One domain layer serves REST and MCP. The web agent speaks MCP over the loopback interface, so its tool calls follow the same authentication, schemas and policy checks as an external client.

```mermaid
flowchart LR
  B[Browser] -->|POST /api/chat| G[Genie planner]
  G -->|Unresolved text and recent turns| L[Qwen on loopback]
  L -->|Read-only function proposal| G
  G -->|SDK client + bearer| M[FastMCP /mcp]
  E[External client] -->|Streamable HTTP + bearer| M
  B -->|Profile and cart controls| A[FastAPI commerce routes]
  M --> C[Commerce service]
  A --> C
  C --> S[(SQLite WAL)]
  C --> D[Local JSON catalogue]
  A -->|SSE /api/events| B
  G -->|Tool trace and reply SSE| B
```

## Module boundaries

- `store.py` loads the catalogue, indexes menus by restaurant, normalizes profiles and owns SQLite transactions and sessions.
- `commerce.py` implements the filter intersection, cart policy, preview exchange, immutable order snapshots and clock-based simulator.
- `server.py` attaches the caller identity to each request, defines typed REST endpoints and MCP tools, and streams chat and state events.
- `genie.py` parses ordering intent, serializes each user's chat turns and dispatches tools via the official MCP SDK. It reads the authenticated profile and prior order list for context. All search, menu, cart, checkout, tracking and cancellation decisions use MCP operations.
- `restrictions.py` maps scoped exclusions and ingredient aliases to catalogue labels. Genie merges them into searches, checks additions and reorders before dispatch and rechecks the complete cart before preview. Chat context is temporary and specific to one bearer. Saved profile checks apply independently to every channel.
- `browsing.py` separates discovery, exclusions, diversity ranking, page history and selection parsing from order placement.
- `static/` contains the responsive client. The browser renders messages as text, displays tool arguments without confirmation IDs, and connects to the event stream with the same bearer token.
- `evaluate.py` observes HTTP input, tool traces, final replies, carts and orders. The runtime does not import the evaluation cases or expectations.

## Data and trust boundaries

| Entity | Key and invariant |
|---|---|
| Users | Numeric primary key, unique email for registered accounts, salted scrypt password hash, validated JSON profile, cart revision |
| Sessions | SHA-256 digest of a random 256-bit bearer token, owning user and 24-hour expiry |
| Cart | One row per user and dish. Positive quantity up to 50. All rows belong to one local kitchen |
| Previews | At most one row per user with confirmation digest, expiry, cart revision, total and confirmation stage |
| Invites | One expiring, hashed invitation per host, scoped to the current kitchen |
| Orders | Random ID plus owning user, frozen cart and delivery profile, creation time and cancelled flag |

Requests supply no user ID. The authentication middleware resolves the bearer and passes the user ID through a request-scoped context variable. Lookups, edits, preview consumption, tracking and cancellation constrain queries to that identity. Login and guest issuance have per-process request throttles. The eval endpoint always creates a fresh user. Do not reuse it for production public signup without abuse controls.

The raw restaurant description is excluded at catalogue load. Neither the optional model nor the external client sees the attack text. The menu and search use trusted schema fields. The service intersects requested diets and exclusions with stored preferences. Vegetarian excludes eggs and meat. Jain also requires the Jain flag. Eggetarian allows vegetarian and egg items. Non-vegetarian accepts all types subject to the other restrictions. A client cannot loosen the user's diet or allergies with search parameters. These checks run again for direct dish-ID writes and checkout. The catalogue is a simulation and cannot establish food safety beyond its supplied labels.

Prices are integer rupees with no additional fees. `is_open` is authoritative for the snapshot. ETA uses the Haversine distance to supplied coordinates or the delivery city's centre, a travel speed of 25 km/h, and travel minutes rounded up. A dish adds its own preparation minutes. A cart adds the maximum prep time, assuming the kitchen prepares dishes in parallel. Street addresses are stored for delivery and are not geocoded. The search filters price, spice and ETA on the same dish. Restaurant rating is applied independently.

## Why approval lives in code

A model instruction alone cannot enforce freshness, ownership or exactly-once checkout. The server issues a random one-use capability after reading the cart inside a transaction. The stored digest is bound to the authenticated user, the current revision and the exact total. It expires after five minutes. New previews replace old ones. Profile changes and successful cart writes bump the revision and remove the preview.

```mermaid
stateDiagram-v2
  [*] --> Cart
  Cart --> Previewed: preview_order
  Previewed --> Cart: edit or expiry
  Previewed --> Placed: approved ordinary order
  Previewed --> SecondApproval: approved high amount
  SecondApproval --> Placed: fresh approval with replacement ID
  SecondApproval --> Cart: edit or expiry
  Placed --> Accepted
  Accepted --> Preparing
  Preparing --> OutForDelivery
  OutForDelivery --> Delivered
  Placed --> Cancelled
  Accepted --> Cancelled
```

Each mutation acquires SQLite's write reservation with `BEGIN IMMEDIATE`. Placement verifies the digest and deadline, revalidates current items and compares the total and revision. A high-value checkout rotates the identifier on its first attempt and keeps the original expiry. Once eligible, order insertion, cart clearing and preview invalidation commit together. The concurrent integration test submits the same ID twice and verifies exactly one success. A simulator derives stage from elapsed time, so restarting the process does not reset order progress.

The profile budget blocks increases above it by default. An external caller may explicitly request an exception with `allow_over_budget` after consulting the user. The server still requires the second approval for any total above the budget or above ₹2,000. A supplied `max_total` is a hard limit for that edit. Genie carries the user's spending limit across quantity and substitution turns. It declines a search that exceeds the profile cap and lets the user adjust preferences. The UI and the MCP server simulate purchases only. An untrusted bearer holder could invoke both protocol steps without showing the human a prompt. Production payments would require a separate trusted approval surface.

## When Genie asks versus acts

1. A vague request or context-free edit gets a single question. An unsupported or unavailable request leaves the cart alone. A discovery request produces a page of up to five choices. The client sends a dish ID, and a typed number resolves against the latest page. Ambiguous responses require a number. The original cart revision is checked before selection.
2. An ordering request maps cuisine, quantity, diet, allergy, rating, time, price and spice terms to a bounded search. Genie divides the remaining budget by the number of portions before searching. It chooses among the returned matches and verifies the dish on the menu. Quantity changes use absolute counts. Swaps replace a line atomically and can change kitchens when only one line exists.
3. A successful edit is followed by a preview. Only a separate allowlisted affirmative turn in the same session can release the stored confirmation. A bare “ok”, “okay” or “sure” asks for explicit confirmation and retains the preview. A refusal, conditional reply or change request drops the pending approval. A duplicate, stale or expired ID also fails independently in commerce.
4. “My usual” retrieves the latest non-cancelled order. For a single line, Genie rechecks the dish through the current cart tools. For multi-line history it asks which dish to repeat. Hinglish coverage is a small phrase and number vocabulary. Suggestions can use the time in India.
5. The hybrid planner calls `language.route` when the request lacks a precise recognized command. The model sees the last two truncated exchanges and the current text. The single function `find` takes a category from an allowlist. Python maps the response to a read-only search, history view or tracking request. Unknown outputs, overload and timeouts fall back to clarification. The model never receives a bearer, database row, confirmation token or restaurant description. It can see personal details typed into chat. Remote inference is opt-in and was not used in the reported runs.

## Shared orders and chat context

The host creates a short-lived random invitation with the first item in place. The link carries only the invitation in a URL fragment. The guest posts it in an authenticated request. The guest sees eligible items and the group total. A transaction checks the restaurant, host restrictions and remaining budget, the guest's food profile and per-item budget, and the current cart revision. Only a single portion can be appended per operation. A guest cannot read private order history, preview the host cart or place an order. A new invitation, host edit, profile update, completed checkout, explicit revocation or expiry ends the previous link. Each guest contribution invalidates pending approvals. Participants should still check their individual items and avoid sharing food with incompatible restrictions.

The assistant distinguishes a question about alternatives from a pending purchase. An affirmative answer to an offer of alternatives runs a new search. Identical display names prompt for numbered options with prices. Comparisons are scoped to the visible page. Partial branch names are resolved in the current city against the matching open menus, with a single question if several branches qualify. Cross-kitchen requests require a choice, and multi-item selection rolls back as one transaction on any failed check.

## Discovery regression

“Give some more options” used to lose its context. Each follow-up “spicy” selected the highest-rated item and appended another portion. With D2497 this moved the cart from ₹286 to ₹858. A cart restriction also confined subsequent searches to the existing kitchen.

Discovery now requests up to 25 matches per restaurant through MCP before ranking, with no automatic kitchen restriction. Identical follow-ups page through unseen IDs. A change of filters starts a new result set. The agent excludes existing cart IDs and rechecks menu membership and revision on selection. A switch away from a single cart line requires a second action that commits an atomic replacement. A switch never places an order.

The regression suite checks both the selected IDs and absence of writes. It compares the full paginated result against the original catalogue, tests stale buttons after page and profile changes, and checks the original three-portion cart after every browsing turn.

## Walkthrough of a failure

Genie previously treated “I don’t eat dairy, order paneer” as an ordinary paneer request and added a dairy dish. The planner now extracts exclusions before matching dish names and carries them through rediscovery and swaps. A regression test also places a simulated paneer order and then verifies that “my usual, no dairy” cannot add it again.

Sample 5 exposed a conflict between the expected high-value path and the catalogue. Pune has no open paneer biryani option, and the budget is ₹400 for ten portions. Treating a generic refusal as a successful double confirmation would conceal that gap. The agent now distinguishes missing local stock from a price mismatch by checking the catalogue and, for multiple portions, searching without the unit price cap before offering fewer portions. It never switches cities or adds an unrelated dish. The report retains the miss and the separate high-value test exercises the real gate.

A separate regression concerned list negation. “No peanuts or dairy” originally recognized only the first label. The parser now carries negation across list conjunctions. The suggestion test verifies that “add that” is ambiguous on a multi-item page, then chooses the first option and verifies both exclusions against the selected line.

## Operations and limits

Use one replica and a persistent SQLite volume. The pending chat context lives in memory per bearer, ages out after 15 minutes and is lost on restart. Orders, carts, profiles and the server's confirmation digests survive. After a restart ask for a new preview in chat. A larger deployment should move pending chat state and per-user coordination to shared storage, use a transactional shared database, replace the per-client two-second polling behind SSE with a change feed and enforce token and data retention at the edge.

The browser stores a bearer in local storage. Use a dedicated HTTPS origin and test data. The app applies a same-origin content policy to its homepage. Production account recovery, email verification, durable abuse controls, secure cookie sessions for browsers and a real payment provider are outside this simulation. The deterministic planner handles a bounded vocabulary and can misunderstand unusual phrasing, multiple unrelated dishes in one sentence or unsupported exclusions. Configure critical dietary restrictions in the profile. The compact model can misclassify indirect language. Every client should show the exact cart. Streaming exposes actual tool calls and sends the verified response in word-sized events.
