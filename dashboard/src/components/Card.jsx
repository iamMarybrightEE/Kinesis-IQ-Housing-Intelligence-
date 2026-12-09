import { useRef, useState } from "react";
import { toPng } from "html-to-image";
import Icon from "./Icons.jsx";

// A panel with a title, icon actions (chart/table toggle, PNG export for the report)
// and an optional one-line caption shown as a tooltip on the title.
export default function Card({ title, sub, children, table, name, actions, className = "" }) {
  const ref = useRef(null);
  const [showTable, setShowTable] = useState(false);
  const exportPng = async () => {
    if (!ref.current) return;
    const bg = getComputedStyle(document.documentElement).getPropertyValue("--surface").trim() || "#fff";
    // Export at the card's own height (grid rows stretch it) and without controls or help toggles.
    const el = ref.current, prev = el.style.alignSelf;
    el.style.alignSelf = "start";
    const url = await toPng(el, { pixelRatio: 2, backgroundColor: bg,
      filter: (n) => !(n.classList && (n.classList.contains("card-actions") || n.classList.contains("info"))) })
      .finally(() => { el.style.alignSelf = prev; });
    const a = document.createElement("a");
    a.href = url;
    a.download = `${name || title.toLowerCase().replace(/[^a-z0-9]+/g, "_")}.png`;
    a.click();
  };
  return (
    <section className={`card ${className}`} ref={ref}>
      <header className="card-head">
        <div className="card-title">
          <h2>{title}</h2>
          {sub && <p className="sub">{sub}</p>}
        </div>
        <div className="card-actions">
          {actions}
          {table && (
            <button type="button" className="icon-btn" onClick={() => setShowTable((s) => !s)} aria-pressed={showTable}
                    aria-label={showTable ? "Show chart" : "Show table"} title={showTable ? "Show chart" : "Show table"}>
              <Icon name={showTable ? "chart" : "table"} size={16} />
            </button>
          )}
          <button type="button" className="icon-btn" onClick={exportPng} aria-label="Download as PNG" title="Download as PNG">
            <Icon name="download" size={16} />
          </button>
        </div>
      </header>
      <div className="card-body">{showTable && table ? table : children}</div>
    </section>
  );
}

export function DataTable({ columns, rows }) {
  return (
    <div className="table-wrap">
      <table className="data">
        <thead>
          <tr>
            {columns.map((c) => <th key={c.key} className={c.num ? "num" : ""}>{c.label}</th>)}
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i}>
              {columns.map((c) => <td key={c.key} className={c.num ? "num" : ""}>{c.render ? c.render(r) : r[c.key]}</td>)}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function Status({ status }) {
  const STATUS = {
    accelerating: ["up", "arrowUp", "Accelerating"],
    decelerating: ["down", "arrowDown", "Slowing"],
    stable: ["flat", null, "Stable"],
    shifting_in: ["up", "arrowUp", "Shifting in"],
    shifting_out: ["down", "arrowDown", "Shifting out"],
  };
  const s = STATUS[status];
  if (!s) return null;
  return <span className={`badge badge-${s[0]}`}>{s[1] && <Icon name={s[1]} size={12} />}{s[2]}</span>;
}
