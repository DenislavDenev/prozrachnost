// Декларации: sortable and filterable tables. Everything else is server HTML.
// tables with the class sortable sort in the browser; a cell's data-v, when present, is its sort value
function sortable(t) {
  const ths = [...t.tHead.rows[0].cells], NUM = /^[−-]?\d[\d\s]*([.,]\d+)?$/;
  const key = (tr, i) => { const c = tr.cells[i], v = (c?.dataset.v ?? c?.textContent ?? '').trim();
    if (!v || v === 'няма данни') return null;
    return NUM.test(v) ? parseFloat(v.replace(/\s/g, '').replace('−', '-').replace(',', '.')) : v.toLowerCase(); };
  ths.forEach((th, i) => {
    const b = document.createElement('button'); b.type = 'button'; b.className = 'sort';
    b.append(...[...th.childNodes].filter((n) => !n.classList?.contains('help-trigger'))); th.prepend(b);
    th.setAttribute('aria-sort', 'none');
    b.onclick = () => {
      const dir = th.getAttribute('aria-sort') === 'descending' ? 'ascending' : 'descending';
      ths.forEach((x) => x.setAttribute('aria-sort', 'none')); th.setAttribute('aria-sort', dir);
      const rows = [...t.tBodies[0].rows];
      rows.sort((a, z) => { const x = key(a, i), y = key(z, i);
        if (x === null || y === null) return (x === null) - (y === null);   // "няма данни" goes last either way
        const r = typeof x === 'number' && typeof y === 'number' ? x - y : String(x).localeCompare(String(y), 'bg');
        return dir === 'ascending' ? r : -r; });
      t.tBodies[0].append(...rows);
    };
  });
}
document.querySelectorAll('table.sortable').forEach(sortable);

// <input type=search data-filter="table id">: shows the rows with the text
document.querySelectorAll('input[data-filter]').forEach((inp) => {
  const t = document.getElementById(inp.dataset.filter);
  inp.addEventListener('input', () => {
    const s = inp.value.trim().toLowerCase();
    [...t.tBodies[0].rows].forEach((r) => { r.hidden = !!s && !r.textContent.toLowerCase().includes(s); });
  });
});
