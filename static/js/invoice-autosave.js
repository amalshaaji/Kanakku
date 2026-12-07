(function () {
  const form = document.querySelector("[data-draft-autosave]");
  if (!form) return;
  const status = document.querySelector("[data-draft-save-status]");
  let timer = 0;
  let saving = false;
  let changedWhileSaving = false;
  let lastSaved = "";

  const snapshot = () => new URLSearchParams(new FormData(form)).toString();
  const show = (message) => { if (status) status.textContent = message; };
  const uuid = () => crypto.randomUUID();

  async function save() {
    if (saving) { changedWhileSaving = true; return; }
    const body = snapshot();
    if (body === lastSaved) return;
    const customer = form.querySelector('[name="customer"]')?.value;
    const lines = [...form.querySelectorAll('[name$="-item"]')].some((item) => item.value);
    const required = ["issue_date", "due_date", "buyer_state", "place_of_supply", "supply_type", "delivery_address", "supported_supply"];
    const complete = Boolean(customer && lines) && required.every((name) => {
      const field = form.querySelector(`[name="${name}"]`);
      return field && (field.type === "checkbox" ? field.checked : Boolean(field.value));
    });
    if (!complete) {
      show("Add the required invoice details to save this draft.");
      return;
    }

    saving = true;
    changedWhileSaving = false;
    show("Saving draft…");
    const submit = form.querySelector('button[type="submit"]');
    if (submit) submit.disabled = true;
    try {
      const response = await fetch(form.action || window.location.href, {
        method: "POST", body: new FormData(form), credentials: "same-origin",
        headers: { "X-Requested-With": "XMLHttpRequest", Accept: "text/html" }
      });
      if (!response.ok) throw new Error("save_failed");
      if (response.redirected) {
        const savedUrl = new URL(response.url);
        const match = savedUrl.pathname.match(/\/sales\/invoices?\/([0-9a-f-]{36})\/?$/i) || savedUrl.pathname.match(/\/invoices\/([0-9a-f-]{36})\/?$/i);
        if (match) {
          const id = match[1];
          form.dataset.presenceId = id;
          form.dataset.presenceRecord = "";
          form.action = form.dataset.draftEditTemplate.replace("00000000-0000-0000-0000-000000000000", id);
          window.dispatchEvent(new Event("kanakku:draft-saved"));
        }
        const html = await response.text();
        const page = new DOMParser().parseFromString(html, "text/html");
        const revision = page.querySelector('input[name="revision"]')?.value;
        if (revision !== undefined && form.elements.revision) form.elements.revision.value = revision;
        if (form.elements.key) form.elements.key.value = uuid();
        lastSaved = snapshot();
        show("All changes saved");
      } else {
        lastSaved = snapshot();
        throw new Error("validation");
      }
    } catch (error) {
      if (error.message === "validation") show("Review the invoice details. The draft has not been saved yet.");
      else show(navigator.onLine ? "Couldn’t save yet. Your changes are still here; try again." : "Offline · changes stay here and will retry when you reconnect.");
    } finally {
      saving = false;
      if (submit) submit.disabled = false;
      if (changedWhileSaving || snapshot() !== lastSaved) window.setTimeout(save, 800);
    }
  }

  form.addEventListener("input", () => {
    show("Changes not saved yet");
    window.clearTimeout(timer);
    timer = window.setTimeout(save, 1200);
  });
  form.addEventListener("change", () => {
    show("Changes not saved yet");
    window.clearTimeout(timer);
    timer = window.setTimeout(save, 800);
  });
  form.addEventListener("submit", () => show("Saving draft…"));
})();
