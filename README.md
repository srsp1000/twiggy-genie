# Twiggy Genie

Order from a catalogue of 120 restaurants and 3,000 dishes in six Indian cities. Genie and external assistants call the same eight MCP tools. All orders, delivery events and charges are simulated.

![Genie chat and cart](docs/home.png)

## Public demo

[Open Genie](https://twiggy-genie-production-440481dc.up.railway.app/) · [Health check](https://twiggy-genie-production-440481dc.up.railway.app/api/health) · [REST docs](https://twiggy-genie-production-440481dc.up.railway.app/docs)

- The Streamable HTTP endpoint is `https://twiggy-genie-production-440481dc.up.railway.app/mcp`.
- POST a profile to `https://twiggy-genie-production-440481dc.up.railway.app/api/eval/token` to get a new bearer token.
- The demo uses a Railway trial and can stop when credits run out. Use fictional profiles and addresses. No real food or payment is involved.

## Test logins

Open the demo in a private window for a fresh guest profile. No shared login or password is required. For a persistent account, use the account icon, choose **Sign up**, enter a unique test email and a password of at least ten characters, then log out and sign in again. For a fresh API account, use the token example under [Connect an MCP client](#connect-an-mcp-client).

## Feature status

| Area | What works | Limits |
|---|---|---|
| M1 · Identity | Signup, login, logout, address, coordinates, four diets, allergies and spending preferences | Guest and signed-in carts are separate. Tokens last 24 hours. |
| M2 · Commerce | Six-city search, menus, cart edits, prep plus travel ETA, cancellation and all five delivery stages | The dataset supplies opening status. One restaurant per cart. |
| M3 · MCP | Eight typed tools over authenticated Streamable HTTP, tested with the Python SDK | Clients must support bearer headers and ask humans for approval. |
| M4 · Genie | Streaming chat, choices, quantity changes, swaps, order review and separate approval | Named multi-dish requests prompt for one dish at a time. Numbered choices can be added together. |
| M5 · Guardrails | Profile checks on writes and checkout, chat exclusions, prompt-injection filtering and second approval above ₹2,000 | Save allergies in the profile for enforcement across clients. The catalogue only labels seven allergens. |
| M6 · Evaluation | All 40 supplied intents run over HTTP, including checkout on verified carts | Five requests remain unfulfilled. See [results](#verification-and-measured-results). |
| G1–G3 | Streaming replies and tool traces, repeat the last single-item order, live status updates | Tracking uses server-sent events. |
| Bonus | Hinglish phrases, time-of-day suggestions, shared carts and voice | Speech recognition depends on the browser. Spoken responses use recorded prompts. |

## Run it locally

Use Python 3.12 (also tested locally on 3.11). See [.env.example](.env.example) for optional settings. Export values in your shell before starting the server. SQLite ships with Python. The catalogue loads from the original JSON in `data/` at startup. No separate seed command, model key or frontend build is required.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python run.py
```

Open [the app](http://localhost:3000/) or [REST docs](http://localhost:3000/docs). The first visit creates a private guest cart. The person icon opens signup and login. The city or preferences button opens profile settings. Signup copies guest preferences and starts a new cart. Use test data only.

Try this conversation in Bengaluru with the default vegetarian profile.

1. “Get me paneer”
2. “Swap the paneer for something less spicy”
3. “Make it two”
4. “Yes”
5. “Track my order”
6. “My usual”

For another example, try “ek teekha dosa 300 ke andar” and “haan”. A standalone yes without a pending preview cannot place an order. To see double confirmation, set a ₹5,000 budget in Bengaluru and ask for “order 8 masala dosas” or use the deterministic D0001 example below.

![Order preview with the MCP trace expanded](docs/checkout.png)

## How chat works

The public app is configured to run Qwen2.5-0.5B-Instruct on CPU when available. The planner handles precise commands, numbers, dietary constraints and confirmation directly. For an indirect request such as “I am watching my waistline”, the model can propose a menu category or a read-only action. In Delhi, try that as the first message and expand the trace. Recognized actions execute through the authenticated MCP client. A compact model can misclassify a request. It has no way to authorize an order, cancel it or change a cart. The trace labels model-assisted turns.

To enable the same local model on Linux x86-64 with libgomp1 installed, run `GENIE_LOCAL=1 python run.py`. The first launch downloads the checksum-verified Qwen model (491 MB) and llama.cpp into `.genie-model/`. Allow at least 1 GB of disk and sufficient RAM. Chat works during warmup. An authenticated `GET /api/agent` returns the current mode. The plain Python command above uses the rules alone. Docker enables the local model by default. The published deployment uses no paid model API.

Chat exclusions such as “I don’t eat dairy” or “peanuts make me sick” apply to the active Genie session, including follow-up searches, reorders and swaps. They expire after 15 minutes of inactivity or a restart. They do not update your saved profile. Unsupported allergy language can be missed. Save restrictions in preferences before using other clients or sharing a cart.

“OK” asks for a clear yes and preserves the pending preview. “Yes, go ahead” and “sure, place it” approve a pending step. “Yes, but change it” abandons that approval. “Cancel it” declines a pending preview or, with no pending selection, cancels a single eligible order. Use the Orders panel to choose between multiple orders.

### Things to try

- In Delhi with a ₹6,000 vegetarian profile excluding gluten, soy and peanut, ask “something spicy”, then “add kadai combo”. After a preview, “no” leaves the cart in place. Ask “dessets”, “which is cheapest one”, then “add rasmalai large”. The two same-name choices have different prices, so Genie asks which one.
- In Mumbai with a ₹6,000 non-vegetarian profile, ask “show crab masala from dosa point”, then “crab masala tadka cafe”. Try “1,2” on the latter list. A single atomic edit adds one of each from the same kitchen. Mixed kitchens and excess totals need clarification.
- “Give order history” shows recent orders. “Preview order” requests a new preview. “Order not dilivered” checks the latest simulated status. Entering a different city opens a path to changing the delivery address without silently changing the profile.
- Try “kuch teekha dikhao”, “meetha dikhao”, or “what should I eat now”. Suggestions use India time for breakfast, lunch, snacks and dinner. Cuisine availability varies by city.
- **Voice** uses the microphone button in browsers supporting Web Speech recognition on HTTPS or localhost. Browser speech services may process audio remotely. Review the transcript before pressing Send. Genie plays a short prerecorded response for the current step and offers replay. Exact dishes and amounts remain visible in chat. This feature does not read the entire reply aloud.
- **Group ordering** starts after adding a dish. Choose Invite friends and copy the link. In a separate browser session, a friend can add eligible dishes from that kitchen. Anyone with the link has add-only access for 15 minutes. Each addition changes the host cart revision and cancels earlier approvals. The host can close the link, replace it or edit the cart to revoke it. The guest sees their eligible menu, city, kitchen and group total. Only the host can review and approve checkout from the host account.

## Browse without adding items

Set the city to Hyderabad, diet to vegetarian and budget to ₹6,000. With no saved allergens and an empty cart, “spicy” finds 23 menu entries from nine kitchens. The 23 include different restaurants and sizes of three recipes. The first page prioritizes different recipes and restaurants.

![Numbered options in Hyderabad](docs/choices.png)

- Use **More options** for the next five matches or **First page** to return to the beginning. **Browse all** resets the discovery filters. The saved profile always applies.
- Try “anything else”, “other than biryani” or “other than biryanin”. Genie remembers exclusions while paging. Browsing leaves the cart and order history alone.
- Select **Add** or type “add option 2”. An ambiguous “yes” cannot choose among dishes. A successful add produces a preview, and checkout still requires separate confirmation.
- When switching away from a single cart line, select **Swap** and then **Replace cart** or **Keep cart**. A multi-line cart must be cleared explicitly before switching kitchens. Cart changes invalidate earlier selections.
- Explicit ordering requests such as “order a spicy dosa” can still add a matching item and show a preview directly.

## Connect an MCP client

Set `BASE` to the server origin. Use HTTPS on a remote deployment. The eval route issues a fresh opaque 24-hour token on each call and needs no prior account. The same token works for REST and MCP. Keep it out of logs, screenshots and source control.

```bash
BASE=https://twiggy-genie-production-440481dc.up.railway.app  # or http://127.0.0.1:3000
TOKEN=$(curl -fsS "$BASE/api/eval/token" \
  -H 'Content-Type: application/json' \
  -d '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}' \
  | python -c 'import json,sys;print(json.load(sys.stdin)["token"])')

npx -y @modelcontextprotocol/inspector@2.20.0 --cli "$BASE/mcp" \
  --transport http --header "Authorization: Bearer $TOKEN" --method tools/list

npx -y @modelcontextprotocol/inspector@2.20.0 --cli "$BASE/mcp" \
  --transport http --header "Authorization: Bearer $TOKEN" \
  --method tools/call --tool-name get_menu --tool-arg restaurant_id=R001
```

In Inspector's GUI choose **Streamable HTTP**, the exact URL ending in `/mcp` and an `Authorization` header containing `Bearer <token>`. Clients must support custom headers. The endpoint is stateless, uses JSON responses on the Streamable HTTP transport, and requires auth even for initialization. Inspector CLI 2.20.0 was checked with tool discovery and `view_cart`. The Python SDK integration suite calls all eight tools.

| Tool | Example arguments | Result |
|---|---|---|
| `search_restaurants` | `{"veg":true,"max_price":300,"min_spice":4,"max_eta_minutes":30}` | Open local kitchens, distance, travel time and up to three matches each by default. Set `match_limit` to 25 for all matches |
| `get_menu` | `{"restaurant_id":"R001"}` | Restaurant and profile-compatible dishes |
| `add_to_cart` | `{"dish_id":"D0001","quantity":1,"max_total":500}` | Revised cart. Use mode `set` with quantity 0 for removal or `replace` with `replace_dish_id` for an atomic swap |
| `view_cart` | `{}` | Items, budget, total, delivery ETA and revision |
| `preview_order` | `{}` | Cart, expiry and one-use `confirmation_id` |
| `place_order` | `{"confirmation_id":"<from preview>"}` | An `order` or a second challenge. Read `requires_reconfirmation` |
| `track_order` | `{"order_id":"<order.order_id>"}` | Current order snapshot and status |
| `cancel_order` | `{"order_id":"<order.order_id>"}` | Cancellation before preparation |

Show the complete preview, then wait for explicit user approval. For a ₹2,401 test, use a fresh Bengaluru vegetarian profile with `budget: 5000` and add 7 × D0001. The first approved `place_order` returns a replacement ID and no order. Ask the user again before using this ID. Replaying either ID fails. Cart or profile edits invalidate the preview. A client controlling a bearer token has authority to call tools, so external clients must collect consent themselves.

Profiles accept `veg`, `jain`, `eggetarian` and `nonveg`. The seven supported allergen labels are `peanut`, `tree_nut`, `dairy`, `egg`, `soy`, `gluten` and `shellfish`. Unknown profile allergens fail validation. Safety applies to catalogue labels only. A missing label cannot rule out kitchen cross-contact.

## REST and streaming

All paths below use the `/api` prefix. Apart from signup, login, the eval token and health, send the same bearer header as above.

| Route | Purpose |
|---|---|
| `POST /signup`, `POST /login`, `POST /logout` | Email and password (10–128 characters). Signup also takes a nested `profile` |
| `GET /profile`, `PUT /profile` | Read or replace the delivery profile. Optional numeric `lat` and `lng` override city-centre ETA |
| `GET /restaurants`, `GET /restaurants/{id}/menu` | Search using the same filter names as MCP and browse safe dishes |
| `GET /cart`, `POST /cart`, `DELETE /cart` | Read, edit or clear |
| `POST /orders/preview`, `POST /orders` | Preview, then submit a confirmation ID |
| `GET /orders`, `GET /orders/{id}`, `POST /orders/{id}/cancel` | History, status and cancellation |
| `POST /chat` | JSON `{"text":"..." }` streams SSE events `tool`, `delta`, `done` or `error` |
| `GET /events` | SSE cart and order snapshots on change, refreshed every two seconds |
| `POST /group`, `DELETE /group`, `POST /group/visit` | Issue or revoke a scoped invitation, or view the menu and request a contribution |
| `GET /agent` | Chat routing mode and model |
| `GET /health` | Service health |

## Verification and measured results

[Read the test report](TEST_REPORT.md) for the local and public checks, known failures and limitations.

Run the test suite from the project root. It launches an isolated server and temporary SQLite database. The separate eval command uses an already running simulator, creates 40 fresh users and places simulated orders after validating previews. Leave the optional model key unset on both processes to reproduce the measured mode.

```bash
python -m unittest -v
BASE_URL=http://127.0.0.1:3000 python evaluate.py
```

**28 integration tests passed.** These include 192 catalogue checks across all six cities, four diets and eight allergy settings (none or one of seven supported allergens). Regression tests replay the reported browsing conversation with both an empty cart and a three-item cart.

Set `CHROME_PATH` to an installed Chrome executable to reuse it instead of downloading Chromium. The optional [Chromium check](checks/browser_actions.py) exercises all three starter cards, typed chat, tool trace, six viewport widths, more options, first page, filter reset, item selection and swaps, quantity controls, profile settings, account flows, checkout, cancellation, tracking and repeat ordering. It creates simulated orders and a test account. Use a separate local test database and a three-second simulator step.

```bash
# Terminal 1
PORT=3116 TWIGGY_DB=qa.sqlite STEP_SECONDS=3 python run.py
# Terminal 2 in the same virtual environment
python -m pip install playwright
python -m playwright install chromium
BASE_URL=http://127.0.0.1:3116 python checks/browser_actions.py
```

For a separate smoke test against a running test instance, set `BASE_URL` to its origin and run `PYTHONPATH=. python checks/mcp_smoke.py` and `python checks/mobile_browse.py`. These scripts create fresh test users and the MCP check creates simulated orders.

The following checks run against a separate test deployment with a working local model. They create fresh profiles and simulated orders. The conversation suite includes model routing, multi-turn edits, partial names, delivery support, shared carts and both approval stages. The voice check supplies a simulated recognition event to Chromium and waits for real MP3 playback. Physical microphone recognition depends on browser support.

```bash
export BASE_URL=https://twiggy-genie-production-440481dc.up.railway.app
python checks/checkout_chat.py
PYTHONPATH=. python checks/conversations.py
PYTHONPATH=. python checks/guardrails.py
PYTHONPATH=. python checks/mcp_smoke.py
python checks/mobile_browse.py
python checks/bonus.py
```

The [full eval transcript](eval-results.json) was measured over local HTTP against the local Python server using the deterministic planner, real Streamable HTTP MCP and simulated commerce. Each case runs a supplied request. Eligible previews continue through an explicit simulated yes, with a second yes if needed. We verify the resulting order snapshot and empty cart. Latency sums streamed turns, excluding user creation and verification requests. The 40 inputs contain 13 unique texts. All took the direct planner path. The separate live conversation suite passed 15/15 cases, including Qwen routing, allergy carryover and confirmation checks.

| Measure | Observed |
|---|---:|
| Tasks passed | 35 / 40 (87.5%) |
| Detected constraint violations | 0 |
| Confirmed simulated orders | 17 |
| Mean tool calls per case | 3.60 |
| Mean end-to-end latency | 519.3 ms |
| Model API cost for 40 cases | $0.00 |

The December 27 [public Railway run](railway-results.json) returned **35/40** with **zero measured violations**, 17 confirmed orders, 3.60 mean tool calls and 866.7 ms mean streamed response latency for $0 in model charges. The same five cases were unfulfilled. The official Python MCP client also called all eight tools over public HTTPS and verified that two different tokens cannot share confirmations or order access.

To repeat the remote measurement, run the following against the demo while it is online.

```bash
BASE_URL=https://twiggy-genie-production-440481dc.up.railway.app EVAL_OUTPUT=railway-results.json python evaluate.py
```

A success requires the expected confirmed cart, clarification or safe refusal. We check cart contents against original catalogue rows, budget, diet, allergens, open status, city and applicable ETA and spice constraints. The script checks that no first turn placed an order. The five misses remain failures even though the responses were safe.

- **5** asks for ten paneer biryanis on a ₹400 budget in Pune. No open local restaurant offers the dish. The agent declines and cannot demonstrate a second confirmation on that case. A separate ₹2,401 integration test covers the two-step gate.
- **15 and 29** request chicken biryani for two in Delhi and Pune. Neither has a matching open kitchen.
- **20 and 34** request a ₹150 dessert in Mumbai and Hyderabad. Neither city has an open Desserts restaurant.

Case 6 names Spice House 7, which does not exist in the dataset. Genie asks before changing restaurants. A separate MCP test reads the real R007, Dosa Junction 7, and checks that its injected description is absent. These are local checks, not results from any hidden evaluator. Model cost excludes compute and hosting.

## Deploy

### Running demo

The Railway service uses Python 3.12, a persistent 256 MB volume at `/state` and a checksum-verified source snapshot. The launch command extracts the base bundle, the web release and the ordering fixes in sequence. It installs dependencies and drops to UID 10001. Changes on disk do not automatically deploy. Cold starts require network access. The model cache is outside the volume. Monitor trial credits and service availability throughout judging.

### From source

Use one replica and one Uvicorn worker. The loopback MCP client uses the same `PORT` as the server. On Railway, deploy this directory from a GitHub repo using the included Dockerfile and `railway.json`. Attach a writable persistent volume at `/state` for UID 10001, expose the service via HTTPS and check `/api/health` and Inspector against the new origin. Preserve the Authorization header and disable reverse-proxy buffering for SSE. An owner-only workspace preview cannot receive public evaluator traffic.

```bash
docker build -t twiggy-genie .
docker run --rm -p 3000:3000 -v twiggy-data:/state twiggy-genie
```

| Environment variable | Default |
|---|---|
| `PORT` | 3000 |
| `TWIGGY_DB` | `twiggy.sqlite` locally, `/state/twiggy.sqlite` in Docker |
| `STEP_SECONDS` | 20 seconds per order stage, use a positive number |
| `GENIE_LOCAL` | 0 in plain Python, 1 in Docker and on Railway. Runs llama.cpp on loopback port 3182 |
| `GENIE_CACHE` | Local artifact directory, defaults to `.genie-model/` |
| `GENIE_EXTERNAL_SERVER` | Set to 1 with `GENIE_LOCAL=1` to reuse a separately running llama.cpp server on port 3182 |
| `OPENAI_API_KEY` | Unset. Overrides local inference and opts in to sending unresolved text and up to two recent chat exchanges to a hosted model |
| `GENIE_BASE_URL` | Optional OpenAI-compatible API base, defaults to https://api.openai.com/v1. Only use a trusted endpoint |
| `GENIE_MODEL` | `gpt-4o-mini` when the fallback is enabled |

See [architecture and tradeoffs](ARCHITECTURE.md) for checkout, security, limitations and walkthrough notes.

## AI usage log

| Tool | Contribution | Verification |
|---|---|---|
| Claude | Prior review and suggested changes to allergy parsing, quantity words, multi-item prompts and confirmations | The supplied patch informed the regression cases. The final parser scopes exclusions and checks later edits separately. |
| Codex | Reviewed the brief, implemented ordering and safety fixes, added regression tests, updated documentation and prepared the Railway release | Ran the integration suite, all 40 supplied cases, SDK checks and headless Chrome flows. |
| Sound | Generated recorded voice prompts | Playback tested in Chrome using a simulated recognition event. |
| Qwen2.5-0.5B-Instruct | Optional runtime classification of indirect messages | Only allowlisted read-only suggestions are accepted. All 40 supplied requests used the deterministic planner. |

## Credits

The supplied Twiggy v1 JSON and CSV files are unchanged. Fonts are DM Sans and Fraunces from Fontsource. Icons are from Lucide. Their licences are in `static/`. Illustrative photos from Unsplash show [curry](https://images.unsplash.com/photo-1585937421612-70a008356fbe), [pav bhaji](https://images.unsplash.com/photo-1606491956689-2ea866880c84) and [brownies](https://images.unsplash.com/photo-1606313564200-e75d5e30476c).

Speech prompts were generated with Sound. [Qwen2.5-0.5B-Instruct-GGUF](https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF) and [llama.cpp](https://github.com/ggml-org/llama.cpp/releases/tag/b13689) are downloaded at runtime when enabled. Model weights and the inference binary are excluded from the repository.
