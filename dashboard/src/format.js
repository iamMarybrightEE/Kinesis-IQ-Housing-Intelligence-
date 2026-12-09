// Display formatting only (no measure logic).
export const fmt = (v, digits = 0) =>
  v === null || v === undefined || Number.isNaN(v)
    ? "—"
    : Number(v).toLocaleString("en-CA", { maximumFractionDigits: digits, minimumFractionDigits: digits });

export const pct = (v, digits = 0) => (v === null || v === undefined ? "—" : `${fmt(v * 100, digits)}%`);

export const money = (v) => (v === null || v === undefined ? "—" : `$${fmt(v, 0)}`);

export function niceTicks(max, count = 4) {
  if (!max || max <= 0) return [0, 1];
  const raw = max / count;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= raw) || raw;
  const out = [];
  for (let v = 0; v <= max + 1e-9; v += step) out.push(+v.toFixed(6));
  if (out[out.length - 1] < max) out.push(+(out[out.length - 1] + step).toFixed(6));
  return out;
}

