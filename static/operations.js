/* global L */
import { COLOURS, api, byId, el, makeMap } from './common.js';

const map = makeMap();
const layer = L.layerGroup().addTo(map);
const ZONES = { risk: '#c3271b', caution: '#9a5b00', safe: '#17764a' };

function drawMap({ rides, zones, incidents }) {
  layer.clearLayers();
  for (const zone of zones) L.circle([zone.lat, zone.lon], { radius: zone.radius_m, color: ZONES[zone.kind], weight: 1, fillOpacity: 0.08 }).addTo(layer).bindTooltip(el('span', { textContent: `${zone.name} (${zone.kind})` }));
  for (const ride of rides) {
    L.polyline(ride.route, { color: '#1c5ccc', weight: 3, opacity: 0.45, dashArray: '6 6' }).addTo(layer);
    L.circleMarker([ride.lat, ride.lon], { radius: 9, color: '#fff', weight: 3, fillColor: COLOURS[ride.level], fillOpacity: 1 }).addTo(layer).bindTooltip(el('span', { textContent: `${ride.rider} to ${ride.destination}` }));
  }
  for (const item of incidents.filter((entry) => entry.kind === 'Panic button')) L.circleMarker([item.lat, item.lon], { radius: 18, color: COLOURS.critical, weight: 4, fill: false }).addTo(layer);
}

function incidentCard(item, volunteers) {
  const select = el('select', { ariaLabel: `Volunteer for ${item.rider}` }, el('option', { value: '', textContent: 'Send a volunteer…' }),
    ...volunteers.map((person) => el('option', { value: person.id, textContent: `${person.name}, ${person.area}`, selected: person.id === item.volunteer_id })));
  select.dataset.busy = 'keep';
  select.addEventListener('change', () => select.value && change(item.id, { volunteer_id: Number(select.value) }));
  const card = el('article', { className: `incident ${item.level}` },
    el('b', { textContent: `${item.rider}: ${item.kind}` }), el('p', { textContent: item.detail }), select,
    el('div', { className: 'row' },
      el('button', { textContent: 'Show on map', onclick: () => map.setView([item.lat, item.lon], 15) }),
      item.phone ? el('a', { href: `tel:${item.phone.replaceAll(' ', '')}`, textContent: `Call ${item.phone}` }) : '',
      el('button', { textContent: 'Resolve', onclick: () => change(item.id, { resolve: true }) })));
  return card;
}

async function change(id, body) {
  try { await api(`/api/incidents/${id}`, body); } catch (error) { byId('status').textContent = error.message; }
  document.activeElement?.blur();
  await refresh();
}

async function refresh() {
  let data;
  try {
    data = await api('/api/operations');
    byId('status').textContent = '';
  } catch {
    byId('status').textContent = 'No connection. The list below may be out of date.';
    return;
  }
  drawMap(data);
  if (document.activeElement?.dataset.busy !== 'keep') {  // do not close a list the operator is using
    byId('incidents').replaceChildren(...(data.incidents.length ? data.incidents.map((item) => incidentCard(item, data.volunteers)) : [el('p', { textContent: 'Nothing needs attention.' })]));
  }
  byId('rides').replaceChildren(...data.rides.map((ride) => el('li', {}, el('span', { className: `level ${ride.level}`, textContent: ride.level }), ` ${ride.rider} to ${ride.destination}`, el('br'), el('small', { textContent: ride.reasons.join('. ') || 'No warning signs' }))));
}

await refresh();
setInterval(refresh, 4000);
