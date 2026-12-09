import { useRef, useState } from "react";
import { fmt, niceTicks, pct } from "../format.js";
import { useWidth } from "../hooks.js";

// Dot-and-whisker: rate ratios with 95% ranges on a log axis around 1 (no effect).
export function RatioChart({ rows, label = "Rate ratio per 1 SD (95% range)" }) {
  const ref = useRef(null);
  const W = useWidth(ref, 560);
  const [hover, setHover] = useState(null);
  const longest = Math.max(0, ...rows.map((r) => String(r.label).length));
  const rowH = 26, m = { t: 8, r: 16, b: 30, l: Math.min(W * 0.55, Math.max(120, longest * 6.8 + 18)) };
  const H = m.t + m.b + rows.length * rowH;
  const lo = Math.min(0.6, ...rows.map((r) => r.range_95[0])), hi = Math.max(1.6, ...rows.map((r) => r.range_95[1]));
  const x = (v) => m.l + ((Math.log(v) - Math.log(lo)) / (Math.log(hi) - Math.log(lo))) * (W - m.l - m.r);
  const ticks = [0.5, 0.67, 0.8, 1, 1.25, 1.5, 2].filter((t) => t >= lo && t <= hi);
  return (
    <div className="chart-box" ref={ref}>
      <svg width="100%" viewBox={`0 0 ${W} ${H}`} role="img" aria-label={label} onMouseLeave={() => setHover(null)}>
        <g className="axis">
          {ticks.map((t) => (
            <g key={t}>
              <line x1={x(t)} x2={x(t)} y1={m.t} y2={H - m.b} strokeDasharray={t === 1 ? "0" : "2 3"}
                    style={{ stroke: t === 1 ? "var(--text-tertiary)" : "var(--grid)" }} />
              <text x={x(t)} y={H - m.b + 16} textAnchor="middle">{t}</text>
            </g>
          ))}
        </g>
        {rows.map((r, i) => {
          const cy = m.t + i * rowH + rowH / 2;
          const clear = r.range_95[0] > 1 || r.range_95[1] < 1;
          return (
            <g key={r.field} onMouseEnter={() => setHover({ r, y: cy })}>
              <rect x={0} y={cy - rowH / 2} width={W} height={rowH} fill="transparent" />
              <text x={m.l - 10} y={cy + 4} textAnchor="end" style={{ fill: "var(--text-primary)", fontSize: 12 }}>{r.label}</text>
              <line x1={x(r.range_95[0])} x2={x(r.range_95[1])} y1={cy} y2={cy} stroke="var(--series-1)" strokeWidth="2" />
              <circle cx={x(r.irr_per_sd)} cy={cy} r="5" fill={clear ? "var(--series-1)" : "var(--surface-1)"}
                      stroke="var(--series-1)" strokeWidth="2" />
            </g>
          );
        })}
      </svg>
      {hover && (
        <div className="tooltip" style={{ left: m.l, top: hover.y + 14 }}>
          <b>{hover.r.label}</b>: {fmt(hover.r.irr_per_sd, 2)} ({fmt(hover.r.range_95[0], 2)}–{fmt(hover.r.range_95[1], 2)}), p = {fmt(hover.r.p, 3)}
        </div>
      )}
      <div className="legend">
        <span>{label}. Filled dot = range excludes 1. Right of 1 = higher eviction rate.</span>
      </div>
    </div>
  );
}

// Horizontal bars (one measure, categories). 2px gap between bars, 4px rounded data-end.
export function HBarChart({ rows, valueKey, labelKey, digits = 1, unit = "", note }) {
  const ref = useRef(null);
  const W = useWidth(ref, 520);
  const [hover, setHover] = useState(null);
  const longest = Math.max(0, ...rows.map((r) => String(r[labelKey]).length));
  const rowH = 28, m = { t: 4, r: 56, b: 6, l: Math.min(W * 0.5, Math.max(90, longest * 6.8 + 16)) };
  const H = m.t + m.b + rows.length * rowH;
  const max = Math.max(...rows.map((r) => r[valueKey] || 0)) || 1;
  const x = (v) => ((W - m.l - m.r) * v) / max;
  return (
    <div className="chart-box" ref={ref}>
      <svg width="100%" viewBox={`0 0 ${W} ${H}`} role="img" aria-label={note || "Bar chart"} onMouseLeave={() => setHover(null)}>
        {rows.map((r, i) => {
          const y = m.t + i * rowH;
          const w = Math.max(1, x(r[valueKey] || 0));
          const rr = Math.min(4, w);
          return (
            <g key={r[labelKey]} onMouseEnter={() => setHover({ r, y })}>
              <text x={m.l - 8} y={y + rowH / 2 + 4} textAnchor="end" style={{ fill: "var(--text-primary)", fontSize: 12 }}>{r[labelKey]}</text>
              <path d={`M${m.l},${y + 3} h${w - rr} q${rr},0 ${rr},${rr} v${rowH - 8 - 2 * rr} q0,${rr} ${-rr},${rr} h${-(w - rr)} z`}
                    fill="var(--series-1)" opacity={hover && hover.r !== r ? 0.55 : 1} />
              <text x={m.l + w + 6} y={y + rowH / 2 + 4} style={{ fill: "var(--text-secondary)", fontSize: 12 }}>{fmt(r[valueKey], digits)}</text>
            </g>
          );
        })}
      </svg>
      {hover && hover.r.tip && <div className="tooltip" style={{ left: m.l, top: hover.y + rowH }}>{hover.r.tip}</div>}
      {note && <div className="legend"><span>{note}{unit ? ` (${unit})` : ""}</span></div>}
    </div>
  );
}

