// Еврофондове: sortable and filterable tables and the "?" hints. Everything else is server HTML.
const num = (v, d = 1) => v == null ? 'няма данни'
  : v.toLocaleString('bg-BG', { minimumFractionDigits: d, maximumFractionDigits: d }).replace('-', '−');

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

// the "?" hints: on hover, on keyboard focus and on touch; Escape or the button closes; they stay on the screen
(() => {
  const data = JSON.parse(document.getElementById('help-data').textContent);
  const pop = document.createElement('div');
  pop.id = 'help-pop'; pop.className = 'help-pop'; pop.setAttribute('role', 'tooltip'); pop.hidden = true;
  document.body.append(pop);
  let owner = null, timer;
  const hide = () => { clearTimeout(timer); owner?.removeAttribute('aria-describedby'); owner = null; pop.hidden = true; };
  const place = () => {
    if (!owner) return;
    const a = owner.getBoundingClientRect(), p = pop.getBoundingClientRect();
    pop.style.left = `${Math.max(8, Math.min(a.left, document.documentElement.clientWidth - p.width - 8))}px`;
    pop.style.top = `${a.bottom + 8 + p.height <= innerHeight ? a.bottom + 8 : Math.max(8, a.top - p.height - 8)}px`;
  };
  const show = (b) => {
    clearTimeout(timer);
    const h = data[b.dataset.help];
    if (!h) return;
    pop.replaceChildren();
    const close = document.createElement('button'); close.type = 'button'; close.textContent = 'Затвори'; close.onclick = hide;
    const title = document.createElement('strong'); title.textContent = h.title;
    pop.append(close, title);
    for (const text of [h.text, h.example]) { const p = document.createElement('p'); p.textContent = text; pop.append(p); }
    const link = document.createElement('a'); link.textContent = 'Източник ↗'; link.href = h.source; link.rel = 'noopener';
    pop.append(link);
    owner = b; pop.hidden = false; b.setAttribute('aria-describedby', pop.id); place();
  };
  const later = () => { clearTimeout(timer); timer = setTimeout(hide, 200); };
  document.querySelectorAll('.help-trigger').forEach((b) => {
    b.addEventListener('mouseenter', () => show(b)); b.addEventListener('mouseleave', later);
    b.addEventListener('focus', () => show(b)); b.addEventListener('click', (e) => { e.preventDefault(); e.stopPropagation(); show(b); });
    b.addEventListener('blur', (e) => { if (!pop.contains(e.relatedTarget)) later(); });
  });
  pop.addEventListener('mouseenter', () => clearTimeout(timer)); pop.addEventListener('mouseleave', later);
  addEventListener('keydown', (e) => { if (e.key === 'Escape') hide(); });
  addEventListener('pointerdown', (e) => { if (owner && !pop.contains(e.target) && !e.target.closest('.help-trigger')) hide(); });
  addEventListener('resize', place); addEventListener('scroll', place, true);
})();
