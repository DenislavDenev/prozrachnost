// The stops as points over the OpenStreetMap tiles: the darker the green, the later the typical passage. No legend: the
// value shows on the point and in the list.
import * as ml from './vendor/maplibre-gl.mjs';

const box = document.getElementById('stopmap');
const style = { version: 8, sources: { osm: { type: 'raster', tiles: ['https://tile.openstreetmap.org/{z}/{x}/{y}.png'], tileSize: 256,
  attribution: '© OpenStreetMap contributors' } }, layers: [{ id: 'basemap', type: 'raster', source: 'osm' }] };
const map = new ml.Map({ container: box, style, center: [23.33, 42.695], zoom: 11, minZoom: 9, maxZoom: 17, cooperativeGestures: true });
map.addControl(new ml.NavigationControl({ showCompass: false }), 'top-right');

const num = (v, d = 1) => v == null ? 'няма данни' : v.toLocaleString('bg-BG', { maximumFractionDigits: d }).replace('-', '−');
const popup = new ml.Popup({ closeButton: false, closeOnClick: false });
const points = new Map();

function show(f) {
  const p = f.properties, el = document.createElement('div'), name = document.createElement('b');
  name.textContent = `${p.name} (${p.code})`;
  const text = document.createElement('div');
  text.textContent = `типично ${num(p.median == null ? null : p.median / 60)} мин · навреме ${num(p.on_time)}%`;
  el.append(name, text);
  popup.setLngLat(f.geometry.coordinates).setDOMContent(el).addTo(map);
}

function select(id, fly) {
  const f = points.get(id);
  if (!f) return;
  map.setFilter('chosen', ['==', ['get', 'id'], id]);
  show(f);
  if (fly) map.flyTo({ center: f.geometry.coordinates, zoom: Math.max(map.getZoom(), 14) });
  document.querySelectorAll('#stops tr[data-id]').forEach((tr) => tr.classList.toggle('sel', tr.dataset.id === id));
}

map.on('load', async () => {
  const res = await fetch(box.dataset.src);
  if (!res.ok) { box.textContent = 'Картата временно не е налична.'; return; }
  const data = await res.json();
  data.features.forEach((f) => points.set(f.properties.id, f));
  map.addSource('stops', { type: 'geojson', data });
  const radius = ['interpolate', ['linear'], ['zoom'], 10, 3, 14, 7, 17, 11];
  map.addLayer({ id: 'stops', type: 'circle', source: 'stops', paint: {
    'circle-radius': radius, 'circle-stroke-color': '#fff', 'circle-stroke-width': 1,
    // 8% of the accent at no delay, the whole accent at five minutes and more
    'circle-color': ['interpolate', ['linear'], ['coalesce', ['get', 'median'], 0], 0, '#ebf4f2', 300, '#0b7a5e'] } });
  map.addLayer({ id: 'chosen', type: 'circle', source: 'stops', filter: ['==', ['get', 'id'], ''], paint: {
    'circle-radius': radius, 'circle-color': 'rgba(0,0,0,0)', 'circle-stroke-color': '#121417', 'circle-stroke-width': 3 } });
  map.on('mouseenter', 'stops', (e) => { map.getCanvas().style.cursor = 'pointer'; show(points.get(e.features[0].properties.id)); });
  map.on('mouseleave', 'stops', () => { map.getCanvas().style.cursor = ''; popup.remove(); });
  map.on('click', 'stops', (e) => {
    const id = e.features[0].properties.id;
    select(id, false);
    const row = document.querySelector(`#stops tr[data-id="${CSS.escape(id)}"]`), list = row?.closest('.scroll');
    if (list) list.scrollTop += row.getBoundingClientRect().top - list.getBoundingClientRect().top - 40;
  });
});

document.querySelectorAll('#stops tr[data-id] button').forEach((b) => b.addEventListener('click', () => select(b.closest('tr').dataset.id, true)));
