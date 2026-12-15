(function () {
  const config = document.getElementById("kanakku-live-config");
  if (!config) return;

  const endpoint = config.dataset.endpoint;
  const statusNode = document.querySelector("[data-live-connection]");
  const toastRoot = document.getElementById("kanakku-live-toasts");
  let cursor = null;
  let delay = 10000;
  let wasOffline = false;
  const stockByItem = new Map();
  const stockByWarehouse = new Map();

  function setConnection(online) {
    if (!statusNode) return;
    statusNode.textContent = online ? (wasOffline ? "Back online · live updates restored" : "Live updates on") : "Offline · updates will retry";
    statusNode.dataset.state = online ? "online" : "offline";
    if (online) wasOffline = false;
  }

  function formatMoney(value, currency) {
    const amount = Number(value || 0);
    try {
      return new Intl.NumberFormat(undefined, { style: "currency", currency: currency || "INR", maximumFractionDigits: 2 }).format(amount);
    } catch (_) {
      return `${currency || "INR"} ${amount.toFixed(2)}`;
    }
  }

  function updateSnapshot(snapshot) {
    if (!snapshot) return;
    document.querySelectorAll('[data-live-snapshot="sales"]').forEach((node) => { node.textContent = formatMoney(snapshot.sales); });
    document.querySelectorAll('[data-live-snapshot="collected"]').forEach((node) => { node.textContent = formatMoney(snapshot.collected); });
    document.querySelectorAll('[data-live-snapshot="pending"]').forEach((node) => { node.textContent = formatMoney(snapshot.pending_amount); });
    document.querySelectorAll("[data-live-pending-count]").forEach((node) => { node.textContent = String(snapshot.pending_count || 0); });
  }

  function updateStock(stock) {
    if (!stock) return;
    stockByWarehouse.clear();
    stockByItem.clear();
    Object.entries(stock).forEach(([itemId, warehouses]) => {
      let totalQuantity = 0;
      let totalReorderPoint = 0;
      Object.entries(warehouses).forEach(([warehouseId, values]) => {
        const row = { quantity: Number(values.quantity || 0), reorderPoint: Number(values.reorder_point || 0) };
        stockByWarehouse.set(`${itemId}|${warehouseId}`, row);
        totalQuantity += row.quantity;
        totalReorderPoint += row.reorderPoint;
        renderStockRow(itemId, warehouseId, row);
      });
      stockByItem.set(itemId, { quantity: totalQuantity, reorderPoint: totalReorderPoint });
    });
    updateStockPickers();
  }

  function renderStockRow(itemId, warehouseId, values) {
    const quantity = values.quantity;
    const threshold = values.reorderPoint;
    document.querySelectorAll(`[data-live-stock-item="${CSS.escape(itemId)}"][data-stock-warehouse="${CSS.escape(warehouseId)}"]`).forEach((node) => {
      node.dataset.stockLevel = quantity <= 0 ? "out" : threshold > 0 && quantity <= threshold ? "low" : "healthy";
      node.setAttribute("aria-label", quantity <= 0 ? "Out of stock" : threshold > 0 && quantity <= threshold ? "Low stock" : "Healthy stock");
    });
    document.querySelectorAll(`[data-live-stock-quantity="${CSS.escape(itemId)}"][data-stock-warehouse="${CSS.escape(warehouseId)}"]`).forEach((node) => { node.textContent = String(quantity); });
    document.querySelectorAll(`[data-live-stock-alert="${CSS.escape(itemId)}"][data-stock-warehouse="${CSS.escape(warehouseId)}"]`).forEach((node) => {
      node.textContent = quantity <= 0 ? "Out of stock" : threshold > 0 && quantity <= threshold ? "Low stock" : "—";
    });
    document.querySelectorAll(`[data-live-quick-reorder="${CSS.escape(itemId)}"][data-stock-warehouse="${CSS.escape(warehouseId)}"]`).forEach((node) => { node.hidden = quantity > threshold; });
  }

  function updateStockPickers() {
    document.querySelectorAll("select[data-live-stock-picker]").forEach((select) => {
      const itemId = select.value;
      let indicator = select.parentElement.querySelector("[data-stock-picker-status]");
      if (!indicator) {
        indicator = document.createElement("span");
        indicator.dataset.stockPickerStatus = "";
        indicator.className = "stock-picker-status";
        select.insertAdjacentElement("afterend", indicator);
      }
      const values = stockByItem.get(itemId);
      if (!itemId || !values) {
        indicator.hidden = true;
        indicator.removeAttribute("data-level");
        return;
      }
      indicator.hidden = false;
      const level = values.quantity <= 0 ? "out" : values.reorderPoint > 0 && values.quantity <= values.reorderPoint ? "low" : "healthy";
      indicator.dataset.level = level;
      indicator.textContent = level === "out" ? "Out of stock" : level === "low" ? `Low stock · ${values.quantity}` : `In stock · ${values.quantity}`;
    });
  }

  function showToast(message) {
    if (!toastRoot) return;
    const toast = document.createElement("div");
    toast.className = "kanakku-live-toast";
    const text = document.createElement("span");
    text.textContent = message;
    const close = document.createElement("button");
    close.type = "button";
    close.className = "kanakku-live-toast-close";
    close.setAttribute("aria-label", "Dismiss notification");
    close.textContent = "×";
    close.addEventListener("click", () => toast.remove());
    toast.append(text, close);
    toastRoot.appendChild(toast);
    window.setTimeout(() => toast.remove(), 8000);
  }

  function updateInvoiceStatus(event) {
    const invoiceId = event.payload && event.payload.invoice_id ? String(event.payload.invoice_id) : String(event.object_id || "");
    if (!invoiceId) return;
    document.querySelectorAll("[data-live-invoice-status]").forEach((node) => {
      if (node.dataset.invoiceId !== invoiceId) return;
      node.textContent = event.payload.status || (event.kind === "payment.received" ? "Paid" : "Part-paid");
      node.dataset.liveStatus = (event.payload.status || "").toLowerCase().replaceAll(" ", "-");
    });
  }

  function handle(event) {
    if (event.kind === "payment.received") {
      updateInvoiceStatus(event);
      const p = event.payload || {};
      showToast(`${formatMoney(p.amount, p.currency)} received from ${p.customer || "a customer"}`);
    } else if (event.kind === "payment.reversed") {
      updateInvoiceStatus(event);
      showToast("A payment was reversed. Invoice balance updated.");
    } else if (event.kind === "invoice.public_viewed") {
      document.querySelectorAll("[data-live-invoice-viewed]").forEach((node) => {
        if (node.dataset.invoiceId !== String(event.payload.invoice_id || "")) return;
        node.textContent = "Viewed by customer · just now";
      });
    } else if (event.kind === "inventory.stock_changed") {
      const itemId = String(event.object_id);
      const warehouseId = String(event.payload.warehouse || "");
      const old = stockByWarehouse.get(`${itemId}|${warehouseId}`) || { quantity: 0, reorderPoint: 0 };
      const next = { quantity: Number(event.payload.quantity || 0), reorderPoint: Number(event.payload.reorder_point || 0) };
      const total = stockByItem.get(itemId) || { quantity: 0, reorderPoint: 0 };
      total.quantity += next.quantity - old.quantity;
      total.reorderPoint += next.reorderPoint - old.reorderPoint;
      stockByWarehouse.set(`${itemId}|${warehouseId}`, next);
      stockByItem.set(itemId, total);
      renderStockRow(itemId, warehouseId, next);
      updateStockPickers();
    }
  }

  document.querySelectorAll("[data-copy-share]").forEach((button) => {
    button.addEventListener("click", async () => {
      const field = document.querySelector("[data-share-url]");
      if (!field) return;
      try {
        await navigator.clipboard.writeText(field.value);
        button.textContent = "Copied";
        window.setTimeout(() => { button.textContent = "Copy link"; }, 1800);
      } catch (_) {
        field.focus();
        field.select();
        button.textContent = "Select and copy";
      }
    });
  });
  document.addEventListener("change", (event) => {
    if (event.target.matches("select[data-live-stock-picker]")) updateStockPickers();
  });

  async function poll() {
    let nextDelay = delay;
    try {
      const url = new URL(endpoint, window.location.origin);
      if (cursor !== null) url.searchParams.set("after", cursor);
      if (document.querySelector("[data-live-snapshot]")) url.searchParams.set("snapshot", "1");
      const wantsStock = Boolean(document.querySelector("[data-live-stock-item], select[data-live-stock-picker]"));
      if (wantsStock) url.searchParams.set("stock", "1");
      const response = await fetch(url, { credentials: "same-origin", headers: { Accept: "application/json" }, cache: "no-store" });
      if (response.status === 401 || response.redirected) {
        window.location.assign(response.url || "/accounts/login/");
        return;
      }
      if (!response.ok) throw new Error("Live updates unavailable");
      const data = await response.json();
      cursor = data.cursor;
      updateSnapshot(data.snapshot);
      if (wantsStock) updateStock(data.stock);
      // The snapshot already reflects stock movements committed before this poll.
      // Replaying older stock events can temporarily replace the latest quantity.
      (data.events || []).forEach((event) => {
        if (wantsStock && event.kind === "inventory.stock_changed") return;
        handle(event);
      });
      setConnection(true);
      delay = 10000;
    } catch (_) {
      wasOffline = true;
      setConnection(false);
      delay = Math.min(Math.max(delay * 2, 10000), 60000);
      nextDelay = delay;
    }
    window.setTimeout(poll, nextDelay);
  }

  poll();
})();