// Point + range per row on a linear axis (e.g. expected orders with an 80% range).
export function RangeChart({ rows, note, digits = 1, ref2 }) {
  const ref = useRef(null);
  const W = useWidth(ref, 520);
  const [hover, setHover] = useState(null);
  const rowH = 24, m = { t: 6, r: 20, b: 26, l: Math.min(190, W * 0.38) };
  const H = m.t + m.b + rows.length * rowH;
  const max = Math.max(...rows.map((r) => r.hi)) * 1.05 || 1;
  const ticks = niceTicks(max);
  const top = ticks[ticks.length - 1];
  const x = (v) => m.l + (v / top) * (W - m.l - m.r);
  return (
    <div className="chart-box" ref={ref}>
      <svg width="100%" viewBox={`0 0 ${W} ${H}`} role="img" aria-label={note || "Range chart"} onMouseLeave={() => setHover(null)}>
        <g className="axis">
          {ticks.map((t) => (
            <g key={t}>
              <line x1={x(t)} x2={x(t)} y1={m.t} y2={H - m.b} />
              <text x={x(t)} y={H - m.b + 16} textAnchor="middle">{fmt(t)}</text>
            </g>
          ))}
        </g>
        {rows.map((r, i) => {
          const cy = m.t + i * rowH + rowH / 2;
          return (
            <g key={r.label} onMouseEnter={() => setHover({ r, y: cy })} opacity={hover && hover.r !== r ? 0.55 : 1}>
              <rect x={0} y={cy - rowH / 2} width={W} height={rowH} fill="transparent" />
              <text x={m.l - 8} y={cy + 4} textAnchor="end" style={{ fill: "var(--text-primary)", fontSize: 12 }}>{r.label}</text>
              <line x1={x(r.lo)} x2={x(r.hi)} y1={cy} y2={cy} stroke="var(--series-1)" strokeWidth="6" strokeLinecap="round" opacity="0.3" />
              {r.ref !== undefined && <line x1={x(r.ref)} x2={x(r.ref)} y1={cy - 7} y2={cy + 7} stroke="var(--baseline)" strokeWidth="2" />}
              <circle cx={x(r.v)} cy={cy} r="5" fill="var(--series-1)" stroke="var(--surface-1)" strokeWidth="2" />
            </g>
          );
        })}
      </svg>
      {hover && <div className="tooltip" style={{ left: m.l, top: hover.y + 12 }}>{hover.r.tip}</div>}
      <div className="legend">
        <span><span className="sw" style={{ background: "var(--series-1)", borderRadius: "50%", width: 10 }} />Expected</span>
        <span><span className="sw" style={{ background: "var(--series-1)", opacity: 0.3 }} />80% range</span>
        {rows[0]?.ref !== undefined && <span><span className="sw" style={{ background: "var(--baseline)", width: 3 }} />{ref2 || "Recent pace"}</span>}
        {note && <span>{note}</span>}
      </div>
    </div>
  );
}

