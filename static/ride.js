/* global L */
import { COLOURS, api, byId, makeMap } from './common.js';

const TITLES = { safe: 'Ride on track', low: 'Ride on track', medium: 'Keeping an eye on this', high: 'Operators can see a problem', critical: 'Operators can see a problem' };
const SEND_EVERY = 5000;
const map = makeMap();
const line = L.polyline([], { color: '#1c5ccc', weight: 5 }).addTo(map);
const me = L.circleMarker([0, 0], { radius: 9, color: '#fff', weight: 3, fillOpacity: 1 });
const target = L.marker([0, 0]);
let here = null, route = null, running = false, lastSent = 0, simulation = null, stray = 0;

const say = (text) => { byId(running ? 'run-status' : 'plan-status').textContent = text; };

function show({ ride, incident }) {
  running = Boolean(ride);
  byId('plan').hidden = running;
  byId('running').hidden = !running;
  if (!ride) return;
  route = ride.route;
  line.setLatLngs(route);
  byId('level').textContent = TITLES[ride.level];
  byId('level').style.color = COLOURS[ride.level];
  byId('reasons').replaceChildren(...ride.reasons.map((text) => Object.assign(document.createElement('li'), { textContent: text })));
  byId('answer').hidden = !incident;
  if (incident) {
    byId('answer').textContent = {
      open: `${incident.kind}: waiting for an operator.`,
      assigned: `${incident.kind}: an operator sent ${incident.volunteer || 'a volunteer'}.`,
      resolved: `${incident.kind}: an operator closed this.`,
    }[incident.status];
  }
  move([ride.lat, ride.lon], ride.level);
}

function move(point, level = 'safe') {
  here = point;
  me.setLatLng(point).setStyle({ fillColor: COLOURS[level] }).addTo(map);
}

async function send(point) {
  lastSent = Date.now();
  try { show(await api('/api/ride/position', { lat: point[0], lon: point[1] })); } catch (error) { say(error.message); }
}

function onPosition({ coords }) {
  if (simulation) return;
  const first = !here;
  move([coords.latitude, coords.longitude]);
  if (first) map.setView(here, 14);
  if (!running) say(route ? '' : 'Now tap your destination.');
  else if (Date.now() - lastSent > SEND_EVERY) send(here);
}

/** Ask the public OSRM server for the road. If it does not answer, use a straight line and say so. */
async function planRoute(to) {
  const between = `${here[1]},${here[0]};${to.lng},${to.lat}`;
  try {
    const response = await fetch(`https://router.project-osrm.org/route/v1/driving/${between}?overview=full&geometries=geojson`);
    const { routes } = await response.json();
    const points = routes[0].geometry.coordinates.map(([lon, lat]) => [lat, lon]);
    const step = Math.ceil(points.length / 1500);
    return { points: points.filter((_, index) => index % step === 0 || index === points.length - 1), exact: true };
  } catch {
    return { points: [here, [to.lat, to.lng]], exact: false };
  }
}

map.on('click', async ({ latlng }) => {
  if (running) return;
  if (!here) {
    if (!Number(byId('map').dataset.demo)) { say('Allow your location first.'); return; }
    move([21.1458, 79.0882]);  // the demo works without a real location
  }
  target.setLatLng(latlng).addTo(map);
  say('Finding the road…');
  const { points, exact } = await planRoute(latlng);
  route = points;
  line.setLatLngs(route);
  map.fitBounds(line.getBounds().pad(0.2));
  byId('start').disabled = false;
  say(exact ? '' : 'No road data right now. Using a straight line, so expect false alarms.');
});

byId('start').addEventListener('click', async () => {
  try {
    show(await api('/api/ride', { lat: here[0], lon: here[1], route, destination: byId('destination').value, plate: byId('plate').value }));
  } catch (error) { say(error.message); }
});

byId('end').addEventListener('click', async () => {
  clearInterval(simulation);
  await api('/api/ride/end', {});
  location.reload();
});

byId('panic').addEventListener('click', async () => {
  byId('help').showModal();
  const numbers = [...document.querySelectorAll('.contact')].map((node) => node.dataset.phone.replaceAll(' ', ''));
  const place = here ? ` https://maps.google.com/?q=${here[0].toFixed(6)},${here[1].toFixed(6)}` : '';
  byId('text').hidden = numbers.length === 0;
  byId('text').href = `sms:${numbers.join(',')}?&body=${encodeURIComponent(`I need help.${place}`)}`;
  try {
    await api('/api/ride/panic', here ? { lat: here[0], lon: here[1] } : {});
  } catch {
    byId('help').querySelector('h2').textContent = 'The alert did not reach TrackJack. Call 112.';
  }
});

/** Demo only: drive along the route quickly, or away from it. */
byId('simulate')?.addEventListener('click', () => {
  clearInterval(simulation);
  let index = 0;
  const step = Math.max(1, Math.round(route.length / 40));
  simulation = setInterval(() => {
    index = Math.min(route.length - 1, index + step);
    send([route[index][0], route[index][1] + stray]);
    if (stray) stray += 0.0012;
  }, 1500);
});
byId('stray')?.addEventListener('click', () => {
  stray = stray || 0.0012;
  if (!simulation) byId('simulate').click();
});

if (navigator.geolocation) navigator.geolocation.watchPosition(onPosition, () => { if (!here) say('Your location is blocked. Allow it in the browser to share a ride.'); }, { enableHighAccuracy: true });
const now = await api('/api/ride');
if (now.ride) { show(now); map.fitBounds(line.getBounds().pad(0.2)); }
setInterval(async () => { if (running && !simulation) show(await api('/api/ride').catch(() => ({}))); }, 10000);
