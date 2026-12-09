// The dashboard's only data source. Every value is computed by the Pod 1 API from
// registered measures and indicators; nothing here calculates a measure.
const BASE = import.meta.env.VITE_API_BASE || "";

const cache = new Map();

export async function get(path, params = {}) {
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v === undefined || v === null || v === "") continue;
    q.set(k, typeof v === "object" ? JSON.stringify(v) : String(v));
  }
  const url = `${BASE}/api/${path}${q.toString() ? `?${q}` : ""}`;
  if (cache.has(url)) return cache.get(url);
  const p = fetch(url).then(async (r) => {
    if (!r.ok) {
      const body = await r.json().catch(() => ({}));
      throw new Error(body.detail || `${r.status} ${r.statusText}`);
    }
    return r.json();
  });
  cache.set(url, p);
  p.catch(() => cache.delete(url));
  return p;
}

export function placeParams(place) {
  if (!place || place.kind === "city") return {};
  return place.kind === "ward" ? { site_id: place.id } : { zone: place.id };
}
