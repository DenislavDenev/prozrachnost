// Околна среда: the interactive map (AGENTS.md 7). One SVG on the common plane (EPSG:3035, Eurostat GISCO): Bulgaria
// with the neighbouring countries grey around it. Fires colour the oblasts, regions or macro-regions; earthquakes are
// circles, larger for a larger magnitude. Data from /api/karta.json, kept until the page is left.
//   zoom: the buttons, Ctrl + wheel, double click, two fingers; move: drag (the wheel and one finger scroll the page)
//   hover: the place is outlined and its value shown; click (on the map or the list): it is selected, its borders drawn
//   clearly and its row marked in the list, which scrolls inside itself; the map does not move
(async () => {
  const NS = 'http://www.w3.org/2000/svg';
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c]);
  const fmt = (v, d = 0) => v == null ? 'няма данни' : v.toLocaleString('bg-BG', { minimumFractionDigits: d, maximumFractionDigits: d });
  const svg = $('k-svg'), world = svg.querySelector('.world'), layers = svg.querySelector('.layers');
  const borders = svg.querySelector('.borders'), points = svg.querySelector('.points'), top = svg.querySelector('.top');
  const tip = $('k-tip'), box = $('k-box'), tbody = $('k-list').tBodies[0];
  const still = matchMedia('(prefers-reduced-motion: reduce)').matches;
  const ver = new URL(document.currentScript.src).searchParams.get('v') || '';
  const [G, M] = await Promise.all(['europe', 'bg-municipalities'].map((n) => fetch(`/static/${n}.json?v=${ver}`).then((r) => r.json())));
  let d = JSON.parse($('k-data').textContent), sel = null, view, byCode = new Map(), requestId = 0;
  const layerCache = new Map(), answers = new Map(), circles = new Map();

  const pathEl = (dd, attrs) => { const p = document.createElementNS(NS, 'path'); p.setAttribute('d', dd); for (const k in attrs) p.setAttribute(k, attrs[k]); return p; };
  function bbox(path) {
    const n = path.match(/-?\d+(\.\d+)?/g).map(Number);
    let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
    for (let i = 0; i < n.length; i += 2) { x0 = Math.min(x0, n[i]); x1 = Math.max(x1, n[i]); y0 = Math.min(y0, n[i + 1]); y1 = Math.max(y1, n[i + 1]); }
    return { x: x0, y: y0, w: x1 - x0, h: y1 - y0 };
  }

  // ---------- the view: Bulgaria with room around it, so that the events beyond the border are seen ----------
  const ASPECT = 1.55;
  svg.style.aspectRatio = `${ASPECT}`;
  const b = bbox(G.bg['0'].BG);
  const grow = (f) => { const w = Math.max(b.w * f, b.h * f * ASPECT), h = w / ASPECT; return { x: b.x + b.w / 2 - w / 2, y: b.y + b.h / 2 - h / 2, w, h }; };
  const HOMES = { fire: grow(1.16), quake: grow(2.2) };
  const home = () => (d.m === 'zemetreseniya' ? HOMES.quake : HOMES.fire);
  const setView = (v) => {
    view = v; svg.setAttribute('viewBox', `${v.x} ${v.y} ${v.w} ${v.h}`);
    for (const c of points.querySelectorAll('circle')) c.setAttribute('r', radius(+c.dataset.v));
    for (const c of top.querySelectorAll('circle')) c.setAttribute('r', radius(+c.dataset.v) + view.w / 250);
  };
  // the circles keep their size on the screen at any zoom: a share of the width of the view
  const radius = (mag) => view.w * (0.0022 + Math.max(0, mag - 1) * 0.0028);
  const ease = (t) => (t < 0.5 ? 4 * t * t * t : 1 - (-2 * t + 2) ** 3 / 2);
  function fly(to, ms) {
    const from = view, t0 = performance.now();
    const step = (now) => {
      const t = still ? 1 : Math.min(1, (now - t0) / ms), k = ease(t);
      const w = from.w * (to.w / from.w) ** k, h = w / ASPECT;
      const cx = from.x + from.w / 2 + (to.x + to.w / 2 - from.x - from.w / 2) * k;
      const cy = from.y + from.h / 2 + (to.y + to.h / 2 - from.y - from.h / 2) * k;
      setView({ x: cx - w / 2, y: cy - h / 2, w, h });
      if (t < 1) requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  }

  // ---------- drawing: each layer is built once and then only recoloured ----------
  for (const [c, dd] of Object.entries(G.world)) world.append(pathEl(dd, { 'data-code': c, class: c === 'BG' ? 'ctx' : 'far' }));
  borders.append(pathEl(G.bg['0'].BG, { class: 'bgline' }));
  function colours(data) {   // one continuous gradient of the accent, log scale
    const vals = data.items.map((it) => it.v).filter((v) => v != null && v > 0).sort((a, z) => a - z);
    const lo = Math.log1p(vals[0] || 0), hi = Math.log1p(vals[vals.length - 1] || 0), L = hi - lo || 1;
    return (v) => (v == null ? 'var(--line-2)' : v <= 0 ? '#fff' : `color-mix(in srgb, var(--accent) ${Math.round(8 + ((Math.log1p(v) - lo) / L) * 92)}%, #fff)`);
  }
  function areaLayer(data) {
    if (!layerCache.has(data.l)) {
      const g = document.createElementNS(NS, 'g');
      for (const it of data.items) if (G.bg[String(data.nuts)][it.code]) g.append(pathEl(G.bg[String(data.nuts)][it.code], { 'data-code': it.code, class: 'area' }));
      g.classList.add('few');
      layerCache.set(data.l, g);
    }
    const g = layerCache.get(data.l), fill = colours(data), values = new Map(data.items.map((it) => [it.code, it.v]));
    for (const p of g.children) p.style.fill = fill(values.get(p.dataset.code) ?? null);
    return g;
  }
  function plainLayer() {   // under the earthquakes: the municipalities as light ground
    if (!layerCache.has('plain')) {
      const g = document.createElementNS(NS, 'g');
      for (const s of Object.values(M.shapes)) g.append(pathEl(s.d, { class: 'plain' }));
      layerCache.set('plain', g);
    }
    return layerCache.get('plain');
  }
  function draw(data) {
    const quake = data.m === 'zemetreseniya';
    layers.replaceChildren(quake ? plainLayer() : areaLayer(data));
    // one circle per event, made once; the larger ones are drawn first so the small ones stay reachable
    points.replaceChildren(...(quake ? [...data.items].sort((a, z) => z.v - a.v).map((it) => {
      let c = circles.get(it.code);
      if (!c) { c = document.createElementNS(NS, 'circle'); c.dataset.code = it.code; circles.set(it.code, c); }
      c.setAttribute('cx', it.x); c.setAttribute('cy', it.y); c.dataset.v = it.v; c.setAttribute('r', radius(it.v));
      return c;
    }) : []));
  }

  // ---------- the text, the controls and the list ----------
  const digits = () => (d.m === 'zemetreseniya' ? 1 : 0);
  function texts(data) {
    $('k-h2').textContent = data.m === 'zemetreseniya' ? `Земетресения${data.latest ? ' до ' + data.latest : ''}`
      : `${data.title} по ${data.plural.toLowerCase()}${data.y ? ', ' + data.y : ''}`;
    $('k-lede').textContent = data.lede;
    $('k-plural').textContent = data.plural;
    $('k-h-name').querySelector('.sort').textContent = data.single;
    $('k-h-unit').querySelector('.sort').textContent = data.unit;
    $('k-ds').textContent = data.dataset; $('k-ds').href = data.source; $('k-csv').href = data.csv;
    $('k-year').innerHTML = data.years.map((y) => `<option value="${y}"${y === data.y ? ' selected' : ''}>${y}</option>`).join('');
    $('k-year-box').hidden = !data.years.length;
    $('k-level').hidden = !data.levels.length;
    $('k-level').innerHTML = data.levels.map(([k, n]) => `<a href="/karta?m=${data.m}&l=${k}" data-l="${k}"${k === data.l ? ' aria-current="page"' : ''}>${n}</a>`).join('');
    $('k-measure').querySelectorAll('a').forEach((a) => (a.dataset.m === data.m ? a.setAttribute('aria-current', 'page') : a.removeAttribute('aria-current')));
    const q = new URLSearchParams({ m: data.m, l: data.l }); if (data.y) q.set('y', data.y);
    history.replaceState(null, '', '/karta?' + q);
  }
  function list(data) {
    byCode = new Map(data.items.map((it) => [it.code, it]));
    tbody.innerHTML = data.items.map((it) => `<tr data-code="${it.code}">
      <td><button type="button" class="map-pick">${esc(it.name)}</button>${it.href ? ` <a class="l" aria-label="Подробно за ${esc(it.name)}" href="${it.href}">↗</a>` : ''}</td>
      <td class="n" data-v="${it.v ?? ''}">${fmt(it.v, digits())}</td></tr>`).join('');
    $('k-list').querySelectorAll('th').forEach((th) => th.setAttribute('aria-sort', 'none'));
  }

  // ---------- hover, tooltip, selection ----------
  const shape = (code) => points.querySelector(`[data-code="${code}"]`) || layers.querySelector(`[data-code="${code}"]`);
  function showTip(e, code) {
    const it = byCode.get(code), r = svg.parentElement.getBoundingClientRect();
    if (!it) { tip.hidden = true; return; }
    const what = d.m === 'zemetreseniya' ? `Магнитуд ${fmt(it.v, 1)}, дълбочина ${fmt(it.depth, 0)} km`
      : it.v == null ? 'няма данни' : `${fmt(it.v)} ${esc(d.unit)}${it.rank ? ` · ${it.rank}-о място` : ''}`;
    tip.innerHTML = `<b>${esc(it.name)}</b><br>${what}`;
    tip.hidden = false;
    const x = e.clientX - r.left, y = e.clientY - r.top;
    tip.style.left = `${Math.max(0, Math.min(x + 14, r.width - tip.offsetWidth - 4))}px`;
    tip.style.top = `${y + 16 + tip.offsetHeight > r.height ? y - tip.offsetHeight - 10 : y + 16}px`;
  }
  function select(code) {
    sel = sel === code ? null : code;
    top.replaceChildren();
    tbody.querySelectorAll('tr.sel').forEach((tr) => tr.classList.remove('sel'));
    if (!sel) return;
    const src = shape(sel);
    // the borders of the selection on top of everything: a white halo and a dark line
    if (src) {
      for (const cls of ['halo', 'line']) {
        const el = src.tagName === 'circle' ? src.cloneNode() : pathEl(src.getAttribute('d'), {});
        el.setAttribute('class', cls);
        if (src.tagName === 'circle') { el.removeAttribute('data-code'); el.setAttribute('r', radius(+el.dataset.v) + view.w / 250); }
        top.append(el);
      }
    }
    const tr = tbody.querySelector(`tr[data-code="${sel}"]`);
    if (tr) {   // the list scrolls inside itself; the page and the map stay where they are
      tr.classList.add('sel');
      const off = tr.getBoundingClientRect().top - box.getBoundingClientRect().top;
      box.scrollTo({ top: box.scrollTop + off - box.clientHeight / 2 + tr.offsetHeight / 2, behavior: still ? 'auto' : 'smooth' });
    }
  }
  let moved = false;
  svg.addEventListener('pointermove', (e) => { const p = e.target.closest('[data-code]'); p && !p.classList.contains('far') ? showTip(e, p.dataset.code) : (tip.hidden = true); });
  svg.addEventListener('pointerleave', () => { tip.hidden = true; });
  svg.addEventListener('click', (e) => {
    if (moved) return;
    const p = e.target.closest('.area, circle[data-code]');
    if (p) select(p.dataset.code);
  });
  tbody.addEventListener('click', (e) => { const tr = e.target.closest('tr[data-code]'); if (tr && !e.target.closest('a')) select(tr.dataset.code); });
  const unhover = () => svg.querySelectorAll('.hov').forEach((p) => p.classList.remove('hov'));
  tbody.addEventListener('mouseover', (e) => {
    unhover();
    const tr = e.target.closest('tr[data-code]'), p = tr && shape(tr.dataset.code);
    if (p) { p.classList.add('hov'); p.parentNode.append(p); }   // last drawn, so its whole outline shows
  });
  tbody.addEventListener('mouseleave', unhover);

  // ---------- zoom and move ----------
  function clamp(v) {
    const h0 = home(), w = Math.min(h0.w, Math.max(h0.w / 40, v.w)), h = w / ASPECT;
    const x = Math.min(h0.x + h0.w - w / 2, Math.max(h0.x - w / 2, v.x)), y = Math.min(h0.y + h0.h - h / 2, Math.max(h0.y - h / 2, v.y));
    return { x, y, w, h };
  }
  const toMap = (cx, cy) => { const r = svg.getBoundingClientRect(); return [view.x + ((cx - r.left) / r.width) * view.w, view.y + ((cy - r.top) / r.height) * view.h]; };
  function zoomAt(f, mx, my) {   // f > 1 zooms in, around the map point (mx, my)
    const w = view.w / f, h = w / ASPECT;
    setView(clamp({ x: mx - ((mx - view.x) / view.w) * w, y: my - ((my - view.y) / view.h) * h, w, h }));
  }
  svg.parentElement.querySelector('.zoom').addEventListener('click', (e) => {
    const z = e.target.closest('button')?.dataset.z;
    if (z === 'home') return fly(home(), 500);
    if (!z) return;
    const cx = view.x + view.w / 2, cy = view.y + view.h / 2, w = view.w / (z === 'in' ? 2 : 0.5), h = w / ASPECT;
    fly(clamp({ x: cx - w / 2, y: cy - h / 2, w, h }), 350);
  });
  svg.addEventListener('wheel', (e) => { if (!e.ctrlKey && !e.metaKey) return; e.preventDefault(); zoomAt(Math.exp(-e.deltaY * 0.0025), ...toMap(e.clientX, e.clientY)); }, { passive: false });
  svg.addEventListener('dblclick', (e) => { e.preventDefault(); const [mx, my] = toMap(e.clientX, e.clientY), w = view.w / 2, h = w / ASPECT;
    fly(clamp({ x: mx - ((mx - view.x) / view.w) * w, y: my - ((my - view.y) / view.h) * h, w, h }), 300); });
  let drag = null;
  svg.addEventListener('pointerdown', (e) => { if (e.pointerType === 'touch' || e.button !== 0) return; drag = { x: e.clientX, y: e.clientY, v: view }; moved = false; });
  addEventListener('pointermove', (e) => {
    if (!drag) return;
    const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
    if (!moved && Math.hypot(dx, dy) < 4) return;
    moved = true; svg.classList.add('drag'); tip.hidden = true;
    const r = svg.getBoundingClientRect();
    setView(clamp({ ...drag.v, x: drag.v.x - (dx / r.width) * drag.v.w, y: drag.v.y - (dy / r.height) * drag.v.h }));
  });
  addEventListener('pointerup', () => { drag = null; svg.classList.remove('drag'); setTimeout(() => { moved = false; }, 0); });
  // two fingers zoom and move; one finger scrolls the page (touch-action in the CSS)
  let pinch = null;
  const two = (t) => ({ d: Math.hypot(t[0].clientX - t[1].clientX, t[0].clientY - t[1].clientY), x: (t[0].clientX + t[1].clientX) / 2, y: (t[0].clientY + t[1].clientY) / 2 });
  svg.addEventListener('touchstart', (e) => { if (e.touches.length === 2) { e.preventDefault(); pinch = { ...two(e.touches), v: view }; } }, { passive: false });
  svg.addEventListener('touchmove', (e) => {
    if (!pinch || e.touches.length !== 2) return;
    e.preventDefault();
    const n = two(e.touches), r = svg.getBoundingClientRect(), f = n.d / pinch.d, v = pinch.v;
    const mx = v.x + ((pinch.x - r.left) / r.width) * v.w, my = v.y + ((pinch.y - r.top) / r.height) * v.h;
    const w = v.w / f, h = w / ASPECT;
    setView(clamp({ x: mx - ((pinch.x - r.left) / r.width) * w - ((n.x - pinch.x) / r.width) * w, y: my - ((pinch.y - r.top) / r.height) * h - ((n.y - pinch.y) / r.height) * h, w, h }));
  }, { passive: false });
  svg.addEventListener('touchend', (e) => { if (e.touches.length < 2) pinch = null; });

  // ---------- changes: a measure, level or year ----------
  async function go(params) {
    const id = ++requestId;
    const want = { m: d.m, l: d.l, ...(d.y ? { y: d.y } : {}), ...params };
    const q = String(new URLSearchParams(Object.entries(want).filter(([, v]) => v !== '')));
    try {
      if (!answers.has(q)) {
        const res = await fetch('/api/karta.json?' + q);
        if (!res.ok) throw Error('data');
        answers.set(q, await res.json());
      }
      if (id !== requestId) return;   // a later choice has been made
      const next = answers.get(q), flight = next.m === 'zemetreseniya' !== (d.m === 'zemetreseniya');
      d = next; sel = null; top.replaceChildren(); tip.hidden = true;
      draw(next); texts(next); list(next);
      if (flight) fly(home(), 700);
      document.querySelector('[data-filter="k-list"]').dispatchEvent(new Event('input'));
    } catch (_) { $('k-lede').textContent = 'Не успяхме да прочетем данните. Показани са последните заредени стойности.'; }
  }
  const pick = (id, key) => $(id).addEventListener('click', (e) => {
    const a = e.target.closest('a'); if (!a) return; e.preventDefault();
    if (a.dataset[key] === d[key]) return;
    go(key === 'm' ? { m: a.dataset.m, y: '' } : { [key]: a.dataset[key] });
  });
  pick('k-measure', 'm'); pick('k-level', 'l');
  $('k-year').addEventListener('change', (e) => go({ y: e.target.value }));

  // ---------- start ----------
  setView(home()); draw(d); setView(view); texts(d); list(d);
})();
