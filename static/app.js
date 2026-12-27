const $ = (s) => document.querySelector(s);
const icon = (name) =>
  '<svg aria-hidden="true"><use href="/static/icons.svg#' + name + '"/></svg>';
document
  .querySelectorAll("[data-i]")
  .forEach((i) => (i.outerHTML = icon(i.dataset.i)));
const esc = (v) =>
  String(v ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
const diets = {
  veg: "Vegetarian",
  nonveg: "Non-veg",
  jain: "Jain",
  eggetarian: "Eggetarian",
};
const cities = ["Bengaluru", "Mumbai", "Delhi", "Hyderabad", "Chennai", "Pune"];
const allergens = [
  "peanut",
  "dairy",
  "tree_nut",
  "gluten",
  "egg",
  "shellfish",
  "soy",
];
const label = (s) =>
  s
    .replaceAll("_", " ")
    .toLowerCase()
    .replace(/^./, (x) => x.toUpperCase());
const money = (n) => "₹" + n.toLocaleString("en-IN");
const dialog = $("dialog"),
  input = $("textarea"),
  feed = $("#feed");
let profile,
  email,
  cart,
  orders = [],
  token = localStorage.twiggy,
  busy = false,
  toastTimer;
async function api(path, body, method, signal) {
  const r = await fetch("/api/" + path, {
    method: method || (body ? "POST" : "GET"),
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: "Bearer " + token } : {}),
    },
    body: body ? JSON.stringify(body) : undefined,
    signal,
  });
  if (!r.ok) {
    const d = (await r.json()).detail;
    throw Error(Array.isArray(d) ? d[0].msg : d || "Request failed");
  }
  return ["chat", "events"].includes(path) ? r : r.json();
}
async function* events(r) {
  const reader = r.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  while (true) {
    const { done, value } = await reader.read();
    if (done) return;
    buffer += value;
    let i;
    while ((i = buffer.indexOf("\n\n")) >= 0) {
      const raw = buffer.slice(0, i);
      buffer = buffer.slice(i + 2);
      if (raw.startsWith("event: ")) {
        const [type, data] = raw.split("\n");
        yield [type.slice(7), JSON.parse(data.slice(6))];
      }
    }
  }
}
function toast(text) {
  if (dialog.open) {
    let p = $("#err");
    if (!p) {
      p = document.createElement("p");
      p.id = "err";
      p.className = "warn";
      $("#modal").append(p);
    }
    p.textContent = text;
    return;
  }
  const el = $("#toast");
  el.hidden = false;
  el.textContent = text;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (el.hidden = true), 4400);
}
function renderPrefs() {
  $("#location span").textContent = profile.city;
  $("#account").innerHTML = email
    ? esc(email[0].toUpperCase())
    : icon("user-round");
  $("#prefs").innerHTML =
    '<div class="row"><h3>Food preferences</h3><div class="push"></div><button data-action="profile">Edit</button></div><div class="chips"><span>' +
    icon("leaf") +
    diets[profile.diet] +
    "</span><span>" +
    icon("wallet") +
    money(profile.budget) +
    " budget</span>" +
    profile.allergens
      .map((a) => "<span>No " + label(a).toLowerCase() + "</span>")
      .join("") +
    "</div>";
}
function renderCart(c) {
  cart = c;
  $("#mobilecart b").textContent = $("#count").textContent = c.items.reduce(
    (n, i) => n + i.quantity,
    0,
  );
  $("#cart").innerHTML = !c.items.length
    ? '<div class="empty"><img src="/static/bag.svg" alt=""><h3>Your cart is empty</h3><p>Tell Genie what you’d like and your picks will appear here.</p></div>'
    : "<div><h3>" +
      esc(c.restaurant_name) +
      "</h3><small>Delivery in " +
      c.eta_minutes +
      " min</small></div>" +
      c.items
        .map(
          (i) =>
            '<div class="line"><strong>' +
            esc(i.name) +
            "</strong><small>" +
            label(i.veg_type) +
            " · Spice " +
            i.spice_level +
            "/5</small><small>Listed allergens · " +
            (i.allergens.map(label).join(", ") || "None") +
            '</small><div class="row"><button aria-label="Decrease" data-edit="' +
            i.id +
            '" data-q="' +
            (i.quantity - 1) +
            '">' +
            icon(i.quantity === 1 ? "trash-2" : "minus") +
            "</button>" +
            i.quantity +
            '<button aria-label="Increase" data-edit="' +
            i.id +
            '" data-q="' +
            (i.quantity + 1) +
            '">' +
            icon("plus") +
            '</button><div class="push"></div>' +
            money(i.price * i.quantity) +
            "</div></div>",
        )
        .join("") +
      '<div class="row"><h3>Total</h3><div class="push"></div><h3>' +
      money(c.total) +
      "</h3></div>" +
      (c.requires_extra_confirmation
        ? '<p class="warn">This amount needs two confirmations.</p>'
        : "") +
      '<button class="primary" data-prompt="Review order">Review order</button><button data-action="invite">Invite friends</button><button data-action="clear">Clear cart</button>';
}
function modal(title, body) {
  $("#modal").innerHTML = "<h2>" + title + "</h2>" + body;
  if (!dialog.open) dialog.showModal();
}
function showOrders() {
  modal(
    "Your orders",
    orders
      .map(
        (o) =>
          '<div class="past"><strong>' +
          esc(o.cart.restaurant_name) +
          " · " +
          money(o.cart.total) +
          "</strong><p>" +
          o.cart.items.map((i) => i.quantity + " × " + esc(i.name)).join(", ") +
          "</p><small>" +
          new Date(o.created_at * 1000).toLocaleString() +
          '</small><div class="row"><span class="pill">' +
          icon("clock-3") +
          label(o.status) +
          "</span>" +
          (["PLACED", "ACCEPTED"].includes(o.status)
            ? '<button data-prompt="Cancel order ' +
              o.order_id +
              '">Cancel order</button>'
            : "") +
          "</div></div>",
      )
      .join("") || "<p>Your first order will appear here.</p>",
  );
}
function showProfile() {
  const opts = (obj, val) =>
    Object.entries(obj)
      .map(
        ([k, v]) =>
          '<option value="' +
          k +
          '" ' +
          (k === val ? "selected" : "") +
          ">" +
          v +
          "</option>",
      )
      .join("");
  modal(
    "Delivery & food preferences",
    '<form id="profile"><div class="row"><label>City<select name="city">' +
      opts(Object.fromEntries(cities.map((x) => [x, x])), profile.city) +
      '</select></label><label>Diet<select name="diet">' +
      opts(diets, profile.diet) +
      '</select></label></div><label>Delivery address<input name="address" required maxlength="160" value="' +
      esc(profile.address) +
      '"></label><details><summary>Delivery coordinates</summary><p>We use the city centre for ETA unless you enter both coordinates.</p><div class="row">' +
      ["lat", "lng"]
        .map(
          (k) =>
            "<label>" +
            label(k) +
            '<input name="' +
            k +
            '" type="number" step="any" value="' +
            esc(profile[k]) +
            '"></label>',
        )
        .join("") +
      '</div></details><label>Budget per order (₹)<input type="number" name="budget" min="1" max="100000" value="' +
      profile.budget +
      '" required></label><div>Allergens to avoid<div class="checks">' +
      allergens
        .map(
          (a) =>
            '<label><input type="checkbox" name="avoid" value="' +
            a +
            '" ' +
            (profile.allergens.includes(a) ? "checked" : "") +
            ">" +
            label(a) +
            "</label>",
        )
        .join("") +
      '</div></div><p>Saving removes incompatible items and resets any pending confirmation.</p><button class="primary">Save preferences</button></form>',
  );
  $("#profile select").onchange = () => {
    for (const k of ["lat", "lng"]) $("#profile [name=" + k + "]").value = "";
  };
}
function auth(signup = false) {
  if (email)
    return modal(
      "Your account",
      '<div class="stack"><p>' +
        esc(email) +
        '</p><button data-action="profile">Food preferences</button><button class="primary" data-action="logout">Sign out</button></div>',
    );
  modal(
    signup ? "Create an account" : "Sign in",
    '<form id="' +
      (signup ? "signup" : "login") +
      '"><p>You’re browsing as a guest. Signing in opens a separate cart. New accounts use your current food preferences.</p><label>Email<input type="email" name="email" autocomplete="email" required></label><label>Password<input type="password" name="password" minlength="10" required placeholder="At least 10 characters" autocomplete="' +
      (signup ? "new" : "current") +
      '"></label><button class="primary">' +
      (signup ? "Create account" : "Sign in") +
      '</button><button type="button" data-action="' +
      (signup ? "account" : "signup") +
      '">' +
      (signup ? "Already registered? Sign in" : "Create account") +
      "</button></form>",
  );
}
function bubble(mine = false) {
  $("#welcome").hidden = true;
  $("#thread").hidden = false;
  const el = document.createElement("div");
  el.className = "msg" + (mine ? " mine" : "");
  el.innerHTML =
    (mine ? "" : '<img src="/static/genie.svg" alt="Genie">') + "<div></div>";
  $("#thread").append(el);
  return el.lastChild;
}
function scroll() {
  feed.scrollTop = feed.scrollHeight;
}
function renderChoices(el, data) {
  const block = document.createElement("div");
  block.className = "picker";
  if (data.options?.length) {
    const list = document.createElement("ol");
    list.className = "option-list";
    data.options.forEach((dish, index) => {
      const card = document.createElement("li");
      card.className = "choice";
      card.dataset.dish = dish.id;
      const info = document.createElement("div");
      info.innerHTML =
        "<strong>" +
        esc(dish.name) +
        "</strong><small>" +
        esc(dish.restaurant_name) +
        " · ★ " +
        dish.rating.toFixed(1) +
        "</small><small>" +
        label(dish.veg_type) +
        (dish.jain_friendly ? " · Jain" : "") +
        " · Spice " +
        dish.spice_level +
        "/5 · " +
        dish.eta_minutes +
        " min</small>";
      if (dish.allergens.length) {
        const note = document.createElement("small");
        note.className = "allergens";
        note.textContent =
          "Contains " +
          dish.allergens.map((a) => a.replaceAll("_", " ")).join(", ");
        info.append(note);
      }
      card.innerHTML = '<span class="rank">' + (index + 1) + "</span>";
      card.append(info);
      const select = document.createElement("div");
      select.className = "pick";
      select.innerHTML = "<strong>" + money(dish.price) + "</strong>";
      if (dish.action === "switch") {
        select.innerHTML += "<small>New cart needed</small>";
      } else {
        const button = document.createElement("button");
        button.dataset.prompt =
          (dish.action === "swap" ? "Replace with " : "Add ") + dish.id;
        button.textContent = dish.action === "swap" ? "Swap" : "Add";
        button.dataset.title =
          button.textContent +
          " · " +
          dish.name +
          " from " +
          dish.restaurant_name;
        button.setAttribute("aria-label", button.dataset.title);
        select.append(button);
      }
      card.append(select);
      list.append(card);
    });
    block.append(list);
  }
  const controls = document.createElement("div");
  controls.className = "actions";
  if (data.more)
    controls.innerHTML +=
      '<button class="pill" data-prompt="Show more options">More options (' +
      data.remaining +
      ")</button>";
  if (data.restart)
    controls.innerHTML +=
      '<button class="pill" data-prompt="First page">First page</button>';
  if (data.reset || data.options || data.restart)
    controls.innerHTML +=
      '<button class="pill" data-prompt="Browse all">Browse all</button>';
  block.append(controls);
  el.append(block);
}

