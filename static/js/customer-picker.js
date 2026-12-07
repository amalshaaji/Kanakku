(function () {
  const picker = document.querySelector("[data-customer-picker]");
  if (!picker) return;
  const source = picker.querySelector("select[data-customer-source]");
  const input = picker.querySelector("#invoice-customer-search");
  const list = picker.querySelector("#invoice-customer-options");
  if (!source || !input || !list) return;

  const optionsByLabel = new Map();
  [...source.options].filter((option) => option.value).forEach((option) => {
    let label = option.text.trim();
    if (optionsByLabel.has(label)) label = `${label} · ${option.value.slice(-4)}`;
    optionsByLabel.set(label, option.value);
    const suggestion = document.createElement("option");
    suggestion.value = label;
    list.appendChild(suggestion);
  });

  const selected = source.options[source.selectedIndex];
  if (selected && selected.value) input.value = selected.text.trim();

  picker.classList.add("has-customer-search");
  input.hidden = false;
  source.removeAttribute("required");
  source.setAttribute("aria-hidden", "true");
  source.tabIndex = -1;

  function syncSelection() {
    const id = optionsByLabel.get(input.value.trim());
    source.value = id || "";
    input.setCustomValidity(id || !input.value.trim() ? "" : "Choose a customer from the suggestions.");
    source.dispatchEvent(new Event("change", { bubbles: true }));
  }

  input.addEventListener("input", syncSelection);
  input.addEventListener("change", syncSelection);
  input.addEventListener("blur", syncSelection);
})();
