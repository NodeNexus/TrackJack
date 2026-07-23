// TrackJack: risk.py in JavaScript, with a small map to drive on. The test compares it with the Python version.
const WEIGHTS = { off_route: 0.75, stopped: 0.60, zone: 0.35, night: 0.20 };
const LEVELS = [[0.70, 'critical'], [0.50, 'high'], [0.30, 'medium'], [0.15, 'low'], [0, 'safe']];
const ZONE_STRENGTH = { safe: 0, caution: 0.45, risk: 0.9 };
const ramp = (value, start, full) => Math.max(0, Math.min(1, (value - start) / (full - start)));
/** Python rounds halves to the even number. */
const even = (value) => { const low = Math.floor(value), rest = value - low; return rest > 0.5 || (rest === 0.5 && low % 2) ? low + 1 : low; };

export function assess(offRouteM, stoppedS, hour, zone = null) {
  const signs = { off_route: ramp(offRouteM, 80, 500), stopped: ramp(stoppedS, 90, 480), zone: zone ? ZONE_STRENGTH[zone.kind] : 0, night: hour >= 22 || hour < 5 ? 1 : 0 };
  const calm = Object.entries(signs).reduce((all, [name, strength]) => all * (1 - WEIGHTS[name] * strength), 1);
  const score = Number((1 - calm).toFixed(3)); // rounds the exact value, as Python does
  const text = {
    off_route: `${even(offRouteM / 10) * 10} m away from the planned route`,
    stopped: `Stopped for ${even(stoppedS / 60)} min`,
    zone: zone ? `Inside the ${zone.name} ${zone.kind} zone` : '',
    night: 'Travelling between 10 pm and 5 am',
  };
  const order = Object.keys(signs).filter((name) => signs[name] > 0).sort((a, b) => WEIGHTS[b] * signs[b] - WEIGHTS[a] * signs[a]);
  return { score, level: LEVELS.find(([limit]) => score >= limit)[1], reasons: order.map((name) => text[name]) };
}

// The map: 3000 x 2100 metres. The planned route follows some of the streets.
const W = 3000, H = 2100;
const STREETS_X = [300, 900, 1500, 2100, 2700], STREETS_Y = [250, 750, 1250, 1750];
const ROUTE = [[300, 1750], [300, 1250], [1500, 1250], [1500, 750], [2700, 750], [2700, 250]];
const ZONE = { x: 1500, y: 1000, r: 330, name: 'Old Market', kind: 'risk' };
const COLOURS = { safe: '#3f8f5f', low: '#7b8f3f', medium: '#c98a1b', high: '#c8553d', critical: '#a3140f' };
const SPEED = 9; // metres per second

/** Metres from a point to the nearest part of the route. */
export function fromRoute(x, y) {
  let nearest = Infinity;
  for (let i = 1; i < ROUTE.length; i++) {
    const [ax, ay] = ROUTE[i - 1], [bx, by] = ROUTE[i], dx = bx - ax, dy = by - ay;
    const along = Math.max(0, Math.min(1, ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy)));
    nearest = Math.min(nearest, Math.hypot(ax + along * dx - x, ay + along * dy - y));
  }
  return nearest;
}

function start(s) {
  Object.assign(s, { x: ROUTE[0][0], y: ROUTE[0][1], way: ROUTE.slice(1), lost: false, stoppedS: 0, trail: [[...ROUTE[0]]], restS: 0, alarm: false, panic: false });
}

/** Leaves the route at the next crossing and keeps going around a block that is not on it. */
function wrongTurn(s) {
  const cross = (list, value) => list.reduce((best, street) => (Math.abs(street - value) < Math.abs(best - value) ? street : best));
  const x = cross(STREETS_X, s.x), y = cross(STREETS_Y, s.y), away = [[x, y]];
  const far = [2100, 1750];
  away.push([x, far[1]], [far[0], far[1]]);
  if (y !== far[1] && x === far[0]) away.splice(1, 1);
  s.way = away;
  s.lost = true;
}

function backToRoute(s) {
  s.way = [[2700, s.y], [2700, 250]];
  if (s.y < 750) s.way = [[2700, 250]];
  s.lost = false;
}

