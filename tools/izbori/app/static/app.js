// Околна среда: charts from /api/series.json (ECharts, local), sortable and filterable tables, the "?" hints.
// Everything else is server HTML.
const MONTHS = ['януари', 'февруари', 'март', 'април', 'май', 'юни', 'юли', 'август', 'септември', 'октомври', 'ноември', 'декември'];
const PALETTE = ['#0b7a5e', '#121417', '#8a5cb8', '#c2587a', '#7a8b2c'];
const ZOOM_FROM = '2010';

const num = (v, d = 1) => v == null ? 'няма данни'
  : v.toLocaleString('bg-BG', { minimumFractionDigits: d, maximumFractionDigits: d }).replace('-', '−');
function period(t) {
  if (/^\d{4}-\d{2}$/.test(t)) return `${MONTHS[+t.slice(5) - 1]} ${t.slice(0, 4)}`;
  if (/^\d{4}-\d{2}-\d{2}$/.test(t)) return `${t.slice(8)}.${t.slice(5, 7)}.${t.slice(0, 4)}`;
  return t;
}
// days are written as day and month, months and years by the year on its first period
function axis(times) {
  if (times.length && times[0].length === 10) return { formatter: (t) => `${t.slice(8)}.${t.slice(5, 7)}`, hideOverlap: true };
  if (times.length && times[0].length === 7) return { formatter: (t) => `${t.slice(5)}.${t.slice(2, 4)}`, hideOverlap: true };
  return { hideOverlap: true };
}

async function drawChart(el) {
  const res = await fetch(el.dataset.src);
  if (!res.ok) { el.textContent = 'Няма данни.'; return; }
  const j = await res.json();
  const series = j.series.filter((s) => s.points.length);
  const old = echarts.getInstanceByDom(el);
  if (!series.length) { if (old) old.dispose(); el.textContent = 'Няма данни.'; return; }
  const d = +(el.dataset.digits ?? 1), bar = el.dataset.type === 'bar';
  const times = [...new Set(series.flatMap((s) => s.points.map((p) => p[0])))].sort();
  const byT = series.map((s) => new Map(s.points.map((p) => [p[0], p[1]])));
  let leg = el.previousElementSibling;
  if (!leg || !leg.classList.contains('legend')) { leg = document.createElement('div'); leg.className = 'legend'; el.before(leg); }
  leg.replaceChildren(...(series.length > 1 ? series.map((s, i) => {
    const item = document.createElement('span'), mark = document.createElement('i');
    mark.style.background = PALETTE[i % PALETTE.length]; item.append(mark, s.name); return item;
  }) : []));
  if (!old) el.textContent = '';
  const start = Math.max(0, times.indexOf(times.find((t) => t >= ZOOM_FROM))) / Math.max(1, times.length - 1) * 100;
  const chart = old || echarts.init(el, null, { renderer: 'svg' });
  chart.setOption({
    animation: false,
    textStyle: { fontFamily: 'Sofia Sans, sans-serif' },
    grid: { left: 8, right: 12, top: 12, bottom: 44, containLabel: true },
    tooltip: {
      trigger: 'axis', confine: true,
      formatter: (items) => `<b>${period(items[0].axisValue)}</b><br>` + items.map((it) =>
        `${it.marker}${it.seriesName}: <b>${num(byT[it.seriesIndex].get(it.axisValue) ?? null, d)}</b>`).join('<br>'),
    },
    xAxis: { type: 'category', data: times, boundaryGap: bar, axisLine: { lineStyle: { color: '#e1e4e8' } }, axisTick: { show: false },
      axisLabel: { color: '#69707a', ...axis(times) } },
    yAxis: { type: 'value', minInterval: d === 0 ? 1 : 0, scale: !bar, splitLine: { lineStyle: { color: '#eceef1' } },
      axisLabel: { color: '#69707a', formatter: (v) => num(v, Math.min(3, (String(v).split('.')[1] || '').length)) } },
    dataZoom: [{ type: 'slider', start, bottom: 8, height: 22, borderColor: '#e1e4e8', fillerColor: 'rgba(11,122,94,.08)',
      handleStyle: { color: '#0b7a5e' }, labelFormatter: (i) => period(times[i] || '') }],   // only the slider: an "inside" zoom takes the wheel and the finger from the page
    series: series.map((s, i) => ({
      name: s.name, type: bar ? 'bar' : 'line', color: PALETTE[i % PALETTE.length], showSymbol: times.length < 40,
      connectNulls: false, data: times.map((t) => byT[i].get(t) ?? null),
    })),
  }, true);
  if (!old) addEventListener('resize', () => echarts.getInstanceByDom(el)?.resize());
}
document.querySelectorAll('.chart[data-src]').forEach(drawChart);

// buttons that pick what one chart shows (green when on): data-for = the chart's id, data-param = the query parameter;
// at most three are on at once and the last one on stays on
document.querySelectorAll('.chips[data-for]').forEach((box) => {
  const el = document.getElementById(box.dataset.for);
  box.addEventListener('click', (e) => {
    const b = e.target.closest('button');
    if (!b) return;
    const on = b.getAttribute('aria-pressed') !== 'true';
    const pressed = [...box.querySelectorAll('[aria-pressed="true"]')];
    if (!on && pressed.length === 1) return;
    if (on && pressed.length === 3) pressed[0].setAttribute('aria-pressed', 'false');
    b.setAttribute('aria-pressed', on);
    const u = new URL(el.dataset.src, location.href);
    u.searchParams.set(box.dataset.param, [...box.querySelectorAll('[aria-pressed="true"]')].map((x) => x.value).join(box.dataset.sep || ','));
    el.dataset.src = u.pathname + u.search;
    drawChart(el);
  });
});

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

// a form that applies a choice at once; a new oblast clears the old municipality
document.querySelectorAll('form[data-auto]').forEach((form) => {
  form.addEventListener('change', (e) => {
    if (e.target.name === 'o' && form.elements.obsht) form.elements.obsht.value = '';
    if (e.target.name === 'e') for (const name of ['mir', 'party']) if (form.elements[name]) form.elements[name].value = '';
    form.requestSubmit();
  });
  form.addEventListener('submit', () => [...form.elements].forEach((x) => { if (x.name && !x.value) x.disabled = true; }));
});
addEventListener('pageshow', () => document.querySelectorAll('form[data-auto] :disabled').forEach((x) => { x.disabled = false; }));