function clearActions() {
  document.querySelectorAll(".choice button").forEach((el) => el.remove());
  document.querySelectorAll(".actions").forEach((el) => el.remove());
}
async function send(text, title) {
  if (!text.trim() || busy || !profile) return;
  busy = true;
  $("#toast").hidden = true;
  dialog.close();
  $("aside").classList.remove("open");
  const oldOptions = [
    ...document.querySelectorAll(".choice button, .picker .actions"),
  ];
  document
    .querySelectorAll(".actions:not(.picker .actions)")
    .forEach((el) => el.remove());
  oldOptions.forEach((el) => (el.hidden = true));
  input.value = "";
  input.style.height = "auto";
  $("#send").disabled = true;
  bubble(true).textContent = title || text;
  const el = bubble();
  el.innerHTML =
    '<details class="trace"><summary>Checking…</summary></details><div></div>';
  const trace = el.firstChild,
    reply = el.lastChild;
  scroll();
  let count = 0,
    finished = false;
  try {
    for await (const [kind, data] of events(await api("chat", { text }))) {
      if (kind === "tool") {
        const step = document.createElement("div");
        step.textContent =
          ++count +
          ". " +
          label(data.name) +
          (Object.keys(data.args).length ? " · " : "") +
          Object.entries(data.args)
            .filter(([k, v]) => v !== "" && (!Array.isArray(v) || v.length))
            .map(([k, v]) => k.replaceAll("_", " ") + " " + v)
            .join(", ");
        trace.append(step);
        trace.firstChild.textContent = label(data.name) + "…";
      }
      if (kind === "delta") reply.textContent += data;
      if (kind === "error") throw Error(data);
      if (kind === "done") {
        finished = true;
        const needsChoice =
          data.keep_options ||
          (data.kind === "clarify" &&
            /numbered option|Which option would/.test(data.text));
        oldOptions.forEach((el) => {
          if (needsChoice) el.hidden = false;
          else el.remove();
        });
        if (data.inference) {
          const model = document.createElement("div");
          model.textContent = "Interpreted with " + data.inference.model;
          trace.prepend(model);
          trace.insertBefore(trace.querySelector("summary"), model);
        }
        trace.hidden = !count && !data.inference;
        trace.firstChild.textContent =
          count + " tool call" + (count === 1 ? "" : "s");
        if (["preview", "reconfirm"].includes(data.kind))
          el.insertAdjacentHTML(
            "beforeend",
            '<div class="actions"><button class="primary" data-prompt="Yes">' +
              (data.kind === "preview"
                ? "Yes, place order"
                : "Yes, confirm amount") +
              '</button><button data-prompt="No">No, thanks</button></div>',
          );
        if (data.options || data.reset || data.restart) renderChoices(el, data);
        if (data.kind === "switch")
          el.insertAdjacentHTML(
            "beforeend",
            '<div class="actions"><button class="primary" data-prompt="Replace cart">Replace cart</button><button data-prompt="No">Keep cart</button></div>',
          );
        if (data.kind === "location") {
          const city = document.createElement("button");
          city.dataset.action = "profile";
          city.dataset.city = data.city;
          city.textContent = "Set address in " + data.city;
          el.append(city);
        }
        if (voiceTurn) {
          playPrompt(data.kind);
          const replay = document.createElement("button");
          replay.dataset.action = "listen";
          replay.dataset.clip = data.kind;
          replay.textContent = "Replay voice prompt";
          el.append(replay);
        }
        voiceTurn = false;
        if (data.kind === "placed" || data.kind === "history")
          el.insertAdjacentHTML(
            "beforeend",
            '<button data-action="orders">View orders</button>',
          );
      }
      scroll();
    }
    if (!finished)
      throw Error(
        "Connection interrupted. Review your cart and orders before trying again.",
      );
  } catch (e) {
    reply.textContent = e.message;
    trace.hidden = !count;
  } finally {
    try {
      const [latest, history] = await Promise.all([api("cart"), api("orders")]);
      if (latest.revision >= cart.revision) renderCart(latest);
      orders = history;
    } catch (err) {
      toast(err.message);
    }
    busy = false;
    $("#send").disabled = false;
    if (el.querySelector(".picker") && el.offsetHeight > feed.clientHeight - 20)
      feed.scrollTop +=
        el.getBoundingClientRect().top - feed.getBoundingClientRect().top - 10;
    else scroll();
  }
}
document.addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = e.target,
    d = new FormData(f),
    values = Object.fromEntries(d);
  try {
    if (f.id === "composer") return await send(input.value);
    if (f.id === "profile") {
      delete values.avoid;
      values.allergens = d.getAll("avoid");
      for (const key of ["lat", "lng", "budget"])
        values[key] = values[key] === "" ? null : Number(values[key]);
      profile = await api("profile", values, "PUT");
      renderPrefs();
      renderCart(await api("cart"));
      dialog.close();
      clearActions();
      toast("Preferences saved");
      if (invitation) await sharedCart();
      return;
    }
    if (f.id === "signup") values.profile = profile;
    const session = await api(f.id, values);
    localStorage.twiggy = session.token;
    location.reload();
  } catch (err) {
    toast(err.message);
  }
});
input.oninput = () => {
  input.style.height = "auto";
  input.style.height = input.scrollHeight + "px";
};
input.onkeydown = (e) => {
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
    e.preventDefault();
    $("#composer").requestSubmit();
  }
};
document.addEventListener("click", async (e) => {
  const button = e.target.closest("button");
  if (!button || !profile) return;
  const { action, prompt, edit, q } = button.dataset;
  try {
    if (prompt) return await send(prompt, button.dataset.title);
    if (edit || action === "clear") {
      if (busy) return;
      const c = await (edit
        ? api("cart", {
            dish_id: edit,
            mode: "set",
            quantity: +q,
            expected_revision: cart.revision,
          })
        : api("cart", null, "DELETE"));
      renderCart(c);
      clearActions();
      return;
    }
    switch (action) {
      case "voice":
        dictate();
        break;
      case "listen":
        playPrompt(button.dataset.clip);
        break;
      case "invite": {
        const { invite } = await api("group", {});
        modal(
          "Invite friends",
          '<p>Anyone with this link can add dishes from this kitchen for 15 minutes, within your budget. You decide when to place the order. Editing your cart or profile closes the link.</p><input aria-label="Group link" id="groupLink" readonly><div class="row"><button class="primary" data-action="copy">Copy link</button><button data-action="revoke">Close link</button></div>',
        );
        $("#groupLink").value = location.origin + "/#group=" + invite;
        break;
      }
      case "copy":
        $("#groupLink").select();
        await navigator.clipboard.writeText($("#groupLink").value);
        button.textContent = "Copied";
        break;
      case "revoke":
        await api("group", null, "DELETE");
        dialog.close();
        toast("Invitation closed");
        break;
      case "join":
        await sharedCart(button.dataset.item, Number(button.dataset.revision));
        break;
      case "refresh":
        await sharedCart();
        break;
      case "profile":
        showProfile();
        if (button.dataset.city) {
          $('#profile [name="city"]').value = button.dataset.city;
          for (const key of ["lat", "lng", "address"])
            $('#profile [name="' + key + '"]').value = "";
        }
        break;
      case "account":
        auth();
        break;
      case "signup":
        auth(true);
        break;
      case "cart":
        $("aside").classList.add("open");
        break;
      case "closecart":
        $("aside").classList.remove("open");
        break;
      case "close":
        dialog.close();
        break;
      case "orders":
        orders = await api("orders");
        showOrders();
        break;
      case "logout":
        await api("logout", {});
        delete localStorage.twiggy;
        location.reload();
    }
  } catch (err) {
    toast(err.message);
  }
});
async function boot() {
  if (!token) token = localStorage.twiggy = (await api("eval/token", {})).token;
  try {
    ({ profile, email } = await api("profile"));
  } catch (err) {
    if (err.message === "Bearer token required") {
      delete localStorage.twiggy;
      location.reload();
      return;
    }
    throw err;
  }
  renderPrefs();
  renderCart(await api("cart"));
  orders = await api("orders");
  if (invitation) await sharedCart();
  for (;;) {
    try {
      for await (const [, state] of events(await api("events"))) {
        if (state.cart.revision > cart.revision) {
          if (!busy) clearActions();
          renderCart(state.cart);
        }
        for (const o of state.orders) {
          const prior = orders.find((x) => x.order_id === o.order_id);
          if (prior && prior.status !== o.status) {
            bubble().textContent =
              o.cart.restaurant_name + " · " + label(o.status);
            scroll();
          }
        }
        orders = state.orders;
        if (dialog.open && $("#modal h2").textContent === "Your orders")
          showOrders();
      }
    } catch (err) {
      if (err.message === "Bearer token required") {
        location.reload();
        return;
      }
    }
    await new Promise((resolve) => setTimeout(resolve, 2500));
  }
}
const invitation = new URLSearchParams(location.hash.slice(1)).get("group");
async function sharedCart(dish_id, revision) {
  try {
    const g = await api("group/visit", {
      invite: invitation,
      dish_id,
      revision,
    });
    modal(
      "Group order",
      "<h3>" +
        esc(g.restaurant) +
        " · " +
        esc(g.city) +
        "</h3><p>" +
        (dish_id ? "Added to the host’s cart. " : "") +
        "Group total " +
        money(g.total) +
        '. Only the host can check out.</p><p>Your preferences and the host’s restrictions apply to your picks. Check the listed allergens before adding.</p><div class="row"><button data-action="profile">My preferences</button><button data-action="refresh">Refresh</button></div>' +
        (g.dishes
          .map(
            (d) =>
              '<div class="past"><strong>' +
              esc(d.name) +
              " · " +
              money(d.price) +
              '</strong><div class="row"><small>' +
              label(d.veg_type) +
              " · " +
              (d.allergens.map(label).join(", ") || "No listed allergens") +
              '</small><div class="push"></div><button data-action="join" data-revision="' +
              g.revision +
              '" data-item="' +
              d.id +
              '">Add</button></div></div>',
          )
          .join("") || "<p>No more matching dishes within budget.</p>"),
    );
  } catch (err) {
    modal(
      "Group order",
      "<p>" +
        esc(err.message) +
        '</p><button data-action="refresh">Refresh</button>',
    );
  }
}
let voiceTurn = false,
  recording,
  spoken;
function playPrompt(kind) {
  const clip = [
    "suggestion",
    "preview",
    "reconfirm",
    "placed",
    "clarify",
  ].includes(kind)
    ? kind
    : "notice";
  spoken?.pause();
  spoken = new Audio("/static/" + clip + ".mp3");
  spoken
    .play()
    .catch(() => toast("Audio unavailable. Read the reply in chat."));
}
function dictate() {
  const Recognition =
    window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!Recognition)
    return toast(
      "Voice input needs a browser with speech recognition. You can still type.",
    );
  if (recording) return recording.stop();
  spoken?.pause();
  const mic = $("#voice");
  recording = new Recognition();
  recording.lang = "en-IN";
  recording.onresult = (event) => {
    input.value = event.results[0][0].transcript;
    input.oninput();
    input.focus();
    voiceTurn = true;
    toast("Check your message and press Send");
  };
  recording.onerror = () =>
    toast("Couldn’t hear you. Check microphone access or type instead.");
  recording.onend = () => {
    mic.classList.remove("recording");
    recording = null;
  };
  mic.classList.add("recording");
  recording.start();
  toast("Listening…");
}
boot().catch((err) => toast(err.message));