export default {
  speed: 20,
  moving: true,
  note: 'Time runs 20 times faster here. The map and the zone are invented.',
  controls: [
    { type: 'choice', id: 'driver', label: 'The driver', value: 'route', options: [['route', 'Follows the route'], ['wrong', 'Takes a wrong turn'], ['stop', 'Stops']] },
    { type: 'range', id: 'hour', label: 'Time of day', min: 0, max: 23, value: 18, show: (hour) => `${String(hour).padStart(2, '0')}:00` },
    { type: 'switch', id: 'zone', label: 'Risk zone around the old market', value: true },
    { type: 'buttons', id: 'panic', label: 'The passenger', items: [['panic', 'Presses the panic button'], ['new', 'Starts a new ride']] },
  ],
  create: () => { const s = { log: [] }; start(s); s.log.push('Ride started'); return s; },
  act: {
    driver(s, c, what) { if (what === 'wrong') wrongTurn(s); if (what === 'route' && s.lost) backToRoute(s); },
    panic(s, c, what) {
      if (what === 'new') { start(s); if (c.driver === 'wrong') wrongTurn(s); s.log.push('Ride started'); return; }
      s.panic = true;
      s.log.push('PANIC BUTTON. The operators see it at once. The phone offers to call 112 and to text trusted people.');
    },
  },
  step(s, c, dt) {
    if (c.driver === 'stop') s.stoppedS += dt;
    else if (s.way.length) {
      s.stoppedS = 0;
      let left = SPEED * dt;
      while (left > 0 && s.way.length) {
        const [x, y] = s.way[0], gap = Math.hypot(x - s.x, y - s.y), go = Math.min(left, gap);
        if (gap > 0) { s.x += (x - s.x) / gap * go; s.y += (y - s.y) / gap * go; }
        left -= go;
        if (go === gap) s.way.shift();
      }
      const [tx, ty] = s.trail.at(-1);
      if (Math.hypot(tx - s.x, ty - s.y) > 12) s.trail.push([s.x, s.y]);
    } else if (s.lost) s.stoppedS += dt; // the car stands somewhere it should not be
    else if ((s.restS += dt) > 60) { start(s); s.log.push('Arrived. The next ride starts.'); }

    s.off = fromRoute(s.x, s.y);
    const inside = c.zone && Math.hypot(s.x - ZONE.x, s.y - ZONE.y) <= ZONE.r;
    s.risk = assess(s.off, s.stoppedS, c.hour, inside ? ZONE : null);
    const alarm = ['high', 'critical'].includes(s.risk.level);
    if (alarm && !s.alarm) s.log.push(`ALARM, ${s.risk.level}: ${s.risk.reasons.join('. ')}`);
    if (!alarm && s.alarm) s.log.push('The risk is lower again');
    s.alarm = alarm;
  },
  outputs: (s) => [['Risk level', s.risk?.level ?? 'safe'], ['Score', (s.risk?.score ?? 0).toFixed(2)], ['Alarm for the operators', Boolean(s.alarm || s.panic), '#c8553d']],
  mount(stage, { floor, serial, el }, s, c) {
    const map = floor(stage, W, H, 'Map of the ride: the planned route, the zone and the car');
    const why = el('ul', { className: 'reasons' });
    why.setAttribute('aria-live', 'polite');
    stage.append(why);
    const log = el('div', { className: 'short-serial' });
    stage.append(log);
    const print = serial(log, { title: 'What the operator is told' });
    let shown = null;
    return () => {
      map.draw((g) => {
        g.fillStyle = '#eceef0';
        g.fillRect(0, 0, W, H);
        g.lineCap = g.lineJoin = 'round';
        const line = (points, colour, width, dash = []) => { g.strokeStyle = colour; g.lineWidth = width; g.setLineDash(dash); g.beginPath(); points.forEach(([x, y], i) => (i ? g.lineTo(x, y) : g.moveTo(x, y))); g.stroke(); g.setLineDash([]); };
        for (const x of STREETS_X) line([[x, 0], [x, H]], '#fff', 60);
        for (const y of STREETS_Y) line([[0, y], [W, y]], '#fff', 60);
        if (c.zone) { g.fillStyle = 'rgb(200 85 61 / .16)'; g.beginPath(); g.arc(ZONE.x, ZONE.y, ZONE.r, 0, 7); g.fill(); g.fillStyle = '#7a1c12'; g.font = '450 74px "Google Sans Flex", sans-serif'; g.fillText('Old Market', ZONE.x + 60, ZONE.y - 40); }
        line(ROUTE, '#8fa6c4', 34);
        line([...s.trail, [s.x, s.y]], '#121317', 16);
        const [gx, gy] = ROUTE.at(-1);
        g.fillStyle = '#121317';
        g.beginPath(); g.arc(gx, gy, 44, 0, 7); g.fill();
        g.fillStyle = '#fff';
        g.beginPath(); g.arc(gx, gy, 18, 0, 7); g.fill();
        g.fillStyle = COLOURS[s.risk?.level ?? 'safe'];
        g.strokeStyle = '#fff';
        g.lineWidth = 14;
        g.beginPath(); g.arc(s.x, s.y, 58, 0, 7); g.fill(); g.stroke();
      });
      const reasons = s.risk?.reasons.length ? s.risk.reasons : ['Nothing unusual'];
      if (reasons.join() !== shown) { shown = reasons.join(); why.replaceChildren(...reasons.map((reason) => el('li', {}, reason))); }
      while (s.log.length) print(s.log.shift());
    };
  },
};
