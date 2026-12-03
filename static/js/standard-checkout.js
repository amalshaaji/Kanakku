(() => {
  const form = document.getElementById('standard-checkout');
  if (!form) return;
  const pay = document.getElementById('standard-pay');
  const retry = document.getElementById('standard-verify');
  const message = document.getElementById('standard-message');
  const config = JSON.parse(document.getElementById('standard-config').textContent);
  // Reuse this attempt after dismiss/failure, avoiding duplicate orders.
  const storageKey = config.storage_key;
  let attempt = sessionStorage.getItem(storageKey) || crypto.randomUUID();
  sessionStorage.setItem(storageKey, attempt);
  let pending = null;
  async function post(url, data) {
    const response = await fetch(url, {
      method: 'POST', credentials: 'same-origin',
      headers: {'Content-Type': 'application/json', 'X-CSRFToken': form.querySelector('[name=csrfmiddlewaretoken]').value},
      body: JSON.stringify(data),
    });
    const body = await response.json();
    if (!response.ok) throw new Error(body.error || 'Payment request failed.');
    return body;
  }
  async function verify() {
    retry.disabled = true;
    try {
      const result = await post(form.dataset.verifyUrl, pending);
      pay.disabled = true;
      retry.hidden = result.paid;
      message.textContent = result.paid
        ? 'Payment verified and captured. This one-time payment does not activate a subscription.'
        : 'Signature verified. Payment capture is pending. Do not pay again; retry verification.';
      if (result.paid) sessionStorage.removeItem(storageKey);
    } catch (error) {
      message.textContent = error.message + ' Do not pay again; retry verification.';
      retry.hidden = false;
    } finally { retry.disabled = false; }
  }
  retry.addEventListener('click', verify);
  form.addEventListener('submit', async event => {
    event.preventDefault();
    pay.disabled = true;
    message.textContent = 'Preparing secure checkout…';
    try {
      if (!window.Razorpay) throw new Error('Razorpay could not load. Check your connection and reload.');
      const order = await post(form.dataset.createUrl, {attempt_id: attempt});
      const modal = new window.Razorpay({
        key: config.key, name: config.name, ...order,
        handler: async response => {
          pending = response;
          retry.hidden = false;
          await verify();
        },
        modal: {ondismiss: () => {
          if (!pending) {
            message.textContent = 'Checkout closed. If you authorised payment, contact support before trying again.';
            pay.disabled = false;
          }
        }},
      });
      modal.on('payment.failed', () => {
        message.textContent = 'Payment failed. Check its status before retrying.';
        if (!pending) pay.disabled = false;
      });
      modal.open();
    } catch (error) {
      message.textContent = error.message;
      pay.disabled = false;
    }
  });
})();
