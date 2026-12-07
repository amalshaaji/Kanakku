(function () {
  const config = document.getElementById("kanakku-live-config");
  const form = document.querySelector("[data-presence-record]");
  const viewer = document.querySelector("[data-presence-view]");
  const element = form || viewer;
  if (!config || !element) return;
  const endpoint = config.dataset.presenceEndpoint;
  const type = element.dataset.presenceType;
  if (!endpoint || !type) return;
  const token = element.querySelector("input[name=csrfmiddlewaretoken]")?.value || document.querySelector('input[name="csrfmiddlewaretoken"]')?.value || config.dataset.csrfToken;
  if (!token) return;

  let editing = false;
  let locked = false;
  const banner = document.querySelector("[data-presence-banner]");
  const submitButtons = form ? [...form.querySelectorAll('button[type="submit"]')] : [];

  function lockForm(value) {
    locked = value;
    submitButtons.forEach((button) => {
      button.disabled = value;
      button.setAttribute("aria-disabled", String(value));
    });
  }

  async function heartbeat() {
    const id = element.dataset.presenceId;
    if (!id) return;
    const body = new URLSearchParams({ object_type: type, object_id: id, editing: editing ? "1" : "0", viewing: "1" });
    try {
      const response = await fetch(endpoint, {
        method: "POST", credentials: "same-origin", headers: {
          "Content-Type": "application/x-www-form-urlencoded;charset=UTF-8",
          "X-CSRFToken": token, Accept: "application/json"
        }, body
      });
      if (!response.ok) return;
      const data = await response.json();
      const peers = data.editors || [];
      const viewers = data.viewers || [];
      if (banner) {
        banner.hidden = !peers.length && !viewers.length;
        banner.textContent = peers.length
          ? `${peers.join(", ")} ${peers.length === 1 ? "is" : "are"} currently editing this record.${form ? " Saving is paused while they finish." : ""}`
          : viewers.length ? `${viewers.join(", ")} ${viewers.length === 1 ? "is" : "are"} also viewing this record.` : "";
      }
      lockForm(Boolean(peers.length));
    } catch (_) {
      // Presence is advisory; the record's normal revision checks remain the save guard.
    }
  }

  form?.addEventListener("input", () => {
    if (locked) return;
    editing = true;
    heartbeat();
  });
  form?.addEventListener("change", () => {
    if (locked) return;
    editing = true;
    heartbeat();
  });
  window.addEventListener("pagehide", () => {
    const id = element.dataset.presenceId;
    if (!id) return;
    const body = new URLSearchParams({ object_type: type, object_id: id, viewing: "0", editing: "0" });
    fetch(endpoint, { method: "POST", credentials: "same-origin", keepalive: true, headers: { "Content-Type": "application/x-www-form-urlencoded;charset=UTF-8", "X-CSRFToken": token }, body });
  });
  heartbeat();
  window.setInterval(heartbeat, 12000);
  window.addEventListener("kanakku:draft-saved", heartbeat);
})();
