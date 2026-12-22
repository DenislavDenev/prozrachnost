// choosing an oblast limits the municipalities at once and drops the old one
(() => {
  const oblast = document.getElementById('f-oblast'), town = document.getElementById('f-obshtina');
  if (!oblast || !town) return;
  oblast.addEventListener('change', () => {
    town.value = '';
    for (const o of town.options) if (o.value) o.hidden = o.disabled = o.dataset.oblast !== oblast.value;
  });
})();
