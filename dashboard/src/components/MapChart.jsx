import { useMemo, useRef, useState } from "react";
import { geoMercator, geoPath } from "d3-geo";
import { fmt } from "../format.js";
import { useWidth } from "../hooks.js";

const SEQ = ["--seq-1", "--seq-2", "--seq-3", "--seq-4", "--seq-5", "--seq-6", "--seq-7"];

// Choropleth of one measure/indicator per ward or neighbourhood (values from /api/map).
// diverging: values centred on `mid` (e.g. 1 for "share now / share before", 0 for an index):
// blue below, grey at the midpoint, red above. Otherwise one blue ramp in 7 quantile steps.
// Low-confidence places (few orders or renters) are drawn faded and listed as such.
export default function MapChart({ geo, values, onSelect, selectedId, diverging = false, mid = 0, digits = 1, unit = "", highlight = null, height = 0.62 }) {
  const ref = useRef(null);
  const W = useWidth(ref, 620);
  const H = Math.round(W * height);
  const [hover, setHover] = useState(null);

  const byId = useMemo(() => {
    const m = new Map();
    (values || []).forEach((v) => m.set(v.site_id || v.zone, v));
    return m;
  }, [values]);

  const { path, scale, legend, lo, hi } = useMemo(() => {
    const proj = geoMercator().fitSize([W, H], geo);
    const path = geoPath(proj);
    const vals = (values || []).map((v) => v.value).filter((v) => v !== null && v !== undefined).sort((a, b) => a - b);
    if (!vals.length) return { path, scale: () => "var(--surface-2)", legend: [] };
    if (diverging) {
      const span = Math.max(Math.abs(vals[0] - mid), Math.abs(vals[vals.length - 1] - mid)) || 1;
      const steps = [-1, -0.6, -0.2, 0.2, 0.6, 1];
      const col = (v) => {
        const t = (v - mid) / span;
        if (Math.abs(t) < 0.2) return "var(--div-mid)";
        const c = t < 0 ? "var(--div-neg)" : "var(--div-pos)";
        const a = Math.abs(t) >= 0.6 ? 1 : 0.55;
        return `color-mix(in srgb, ${c} ${a * 100}%, var(--div-mid))`;
      };
      return { path, scale: col, legend: steps.map((s) => ({ v: mid + s * span, c: col(mid + s * span * 0.99) })) };
    }
    const q = (p) => vals[Math.min(vals.length - 1, Math.floor(p * vals.length))];
    const cuts = [1, 2, 3, 4, 5, 6].map((i) => q(i / 7));
    const col = (v) => `var(${SEQ[cuts.filter((c) => v >= c).length]})`;
    return { path, scale: col, lo: vals[0], hi: vals[vals.length - 1],
             legend: [vals[0], ...cuts].map((v, i) => ({ v, c: `var(${SEQ[i]})` })) };
  }, [geo, values, W, H, diverging, mid]);

  if (!geo) return <p className="loading">Loading boundaries…</p>;
  const low = (values || []).filter((v) => v.low_confidence).length;

  return (
    <div className="chart-box" ref={ref}>
      <svg width="100%" viewBox={`0 0 ${W} ${H}`} role="img" aria-label="Map of Toronto shaded by the selected measure"
           onMouseLeave={() => setHover(null)}>
        {[...geo.features].sort((a, b) => (highlight?.has(a.properties.id) ? 1 : 0) - (highlight?.has(b.properties.id) ? 1 : 0)).map((f) => {
          const id = f.properties.id;
          const v = byId.get(id);
          const val = v?.value;
          const sel = selectedId === id;
          const hl = highlight?.get(id);
          const dim = highlight && !hl;
          return (
            <path key={id} d={path(f)}
                  fill={val === null || val === undefined ? "var(--surface-2)" : scale(val)}
                  fillOpacity={dim ? 0.25 : v?.low_confidence ? 0.45 : 1}
                  stroke={sel || hl ? "var(--text-primary)" : "var(--surface-1)"} strokeWidth={sel ? 2.5 : hl ? 2 : 0.8}
                  style={{ cursor: onSelect ? "pointer" : "default" }}
                  onMouseMove={(e) => {
                    const r = ref.current.getBoundingClientRect();
                    setHover({ x: e.clientX - r.left, y: e.clientY - r.top, name: f.properties.name, v, hl });
                  }}
                  onClick={() => onSelect && onSelect(id, f.properties.name)} />
          );
        })}
      </svg>
      {hover && (
        <div className="tooltip" style={{ left: hover.x + 12, top: hover.y + 12 }}>
          <div><b>{hover.name}</b></div>
          <div>{fmt(hover.v?.value, digits)} {unit}</div>
          {hover.hl && <div style={{ color: "var(--text-primary)", fontWeight: 600 }}>{hover.hl}</div>}
          {hover.v?.status && <div style={{ color: "var(--text-secondary)" }}>{hover.v.status.replace("_", " ")}</div>}
          {hover.v?.low_confidence && <div style={{ color: "var(--text-secondary)" }}>Low confidence: few orders or renters</div>}
          {onSelect && <div style={{ color: "var(--text-tertiary)" }}>Click to select</div>}
        </div>
      )}
      <div className="legend">
        <span className="ramp">{legend.map((l, i) => <span key={i} style={{ background: l.c }} />)}</span>
        <span>{fmt(lo ?? legend[0]?.v, digits)} → {fmt(hi ?? legend[legend.length - 1]?.v, digits)} {unit}
          {diverging ? ` (grey ≈ ${mid})` : " (7 equal-count steps)"}</span>
        {low > 0 && !highlight && <span>Faded: {low} low-confidence places</span>}
        {highlight && <span>Outlined: {highlight.size} places flagged by the signal</span>}
      </div>
    </div>
  );
}