// Columns around zero (e.g. correlation by lag); hollow = not significant.
export function LagChart({ rows, note, sig = 0.05 }) {
  const ref = useRef(null);
  const W = useWidth(ref, 520);
  const [hover, setHover] = useState(null);
  const H = 170, m = { t: 10, r: 10, b: 30, l: 40 };
  const lim = Math.max(0.3, ...rows.map((r) => Math.abs(r.v)));
  const y = (v) => m.t + ((lim - v) / (2 * lim)) * (H - m.t - m.b);
  const step = (W - m.l - m.r) / rows.length;
  const bw = Math.min(32, step - 6);
  return (
    <div className="chart-box" ref={ref}>
      <svg width="100%" viewBox={`0 0 ${W} ${H}`} role="img" aria-label={note || "Lag chart"} onMouseLeave={() => setHover(null)}>
        <g className="axis">
          {[-lim, 0, lim].map((t) => (
            <g key={t}>
              <line x1={m.l} x2={W - m.r} y1={y(t)} y2={y(t)} style={t === 0 ? { stroke: "var(--text-tertiary)" } : {}} />
              <text x={m.l - 6} y={y(t) + 4} textAnchor="end">{fmt(t, 2)}</text>
            </g>
          ))}
        </g>
        {rows.map((r, i) => {
          const cx = m.l + i * step + step / 2;
          const y0 = y(0), y1 = y(r.v);
          const s = r.p < sig;
          return (
            <g key={r.label} onMouseEnter={() => setHover({ r, x: cx })}>
              <rect x={cx - step / 2} y={m.t} width={step} height={H - m.t - m.b} fill="transparent" />
              <rect x={cx - bw / 2} y={Math.min(y0, y1)} width={bw} height={Math.max(1, Math.abs(y1 - y0))} rx="3"
                    fill={s ? "var(--series-1)" : "var(--surface-1)"} stroke="var(--series-1)" strokeWidth="1.5"
                    opacity={hover && hover.r !== r ? 0.55 : 1} />
              <text x={cx} y={H - m.b + 16} textAnchor="middle" style={{ fill: "var(--text-secondary)", fontSize: 11 }}>{r.label}</text>
            </g>
          );
        })}
      </svg>
      {hover && <div className="tooltip" style={{ left: `${(hover.x / W) * 100}%`, top: 4, transform: "translateX(-50%)" }}>
        {hover.r.tip}</div>}
      <div className="legend">
        <span><span className="sw" style={{ background: "var(--series-1)" }} />p &lt; {sig}</span>
        <span><span className="sw" style={{ border: "1.5px solid var(--series-1)" }} />not significant</span>
        {note && <span>{note}</span>}
      </div>
    </div>
  );
}

// One 100% bar split into parts (categorical, fixed order), with legend + direct labels for big parts.
const CAT = ["--series-1", "--series-2", "--cat-3", "--cat-4", "--cat-5"];
export function StackBar({ parts, note }) {
  const ref = useRef(null);
  const W = useWidth(ref, 520);
  const [hover, setHover] = useState(null);
  const H = 40;
  const total = parts.reduce((a, p) => a + (p.v || 0), 0) || 1;
  let acc = 0;
  return (
    <div className="chart-box" ref={ref}>
      <svg width="100%" viewBox={`0 0 ${W} ${H}`} role="img" aria-label={note || "Share bar"} onMouseLeave={() => setHover(null)}>
        {parts.map((p, i) => {
          const x0 = (acc / total) * W; acc += p.v || 0;
          const w = Math.max(0, ((p.v || 0) / total) * W - 2);
          return (
            <g key={p.label} onMouseEnter={() => setHover({ p, x: x0 + w / 2 })}>
              <rect x={x0} y={4} width={w} height={H - 8} rx="4" fill={`var(${CAT[i % CAT.length]})`}
                    opacity={hover && hover.p !== p ? 0.55 : 1} />
            </g>
          );
        })}
      </svg>
      {hover && <div className="tooltip" style={{ left: `${(hover.x / W) * 100}%`, top: H, transform: "translateX(-50%)" }}>
        <b>{hover.p.label}</b>: {pct(hover.p.v / total)}{hover.p.tip ? ` · ${hover.p.tip}` : ""}</div>}
      <div className="legend">
        {parts.map((p, i) => <span key={p.label}><span className="sw" style={{ background: `var(${CAT[i % CAT.length]})` }} />{p.label} <b style={{ color: "var(--text-primary)" }}>{pct(p.v / total)}</b></span>)}
      </div>
    </div>
  );
}

// Tiny trend line for a stat (no axes); last point marked.
export function Sparkline({ values, width = 120, height = 32 }) {
  const v = (values || []).filter((x) => x !== null && x !== undefined);
  if (v.length < 2) return null;
  const max = Math.max(...v), min = Math.min(...v);
  const x = (i) => 2 + (i / (v.length - 1)) * (width - 4);
  const y = (n) => 3 + (1 - (n - min) / (max - min || 1)) * (height - 6);
  const d = v.map((n, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(n).toFixed(1)}`).join("");
  return (
    <svg className="spark" width={width} height={height} viewBox={`0 0 ${width} ${height}`} aria-hidden="true">
      <path d={`${d}L${x(v.length - 1)},${height}L${x(0)},${height}Z`} fill="var(--series-1)" opacity="0.12" />
      <path d={d} fill="none" stroke="var(--series-1)" strokeWidth="2" strokeLinejoin="round" />
      <circle cx={x(v.length - 1)} cy={y(v[v.length - 1])} r="3" fill="var(--series-1)" />
    </svg>
  );
}
