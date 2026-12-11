// ShopLite front end. Plain JavaScript: every page calls the JSON API.
(function () {
  "use strict";

  const $ = (sel) => document.querySelector(sel);
  const money = (cents) => "$" + (cents / 100).toFixed(2);
  const loggedIn = document.body.dataset.loggedIn === "true";

  async function api(path, options = {}) {
    const headers = Object.assign({ "Content-Type": "application/json" }, options.headers || {});
    const res = await fetch(path, Object.assign({}, options, { headers, credentials: "same-origin" }));
    let data = null;
    if (res.status !== 204) {
      try { data = await res.json(); } catch (e) { data = null; }
    }
    return { ok: res.ok, status: res.status, data };
  }

  function errorMessage(res, fallback) {
    return (res.data && res.data.error && res.data.error.message) || fallback;
  }

  function show(el, text) { el.textContent = text; el.hidden = false; }
  function hide(el) { el.hidden = true; el.textContent = ""; }

  let toastTimer = null;
  function toast(text) {
    const el = $("#toast");
    show(el, text);
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => hide(el), 3000);
  }

  // Only follow "next" when it is a path on this site.
  function safeNext(fallback) {
    const next = new URLSearchParams(location.search).get("next");
    return next && next.startsWith("/") && !next.startsWith("//") ? next : fallback;
  }

  function newKey() {
    if (window.crypto && crypto.randomUUID) return crypto.randomUUID();
    return Date.now().toString(36) + Math.random().toString(36).slice(2);
  }

  async function refreshBadge(cart) {
    const badge = document.querySelector('[data-testid="cart-count"]');
    if (!loggedIn) { badge.textContent = "0"; return; }
    if (!cart) {
      const res = await api("/api/cart");
      if (!res.ok) return;
      cart = res.data;
    }
    badge.textContent = String(cart.item_count);
  }

  async function addToCart(productId, qty) {
    if (!loggedIn) {
      location.href = "/login?next=" + encodeURIComponent(location.pathname + location.search);
      return { ok: false, status: 401 };
    }
    const cart = await api("/api/cart");
    const line = cart.ok ? cart.data.items.find((i) => i.product_id === productId) : null;
    const res = await api("/api/cart/items/" + productId, {
      method: "PUT",
      body: JSON.stringify({ qty: (line ? line.qty : 0) + qty }),
    });
    if (res.ok) { refreshBadge(res.data); toast("Added to cart"); }
    return res;
  }

  // ------------------------------------------------------------ pages

  async function catalogPage() {
    const form = $("#filters"), list = $("#products"), count = document.querySelector('[data-testid="result-count"]');
    const params = new URLSearchParams(location.search);
    $("#search").value = params.get("q") || "";
    $("#sort").value = params.get("sort") || "name";

    const cats = await api("/api/categories");
    for (const c of (cats.ok ? cats.data.items : [])) {
      const opt = document.createElement("option");
      opt.value = c; opt.textContent = c;
      $("#category").appendChild(opt);
    }
    $("#category").value = params.get("category") || "";

    let latest = 0; // ignore answers to older searches
    async function load() {
      const mine = ++latest;
      list.setAttribute("aria-busy", "true");
      const query = new URLSearchParams({ q: $("#search").value, category: $("#category").value, sort: $("#sort").value });
      history.replaceState(null, "", "/?" + query.toString());
      const res = await api("/api/products?" + query.toString());
      if (mine !== latest) return;
      list.replaceChildren();
      const items = res.ok ? res.data.items : [];
      for (const p of items) {
        const li = document.createElement("li");
        li.className = "card product";
        li.setAttribute("data-testid", "product-card");
        li.innerHTML = '<h3><a></a></h3><p class="muted cat"></p><p class="price" data-testid="price"></p><button type="button"></button>';
        li.querySelector("a").href = "/product/" + p.id;
        li.querySelector("a").textContent = p.name;
        li.querySelector(".cat").textContent = p.category;
        li.querySelector(".price").textContent = money(p.price_cents);
        const btn = li.querySelector("button");
        btn.textContent = p.stock > 0 ? "Add to cart" : "Out of stock";
        btn.disabled = p.stock === 0;
        btn.setAttribute("aria-label", "Add " + p.name + " to cart");
        btn.addEventListener("click", () => addToCart(p.id, 1));
        list.appendChild(li);
      }
      $("#no-results").hidden = items.length > 0;
      count.textContent = (res.ok ? res.data.total : 0) + " products";
      list.setAttribute("aria-busy", "false");
    }
    form.addEventListener("submit", (e) => { e.preventDefault(); load(); });
    $("#category").addEventListener("change", load);
    $("#sort").addEventListener("change", load);
    await load();
  }

  function loginPage() {
    const form = $("#login-form"), err = $("#login-error");
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      hide(err);
      const res = await api("/api/auth/login", {
        method: "POST",
        body: JSON.stringify({ email: $("#email").value, password: $("#password").value }),
      });
      if (res.ok) location.href = safeNext("/");
      else show(err, errorMessage(res, "Could not log in."));
    });
  }

  function registerPage() {
    const form = $("#register-form"), err = $("#register-error");
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      hide(err);
      const body = { name: $("#name").value, email: $("#email").value, password: $("#password").value };
      const res = await api("/api/auth/register", { method: "POST", body: JSON.stringify(body) });
      if (!res.ok) {
        const fields = (res.data && res.data.error && res.data.error.details.fields) || {};
        if (fields.password) show(err, "Password must be at least 8 characters.");
        else if (fields.email) show(err, "Please enter a valid email address.");
        else show(err, errorMessage(res, "Could not create the account."));
        return;
      }
      await api("/api/auth/login", { method: "POST", body: JSON.stringify({ email: body.email, password: body.password }) });
      location.href = "/";
    });
  }

  async function productPage() {
    const box = $("#product"), id = Number(box.dataset.productId), err = $("#product-error");
    const res = await api("/api/products/" + id);
    if (!res.ok) {
      $("#product-name").textContent = "Product not found";
      $("#add-to-cart").disabled = true;
      box.setAttribute("aria-busy", "false");
      return;
    }
    const p = res.data;
    document.title = p.name + " · ShopLite";
    $("#product-name").textContent = p.name;
    $("#product-category").textContent = p.category;
    $("#product-description").textContent = p.description;
    document.querySelector('[data-testid="product-price"]').textContent = money(p.price_cents);
    document.querySelector('[data-testid="stock"]').textContent = p.stock > 0 ? "In stock (" + p.stock + ")" : "Out of stock";
    $("#add-to-cart").disabled = p.stock === 0;
    box.setAttribute("aria-busy", "false");

    $("#add-to-cart").addEventListener("click", async () => {
      hide(err);
      const qty = parseInt($("#qty").value, 10);
      if (!Number.isInteger(qty) || qty < 1) { show(err, "Enter a quantity of 1 or more."); return; }
      const r = await addToCart(p.id, qty);
      if (!r.ok && r.status !== 401) show(err, errorMessage(r, "Could not add to cart."));
    });

    // Recommendations arrive later than the rest of the page.
    const recs = await api("/api/recommendations?product_id=" + id);
    const list = $("#recs");
    for (const r of (recs.ok ? recs.data.items : [])) {
      const li = document.createElement("li");
      li.className = "card";
      li.setAttribute("data-testid", "rec-item");
      const a = document.createElement("a");
      a.href = "/product/" + r.id; a.textContent = r.name;
      li.appendChild(a);
      list.appendChild(li);
    }
    $("#recs-loading").hidden = true;
  }

  async function cartPage() {
    const tbody = $("#cart-items"), promoErr = $("#promo-error"), checkoutErr = $("#checkout-error");
    let promo = null;               // {code, percent_off} once applied
    const idempotencyKey = newKey(); // one key per visit: a double click cannot place two orders

    function render(cart) {
      refreshBadge(cart);
      const empty = cart.items.length === 0;
      $("#cart-empty").hidden = !empty;
      $("#cart-table").hidden = empty;
      $("#summary").hidden = empty;
      tbody.replaceChildren();
      for (const item of cart.items) {
        const tr = document.createElement("tr");
        tr.setAttribute("data-testid", "cart-row");
        tr.innerHTML = '<td class="name"></td><td></td><td><input type="number" min="0" max="99"></td><td class="line"></td><td><button type="button" class="link"></button></td>';
        tr.children[0].textContent = item.name;
        tr.children[1].textContent = money(item.price_cents);
        const input = tr.querySelector("input");
        input.value = item.qty;
        input.setAttribute("aria-label", "Quantity for " + item.name);
        input.addEventListener("change", async () => {
          hide(checkoutErr);
          const res = await api("/api/cart/items/" + item.product_id, { method: "PUT", body: JSON.stringify({ qty: parseInt(input.value, 10) || 0 }) });
          if (res.ok) render(res.data);
          else { show(checkoutErr, errorMessage(res, "Could not update the cart.")); input.value = item.qty; }
        });
        tr.children[3].textContent = money(item.line_total_cents);
        const remove = tr.querySelector("button");
        remove.textContent = "Remove";
        remove.setAttribute("aria-label", "Remove " + item.name);
        remove.addEventListener("click", async () => {
          const res = await api("/api/cart/items/" + item.product_id, { method: "DELETE" });
          if (res.ok) render(res.data);
        });
        tbody.appendChild(tr);
      }
      const discount = promo ? Math.floor(cart.subtotal_cents * promo.percent_off / 100) : 0;
      document.querySelector('[data-testid="subtotal"]').textContent = money(cart.subtotal_cents);
      document.querySelector('[data-testid="discount"]').textContent = money(discount);
      document.querySelector('[data-testid="total"]').textContent = money(cart.subtotal_cents - discount);
      currentCart = cart;
    }

    let currentCart = null;
    const res = await api("/api/cart");
    if (res.ok) render(res.data);

    $("#promo-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      hide(promoErr);
      const code = $("#promo").value.trim();
      if (!code) return;
      const r = await api("/api/promo/" + encodeURIComponent(code));
      if (r.ok) { promo = r.data; toast("Promo " + promo.code + " applied"); }
      else { promo = null; show(promoErr, errorMessage(r, "This promo code is not valid.")); }
      render(currentCart);
    });

    $("#checkout").addEventListener("click", async () => {
      const btn = $("#checkout");
      hide(checkoutErr);
      btn.disabled = true;
      const r = await api("/api/orders", {
        method: "POST",
        headers: { "Idempotency-Key": idempotencyKey },
        body: JSON.stringify({ promo_code: promo ? promo.code : null }),
      });
      if (r.ok) { location.href = "/orders/" + r.data.id + "?placed=1"; return; }
      btn.disabled = false;
      if (r.status === 409 && r.data.error.details.items) {
        const names = r.data.error.details.items.map((i) => i.name + " (" + i.available + " left)").join(", ");
        show(checkoutErr, "Not enough stock: " + names + ".");
      } else {
        show(checkoutErr, errorMessage(r, "Could not place the order."));
      }
    });
  }

  async function ordersPage() {
    const res = await api("/api/orders");
    const items = res.ok ? res.data.items : [];
    $("#orders-empty").hidden = items.length > 0;
    for (const o of items) {
      const li = document.createElement("li");
      li.className = "card";
      li.setAttribute("data-testid", "order-row");
      const a = document.createElement("a");
      a.href = "/orders/" + o.id; a.textContent = "Order #" + o.id;
      const total = document.createElement("span");
      total.className = "price"; total.textContent = money(o.total_cents);
      const count = document.createElement("span");
      count.className = "muted"; count.textContent = o.items.reduce((n, i) => n + i.qty, 0) + " items";
      li.append(a, " ", count, " ", total);
      $("#orders").appendChild(li);
    }
  }

  async function orderPage() {
    const box = $("#order"), id = box.dataset.orderId;
    const res = await api("/api/orders/" + id);
    if (!res.ok) { $("#order-title").textContent = "Order not found"; return; }
    const o = res.data;
    $("#order-title").textContent = "Order #" + o.id;
    if (new URLSearchParams(location.search).get("placed") === "1") $("#order-confirmation").hidden = false;
    for (const i of o.items) {
      const li = document.createElement("li");
      li.textContent = i.qty + " × " + i.name + " — " + money(i.price_cents * i.qty);
      $("#order-items").appendChild(li);
    }
    document.querySelector('[data-testid="order-subtotal"]').textContent = money(o.subtotal_cents);
    document.querySelector('[data-testid="order-discount"]').textContent = money(o.discount_cents);
    document.querySelector('[data-testid="order-total"]').textContent = money(o.total_cents);
  }

  // ------------------------------------------------------------ start

  const logout = $("#logout");
  if (logout) logout.addEventListener("click", async () => {
    await api("/api/auth/logout", { method: "POST" });
    location.href = "/";
  });

  const pages = { catalog: catalogPage, login: loginPage, register: registerPage, product: productPage,
                  cart: cartPage, orders: ordersPage, order: orderPage };
  const run = pages[document.body.dataset.page];
  if (loggedIn && document.body.dataset.page !== "cart") refreshBadge();
  if (run) {
    Promise.resolve(run()).finally(() => { document.body.dataset.ready = "true"; });
  }
})();
