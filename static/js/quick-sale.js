(() => {
  const form = document.querySelector("[data-quick-sale]");
  if (!form) return;
  const cartField = form.querySelector('[name="cart"]');
  const search = document.getElementById("quick-sale-search");
  const cartRoot = document.getElementById("quick-sale-cart");
  const submit = document.getElementById("quick-sale-submit");
  const rows = new Map();
  const money = (amount) => `INR ${Number(amount || 0).toLocaleString("en-IN", {minimumFractionDigits: 2, maximumFractionDigits: 2})}`;
  const customerMap = new Map(JSON.parse(document.getElementById("quick-sale-customers")?.textContent || "[]").map((row) => [row.id, row]));

  function update() {
    const payload = [...rows.values()].map(({item, quantity}) => ({item_id: item.id, quantity: String(quantity)}));
    cartField.value = JSON.stringify(payload);
    cartRoot.replaceChildren();
    let subtotal = 0;
    let tax = 0;
    for (const {item, quantity} of rows.values()) {
      const gross = Number(item.price) * Number(quantity);
      const itemTax = gross * Number(item.rate) / 100;
      subtotal += gross;
      tax += itemTax;
      const row = document.createElement("div");
      row.className = "quick-sale-cart-row";
      const details = document.createElement("div");
      const name = document.createElement("strong");
      name.textContent = item.name;
      const info = document.createElement("small");
      info.textContent = `${quantity} ${item.unit} × ${money(item.price)}`;
      details.append(name, info);
      const actions = document.createElement("div");
      actions.className = "quick-sale-cart-actions";
      const quantityInput = document.createElement("input");
      quantityInput.type = "number";
      quantityInput.min = "0.0001";
      quantityInput.step = "0.0001";
      quantityInput.value = quantity;
      quantityInput.setAttribute("aria-label", `Quantity for ${item.name}`);
      quantityInput.addEventListener("change", () => {
        const value = Number(quantityInput.value);
        if (!Number.isFinite(value) || value <= 0) rows.delete(item.id);
        else rows.set(item.id, {item, quantity: value});
        update();
      });
      const remove = document.createElement("button");
      remove.type = "button";
      remove.className = "quick-sale-remove";
      remove.textContent = "Remove";
      remove.setAttribute("aria-label", `Remove ${item.name}`);
      remove.addEventListener("click", () => { rows.delete(item.id); update(); });
      const amount = document.createElement("strong");
      amount.textContent = money(gross + itemTax);
      actions.append(quantityInput, remove);
      row.append(details, actions, amount);
      cartRoot.append(row);
    }
    if (!rows.size) {
      const empty = document.createElement("p");
      empty.className = "quick-sale-empty";
      empty.textContent = "Choose an item to start.";
      cartRoot.append(empty);
    }
    document.getElementById("quick-sale-count").textContent = `${rows.size} item${rows.size === 1 ? "" : "s"}`;
    document.getElementById("quick-sale-subtotal").textContent = money(subtotal);
    document.getElementById("quick-sale-tax").textContent = money(tax);
    document.getElementById("quick-sale-total").textContent = money(subtotal + tax);
    submit.disabled = rows.size === 0 || !form.querySelector('[name="customer"]').value;
  }

  document.querySelectorAll("[data-sale-item]").forEach((button) => {
    const item = {
      id: button.dataset.id,
      name: button.dataset.name,
      sku: button.dataset.sku,
      price: button.dataset.price,
      rate: button.dataset.rate,
      kind: button.dataset.kind,
      unit: button.dataset.unit,
    };
    button.addEventListener("click", () => {
      if (!rows.has(item.id)) rows.set(item.id, {item, quantity: 1});
      else rows.get(item.id).quantity += 1;
      update();
    });
  });

  search.addEventListener("input", () => {
    document.getElementById("quick-sale-scan-status").textContent = "";
    const query = search.value.trim().toLocaleLowerCase();
    document.querySelectorAll("[data-sale-item]").forEach((button) => {
      const haystack = `${button.dataset.name} ${button.dataset.sku}`.toLocaleLowerCase();
      button.hidden = Boolean(query) && !haystack.includes(query);
    });
  });

  search.addEventListener("keydown", (event) => {
    if (event.key !== "Enter" || event.isComposing) return;
    event.preventDefault();
    const query = search.value.trim().toLowerCase();
    if (!query) return;
    const match = [...document.querySelectorAll("[data-sale-item]")].find(
      (button) => button.dataset.sku.toLowerCase() === query
    );
    const status = document.getElementById("quick-sale-scan-status");
    if (!match) {
      status.textContent = "No exact SKU match. Select an item from the results.";
      return;
    }
    match.click();
    search.value = "";
    search.dispatchEvent(new Event("input"));
    status.textContent = `Added ${match.dataset.name} to the sale.`;
  });

  form.querySelector('[name="customer"]').addEventListener("change", (event) => {
    const customer = customerMap.get(event.target.value);
    if (customer) form.querySelector('[name="delivery_address"]').value = customer.address;
    update();
  });
  form.addEventListener("submit", () => {
    submit.disabled = true;
    submit.dataset.label = submit.textContent;
    submit.textContent = "Completing sale…";
  });
  if (cartField.value) {
    try {
      JSON.parse(cartField.value).forEach((row) => {
        const button = document.querySelector(`[data-sale-item][data-id="${CSS.escape(row.item_id)}"]`);
        if (button) rows.set(row.item_id, {item: {...button.dataset, id: button.dataset.id}, quantity: Number(row.quantity)});
      });
    } catch (_) { cartField.value = ""; }
  }
  update();
})();
