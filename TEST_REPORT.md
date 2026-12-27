# Twiggy Genie verification

[Public demo](https://twiggy-genie-production-440481dc.up.railway.app/) · [Architecture](ARCHITECTURE.md) · [Setup and test commands](README.md)

## Supplied cases

| Run | Success | Detected violations | Confirmed orders | Mean tool calls | Mean streamed latency | Model API charges |
|---|---:|---:|---:|---:|---:|---:|
| [Local](eval-results.json) | 35/40 | 0 | 17 | 3.60 | 519.3 ms | $0 |
| [Railway](railway-results.json) | 35/40 | 0 | 17 | 3.60 | 866.7 ms | $0 |

The December 27 runs agreed on the response, tool sequence, measured violations and approval outcome for every case. Each run included 17 verified placements, 7 clarification responses and 16 refusals. The expected outcome allowed 11 of those refusals. The remaining five cases count as failures.

| Sample IDs | What prevented completion |
|---|---|
| 5 | No open Pune kitchen offered paneer biryani. The profile also had a ₹400 budget for ten portions. A separate ₹2,401 cart tested two approvals. |
| 15, 29 | The requested chicken biryani was unavailable from open kitchens in Delhi and Pune. |
| 20, 34 | No open restaurant in Mumbai or Hyderabad had the Desserts cuisine. |

The supplied set has 13 unique prompts. All used direct planning. The zero model charge excludes hosting and compute. A separate live test used the local Qwen model to interpret “I am watching my waistline” for a Delhi profile with a ₹3,000 budget. It found 19 items in the Healthy category without changing the cart. These are project tests. The competition’s hidden evaluator was unavailable.

## Additional checks

The December 27 revision adds six integration tests for chat restrictions, swaps, repeat orders, multiple dishes, quantities, spending limits, cancellation and natural confirmation. The browser playback test observes a media event without disabling the content security policy. The original Docker and Inspector checks below refer to the earlier build. A fresh Chrome session on the updated public service verified the dairy refusal, multi-dish clarification, dosa preview, explicit confirmation after “ok” and cancellation.

| Area | Observed result |
|---|---|
| Dataset | Both local catalogue JSONs were checked against the supplied counts. The earlier build report also recorded a byte-for-byte comparison with the download. There are 120 restaurants, 3,000 dishes and six cities. |
| Integration | 28/28 passed with a temporary SQLite database and a real HTTP server. Includes a 192-profile catalogue comparison and concurrent, expired and stale checkout attempts. |
| Public MCP | Inspector listed all eight typed tools and read an authenticated empty cart. The official Python SDK exercised all eight tools, including cancellation and cross-user denials. |
| Public policy checks | Direct writes failed for all seven listed allergens, diet conflicts, closed kitchens, wrong city and budget overflow. Two injected descriptions stayed outside tool output. Hard caps, replay protection, second approval and revision changes passed. |
| Public conversations | 15/15 passed. Tests covered Delhi, Mumbai, named options, multiple selections, alternatives, switching kitchens, diet and allergy carryover, quantities, unambiguous cancellation, delivery support, group access, time-based suggestions, Hinglish, reordering, large orders and model routing. |
| Chromium | All three starter cards, six viewport widths, trace, cart controls, login, profile, order review, double approval, cancellation, live stages and repeat ordering passed on a local instance. |
| Mobile on Railway | A Hyderabad vegetarian profile with a ₹6,000 cap reached 23 distinct spicy menu entries across five pages. Selecting, declining and clearing passed. |
| Group and voice on Railway | Two browser contexts verified host and guest separation, revision updates, stale approval removal, invitation closure and a delivery-city shortcut. Voice input used a simulated transcript event. Chromium played the actual recorded preview prompt. |
| Docker | Built the included image with the Cloud proxy CA mounted for pip at build time. The container passed health, MCP and chat checkout checks in rules mode. Local model inference was exercised separately and on Railway. |

## Limits and reproduction

The simulator has no real payments or dispatch. One cart uses one restaurant. The language model helps with indirect requests and can misclassify them. No on-device microphone or hosted model API was tested. The shared link grants add-only access until expiry or revocation. Use fictional profiles. The Railway trial can stop when credits run out.

Run the commands in the README. Tests against a public instance create fresh accounts and simulated orders. Neither these results nor the dataset establish a guarantee of real-world food safety.
