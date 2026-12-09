import { useRef, useState } from "react";
import { fmt, niceTicks } from "../format.js";
import { useWidth } from "../hooks.js";

// Bars = the selected window, one per period. Grey band + dashed line = the user-chosen
// historical baseline (mean and 95% band from /api/compare). Values arrive computed.
export default function TimeChart({ points, height = 260, unit = "orders" }) {
  const ref = useRef(null);
  const [hover, setHover] = useState(null);
  const W = useWidth(ref), H = height, m = { t: 12, r: 12, b: 34, l: 44 };

  if (!points?.length) return <p className="loading">No complete periods in this window.</p>;
  const band = points[0].band_95;
  const max = Math.max(...points.map((p) => p.value || 0), band ? band[1] : 0) * 1.05;
  const ticks = niceTicks(max);
  const top = ticks[ticks.length - 1];
  const iw = W - m.l - m.r, ih = H - m.t - m.b;
  const step = iw / points.length;
  const bw = Math.max(3, Math.min(36, step - 2)); // 2px gap between bars
  const y = (v) => m.t + ih - (v / top) * ih;
  const labelEvery = Math.ceil(points.length / Math.max(2, Math.floor(iw / 64)));

  return (
    <div className="chart-box" ref={ref}>
      <svg width="100%" viewBox={`0 0 ${W} ${H}`} role="img"
           aria-label={`Bar chart of ${unit} per period with a historical baseline band`}
           onMouseLeave={() => setHover(null)}>
        <g className="axis">
          {ticks.map((t) => (
            <g key={t}>
              <line x1={m.l} x2={W - m.r} y1={y(t)} y2={y(t)} />
              <text x={m.l - 6} y={y(t) + 4} textAnchor="end">{fmt(t)}</text>
            </g>
          ))}
        </g>
        {band && (
          <>
            <rect x={m.l} width={iw} y={y(band[1])} height={Math.max(0, y(band[0]) - y(band[1]))} fill="var(--band)" />
            <line x1={m.l} x2={W - m.r} y1={y(points[0].baseline_mean)} y2={y(points[0].baseline_mean)}
                  stroke="var(--baseline)" strokeWidth="2" strokeDasharray="5 4" />
          </>
        )}
        {points.map((p, i) => {
          const x = m.l + i * step + (step - bw) / 2;
          const v = p.value || 0;
          const h = Math.max(0, y(0) - y(v));
          const r = Math.min(4, bw / 2, h);
          const out = p.outside_band;
          return (
            <g key={p.period}>
              <path
                d={`M${x},${y(0)} v${-(h - r)} q0,${-r} ${r},${-r} h${bw - 2 * r} q${r},0 ${r},${r} v${h - r} z`}
                fill="var(--series-1)" opacity={hover && hover.i !== i ? 0.55 : 1}
                stroke={out ? "var(--text-primary)" : "none"} strokeWidth={out ? 1.5 : 0}
              />
              <rect x={m.l + i * step} y={m.t} width={step} height={ih} fill="transparent"
                    onMouseEnter={() => setHover({ i, p, x: m.l + i * step + step / 2 })} />
              {i % labelEvery === 0 && (
                <text x={m.l + i * step + step / 2} y={H - m.b + 16} textAnchor="middle" className="axis"
                      style={{ fill: "var(--text-secondary)", fontSize: 11 }}>{p.period}</text>
              )}
            </g>
          );
        })}
      </svg>
      {hover && (
        <div className="tooltip" style={{ left: `${(hover.x / W) * 100}%`, top: 6, transform: "translateX(-50%)" }}>
          <div>{hover.p.period} · {hover.p.local_start} to {hover.p.local_end}</div>
          <div><b>{fmt(hover.p.value)}</b> {unit}</div>
          {hover.p.baseline_mean !== undefined && (
            <div style={{ color: "var(--text-secondary)" }}>
              Baseline {fmt(hover.p.baseline_mean, 1)} (95% band {fmt(hover.p.band_95[0], 1)}–{fmt(hover.p.band_95[1], 1)})
              {hover.p.outside_band ? " · outside band" : ""}
            </div>
          )}
        </div>
      )}
      <div className="legend">
        <span><span className="sw" style={{ background: "var(--series-1)" }} />Selected window</span>
        {band && <span><span className="sw" style={{ background: "var(--band)", border: "1px dashed var(--baseline)" }} />Baseline mean and 95% band</span>}
        {band && <span>Outlined bar = outside the baseline band</span>}
      </div>
    </div>
  );
}
