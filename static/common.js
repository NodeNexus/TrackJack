/* global L */
const token = document.querySelector('meta[name="form-token"]').content;
export const byId = (id) => document.getElementById(id);
export const COLOURS = { safe: '#17764a', low: '#17764a', medium: '#9a5b00', high: '#9a5b00', critical: '#c3271b' };

/** Call our own API. Without a body it is a GET, with one it is a POST. */
export async function api(url, body) {
  const response = await fetch(url, body && { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Form-Token': token }, body: JSON.stringify(body) });
  if (response.status === 401) { location.href = '/login'; }
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || 'The server refused that.');
  return data;
}

export function makeMap() {
  const map = L.map('map').setView([21.1458, 79.0882], 12);
  L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', { maxZoom: 19, attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>' }).addTo(map);
  return map;
}

/** Create an element. Text is always set as text, so names cannot inject HTML. */
export function el(tag, props = {}, ...children) {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children);
  return node;
}
