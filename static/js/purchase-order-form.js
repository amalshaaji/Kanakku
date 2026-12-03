(() => {
  const button = document.getElementById('add-order-line');
  if (!button) return;
  const total = document.getElementById('id_lines-TOTAL_FORMS');
  const template = document.getElementById('empty-order-line');
  const target = document.getElementById('order-lines');
  const status = document.getElementById('order-line-status');
  button.disabled = Number(total.value) >= 100;
  button.addEventListener('click', () => {
    const index = Number(total.value);
    if (!Number.isInteger(index) || index < 0 || index >= 100) return;
    const fragment = template.content.cloneNode(true);
    for (const element of fragment.querySelectorAll('*')) {
      for (const attribute of ['id', 'name', 'for', 'aria-describedby']) {
        if (element.hasAttribute(attribute)) {
          element.setAttribute(attribute, element.getAttribute(attribute).replaceAll('__prefix__', String(index)));
        }
      }
    }
    target.appendChild(fragment);
    total.value = String(index + 1);
    button.disabled = index + 1 >= 100;
    target.lastElementChild.querySelector('select, input')?.focus();
    status.textContent = `Added order line ${index + 1}. Up to 100 lines.`;
  });
})();
