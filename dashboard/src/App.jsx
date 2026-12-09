import { useEffect, useMemo, useState } from "react";
import { toPng } from "html-to-image";
import { placeParams } from "./api.js";
import { useApi } from "./hooks.js";
import { fmt, money, pct } from "./format.js";
import Card, { DataTable, Status } from "./components/Card.jsx";
import Icon from "./components/Icons.jsx";
import TimeChart from "./components/TimeChart.jsx";
import MapChart from "./components/MapChart.jsx";
import { HBarChart, LagChart, RangeChart, RatioChart, StackBar } from "./components/Charts.jsx";

const PRESETS = [
  { key: "eviction", label: "Eviction orders", rate: "eviction_rate" },
  { key: "nonpayment", label: "Non-payment orders", rate: "nonpayment_rate" },
  { key: "all", label: "All LTB orders", rate: "order_rate" },
  { key: "agi", label: "Above-guideline rent rises", rate: null },
];
const MAP_METRICS = [
  { key: "eviction_rate", label: "Eviction orders per 1,000 renters", unit: "per 1,000", window: true },
  { key: "nonpayment_rate", label: "Non-payment orders per 1,000 renters", unit: "per 1,000", window: true },
  { key: "vulnerability_index", label: "Tenant vulnerability (census)", unit: "SD", diverging: true, mid: 0, window: false },
  { key: "concentration_shift", label: "Change in share of the city’s orders", unit: "×", diverging: true, mid: 1, window: true, shift: true },
];
// Data run Jan 5 – Jul 31, 2026 (end dates exclusive). Baseline = everything before the window.
const WINDOWS = [
  { key: "jul", label: "July", win: { start: "2026-07-01", end: "2026-08-01" }, base: { start: "2026-01-05", end: "2026-07-01" } },
  { key: "q", label: "May–Jul", win: { start: "2026-05-01", end: "2026-08-01" }, base: { start: "2026-01-05", end: "2026-05-01" } },
  { key: "h", label: "Apr–Jul", win: { start: "2026-04-01", end: "2026-08-01" }, base: { start: "2026-01-05", end: "2026-04-01" } },
];
const RES = ["week", "month", "quarter", "year"];
const TABS = [
  ["overview", "Overview"], ["who", "Who"], ["why", "Order details"],
  ["forecast", "Where next"], ["bigpicture", "Big Picture"], ["limits", "Definitions & limits"],
];
// One factual line under each page title.
const LEDE = {
  overview: "Where Landlord and Tenant Board orders fall across Toronto, and how the pace compares with earlier in 2026.",
  who: "Which neighbourhood characteristics go with higher eviction rates. Places, not people; associations, not causes.",
  why: "Outcomes, attendance, arrears and grounds read from the order PDFs after names and unit numbers were masked.",
  forecast: "Expected eviction orders for the next four weeks by ward, and how each forecasting method scored when back-tested.",
  bigpicture: "Pod 1 orders read alongside the other pods’ data: building evaluations, 311 complaints and shelter use.",
  limits: "How each headline number is defined, and what these figures cannot tell you. Read both before quoting a number.",
};

function BrandMark({ size = 22 }) {
  // The KinesisIQ arc-and-dot mark, redrawn as a vector.
  return (
    <svg className="brand-mark" width={Math.round(size * 0.82)} height={size} viewBox="0 0 18 22" fill="none" aria-hidden="true">
      <path d="M14.6 3.4A8.2 8.2 0 0 0 5.9 16.6" stroke="currentColor" strokeWidth="3.2" strokeLinecap="round" />
      <circle cx="9.1" cy="19.6" r="2.1" fill="currentColor" />
    </svg>
  );
}

// How each early-warning signal is summarised and drawn on the map.
const SIGNALS = {
  ward_shift: {
    short: "Ward shifts", level: "ward", metric: "concentration_shift",
    value: (t) => t.length,
    sub: (t) => `${t.filter((x) => x.direction === "in").length} in, ${t.filter((x) => x.direction === "out").length} out`,
    places: (t) => t.map((x) => [x.place, x.name, `${x.direction === "in" ? "rising" : "falling"} ${fmt(x.ratio, 2)}×`]),
  },
  sustained_acceleration: {
    short: "Speeding up", level: "ward", metric: "eviction_rate",
    value: (t) => t.length, sub: (t) => (t.length ? "two months running" : "nowhere, two months running"),
    places: (t) => t.map((x) => [x.place, x.name, "accelerating"]),
  },
  vulnerable_high: {
    short: "Vulnerable and high", level: "neighbourhood", metric: "vulnerability_index",
    value: (t) => t.length, sub: () => "neighbourhoods",
    places: (t) => t.map((x) => [x.place, x.name, `${fmt(x.eviction_rate, 0)} / 1,000`]),
  },
  above_expected: {
    short: "Above census expectation", level: "neighbourhood", metric: "eviction_rate",
    value: (t) => t.length, sub: () => "neighbourhoods",
    places: (t) => t.map((x) => [x.place, x.name, `${fmt(x.ratio, 1)}×`]),
  },
  building_watch: {
    short: "Buildings to watch", level: "ward", metric: "eviction_rate",
    value: (t) => t.buildings, sub: (t) => `${fmt(t.units)} units`,
    places: (t) => t.by_ward.map((x) => [x.place, x.name, `${x.buildings} bldg`]),
  },
  agi_pressure: {
    short: "Rent-rise pressure", level: "ward", metric: "eviction_rate",
    value: (t) => `${fmt(t.total_units / 1000, 1)}k`, sub: () => "units under L5",
    places: (t) => t.top.map((x) => [x.place, x.name, `${fmt(x.units)} units`]),
  },
  landlord_grounds: {
    short: "No-fault evictions", level: "ward", metric: "eviction_rate",
    value: (t) => (t.city.ratio ? `${fmt(t.city.ratio, 2)}×` : "–"),
    sub: (t) => (t.sparse ? "own use + renovation, city pace" : `${t.wards.length} wards speeding up`),
    places: (t) => t.wards.map((x) => [x.place, x.name, `${fmt(x.ratio, 1)}× pace`]),
  },
};
const fired = (s) => {
  const t = s.triggered;
  if (Array.isArray(t)) return t.length > 0;
  if (s.key === "building_watch") return t.buildings > 0;
  if (s.key === "agi_pressure") return t.total_units > 0;
  if (s.key === "landlord_grounds") return t.city.fires || t.wards.length > 0;
  return false;
};

function Stat({ label, value, children, foot, delta }) {
  return (
    <div className="stat">
      <div className="stat-value">{value}</div>
      <div className="stat-label">{label}</div>
      {delta}
      {children}
      {foot && <div className="stat-foot">{foot}</div>}
    </div>
  );
}

// "5 Jan – 30 Apr" for a window whose end date is exclusive.
const MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const day = (iso, back = 0) => { const d = new Date(`${iso}T12:00:00`); d.setDate(d.getDate() - back); return d; };
const dmy = (d) => `${d.getDate()} ${MON[d.getMonth()]}`;
const spanLabel = (w) => `${dmy(day(w.start))} – ${dmy(day(w.end, 1))}`;

// Change against the comparison window, as computed by the API (/api/change); this only displays it.
// Up is shown in red because every headline figure here is a measure of distress.
function Delta({ change, base }) {
  const pct = change?.change_pct;
  if (pct === undefined || pct === null) return null;
  const flat = Math.abs(pct) < 0.5;
  const cls = flat ? "flat" : pct > 0 ? "up" : "down";
  return (
    <div className={`delta delta-${cls}`}>
      {!flat && <Icon name={pct > 0 ? "arrowUp" : "arrowDown"} size={13} />}
      <b>{flat ? "No change" : `${Math.abs(pct).toFixed(Math.abs(pct) < 10 ? 1 : 0)}%`}</b>
      <span>{change.per_day ? "per day " : ""}vs {spanLabel(base)}</span>
    </div>
  );
}

function Info({ children, label = "How to read this" }) {
  return (
    <details className="info">
      <summary><Icon name="info" size={15} />{label}</summary>
      <div>{children}</div>
    </details>
  );
}

function Loading({ s }) {
  if (s?.error) return <p className="err">{String(s.error.message || s.error)}</p>;
  return <div className="skeleton" aria-label="Loading" />;
}

export default function App() {
  const meta = useApi("meta", {});
  const [tab, setTab] = useState((window.location.hash || "#overview").slice(1));
  const [place, setPlace] = useState({ kind: "city", id: null, name: "Toronto" });
  const [preset, setPreset] = useState("eviction");
  const [res, setRes] = useState("week");
  const q = new URLSearchParams(window.location.search);
  const [win, setWin] = useState({ start: q.get("start") || "2026-05-01", end: q.get("end") || "2026-08-01" });
  const [base, setBase] = useState({ start: q.get("bstart") || "2026-01-05", end: q.get("bend") || "2026-05-01" });
  const [level, setLevel] = useState("ward");
  const [metric, setMetric] = useState("eviction_rate");
  const [signal, setSignal] = useState(null);
  const [showSettings, setShowSettings] = useState(false);

  useEffect(() => {
    window.history.replaceState(null, "", `${window.location.search}#${tab}`);
  }, [tab]);

  const pp = placeParams(place);
  const p = PRESETS.find((x) => x.key === preset);
  const mm = MAP_METRICS.find((x) => x.key === metric);
  const winKey = WINDOWS.find((w) => w.win.start === win.start && w.win.end === win.end && w.base.start === base.start && w.base.end === base.end)?.key;

  const compare = useApi("compare", { key: preset, start: win.start, end: win.end, baseline_start: base.start,
    baseline_end: base.end, resolution: res, ...pp });
  const total = useApi("value", { key: preset, start: win.start, end: win.end, ...pp });
  const rate = useApi("value", { key: p.rate, start: win.start, end: win.end, ...pp }, !!p.rate);
  const cmp = { start: win.start, end: win.end, baseline_start: base.start, baseline_end: base.end, ...pp };
  const totalC = useApi("change", { key: preset, per_day: true, ...cmp });
  const rateC = useApi("change", { key: p.rate, per_day: true, ...cmp }, !!p.rate);
  const rateKey = p.rate || "eviction_rate";
  const wardRates = useApi("map", { key: rateKey, level: "ward", start: win.start, end: win.end });
  const arrearsNow = useApi("value", { key: "ltb_detail_median", start: win.start, end: win.end, ...pp,
    params: { field: "arrears", applications: ["L1"] } });
  const arrearsC = useApi("change", { key: "ltb_detail_median", ...cmp, params: { field: "arrears", applications: ["L1"] } });
  const geo = useApi(`geo/${level}`, {});
  const map = useApi("map", { key: metric, level, ...(mm.window ? { start: win.start, end: win.end } : {}),
    ...(mm.shift ? { params: { count: preset, baseline_start: base.start, baseline_end: base.end } } : {}) });

  const who = useApi("results/who", {});
  const types = useApi("results/types", {});
  const fc = useApi("results/forecast", {});
  const bp = useApi("results/big_picture", {});
  const sig = useApi("results/signals", {});

  // Order-PDF measures: fetched only when that tab is open.
  const onWhy = tab === "why";
  const det = (key, params) => useApi("value", { key, start: win.start, end: win.end, ...pp, params }, onWhy);
  const absent = det("ltb_detail_share", { field: "tenantpresent", value: false, applications: ["L1"] });
  const evicted = det("ltb_detail_share", { field: "outcome", value: "eviction", applications: ["L1"] });
  const plan = det("ltb_detail_share", { field: "outcome", value: "paymentplan", applications: ["L1"] });
  const paid = det("ltb_detail_share", { field: "outcome", value: "discontinued", applications: ["L1"] });
  const cond = det("ltb_detail_share", { field: "outcome", value: "conditions", applications: ["L1"] });
  const otherOutcome = det("ltb_detail_share", { field: "outcome", not_in: ["eviction", "paymentplan", "discontinued", "conditions"], applications: ["L1"] });
  const arrears = det("ltb_detail_median", { field: "arrears", applications: ["L1"] });
  const units = det("ltb_units_affected", { applications: ["L5"] });
  const grounds = ["ownuse", "persistentlate", "interference", "damage", "safety", "illegal", "renovation"].map((g) => ({
    g, s: det("ltb_detail_share", { field: "grounds", value: g, applications: ["L2"] }),
  }));

  const places = meta.data?.places;
  const wardName = useMemo(() => new Map((places?.wards || []).map((w) => [w.site_id, w.name])), [places]);
  const selectPlace = (id, name) => setPlace({ kind: level === "ward" ? "ward" : "neighbourhood", id, name });
  const acc = compare.data?.acceleration;
  const topWard = wardRates.data?.values?.filter((v) => v.value !== null && !v.low_confidence)
    .sort((a, b) => b.value - a.value)[0];

  const active = sig.data && signal ? sig.data.signals.find((s) => s.key === signal) : null;
  const activePlaces = active ? SIGNALS[active.key].places(active.triggered) : [];
  const highlight = active ? new Map(activePlaces.map(([id, name, v]) => [id, `${SIGNALS[active.key].short}: ${v}`])) : null;
  const pickSignal = (s) => {
    if (signal === s.key) return setSignal(null);
    const m = SIGNALS[s.key];
    setSignal(s.key);
    setLevel(m.level);
    setMetric(m.metric);
  };
  const firing = sig.data ? sig.data.signals.filter(fired).length : null;
  const toggleTheme = () => {
    const now = document.documentElement.getAttribute("data-theme")
      || (window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
    document.documentElement.setAttribute("data-theme", now === "dark" ? "light" : "dark");
  };

  return (
    <div className="app">
      <header className="topbar">
        <div className="topbar-inner">
          <span className="brand" aria-label="KinesisIQ">
            <BrandMark />
            <span className="brand-word">Kinesis<b>IQ</b></span>
          </span>
          <span className="product">
            <span className="product-name">Tenant Distress</span>
            <span className="product-meta">Pod 1 · Toronto LTB orders, Jan–Jul 2026</span>
          </span>
          <div className="topbar-actions">
            <button type="button" className="bar-btn" onClick={toggleTheme} aria-label="Switch light or dark theme" title="Switch light or dark theme">
              <Icon name="theme" size={17} /><span>Theme</span>
            </button>
            <button type="button" className="bar-btn" aria-label="Download this page as PNG" title="Download this page as PNG"
                    onClick={async () => {
                      const el = document.querySelector(".main");
                      const bg = getComputedStyle(document.documentElement).getPropertyValue("--canvas").trim() || "#fff";
                      const url = await toPng(el, { pixelRatio: 2, backgroundColor: bg, style: { margin: "0" },
                        filter: (n) => !(n.classList && (n.classList.contains("card-actions") || n.classList.contains("icon-btn"))) });
                      const a = document.createElement("a");
                      a.href = url; a.download = `dashboard_${tab}.png`; a.click();
                    }}>
              <Icon name="download" size={17} /><span>Export page</span>
            </button>
          </div>
        </div>
      </header>

      <nav className="tabs" aria-label="Sections">
        <div className="tabs-inner">
          {TABS.map(([k, label]) => (
            <button key={k} type="button" className="tab" aria-current={tab === k ? "page" : undefined} onClick={() => setTab(k)}>
              {label}
            </button>
          ))}
        </div>
        <div className="filterbar">
          <div className="filterbar-inner" role="group" aria-label="Filters">
            <label className="ctl"><span>Place</span>
              <select className="ctl-select" value={place.kind === "city" ? "city" : `${place.kind}:${place.id}`}
                      onChange={(e) => {
                        const v = e.target.value;
                        if (v === "city") return setPlace({ kind: "city", id: null, name: "Toronto" });
                        const [kind, id] = v.split(":");
                        const list = kind === "ward" ? places.wards : places.neighbourhoods;
                        const f = list.find((x) => (x.site_id || x.zone) === id);
                        setPlace({ kind, id, name: f?.name });
                      }}>
                <option value="city">All of Toronto</option>
                <optgroup label="Wards">
                  {places?.wards.map((w) => <option key={w.site_id} value={`ward:${w.site_id}`}>{w.name}</option>)}
                </optgroup>
                <optgroup label="Neighbourhoods">
                  {places?.neighbourhoods.map((n) => <option key={n.zone} value={`neighbourhood:${n.zone}`}>{n.name}</option>)}
                </optgroup>
              </select>
            </label>
            <label className="ctl"><span>Activity</span>
              <select className="ctl-select" value={preset} onChange={(e) => setPreset(e.target.value)}>
                {PRESETS.map((x) => <option key={x.key} value={x.key}>{x.label}</option>)}
              </select>
            </label>
            <div className="segmented" role="radiogroup" aria-label="Time window">
              {WINDOWS.map((w) => (
                <button key={w.key} type="button" role="radio" aria-checked={winKey === w.key}
                        onClick={() => { setWin(w.win); setBase(w.base); }}>{w.label}</button>
              ))}
              {!winKey && <button type="button" role="radio" aria-checked="true">Custom</button>}
            </div>
            <button type="button" className="ctl-btn" aria-expanded={showSettings} onClick={() => setShowSettings((s) => !s)}>
              <Icon name={showSettings ? "close" : "settings"} size={16} /><span>{showSettings ? "Close" : "Custom dates"}</span>
            </button>
            <span className="filter-note">
              {meta.data?.updated && <span>Updated {dmy(day(meta.data.updated))} {meta.data.updated.slice(0, 4)} ·</span>}
              <button type="button" className="text-btn" onClick={() => setTab("limits")}>Definitions</button>
            </span>
          </div>
        </div>
      </nav>

      <main className="main">
        <div className="page-head">
          <div>
            <h1>{TABS.find(([k]) => k === tab)?.[1]}</h1>
            <p className="lede">{LEDE[tab]}</p>
          </div>
        </div>

        {showSettings && (
          <div className="settings">
            <div className="field"><span>Window</span>
              <span className="pair">
                <input type="date" aria-label="Window start" value={win.start} min="2026-01-05" max="2026-08-01"
                       onChange={(e) => setWin({ ...win, start: e.target.value })} />
                <span aria-hidden>to</span>
                <input type="date" aria-label="Window end (exclusive)" value={win.end} min="2026-01-05" max="2026-08-01"
                       onChange={(e) => setWin({ ...win, end: e.target.value })} />
              </span>
            </div>
            <div className="field"><span>Compared with</span>
              <span className="pair">
                <input type="date" aria-label="Baseline start" value={base.start} min="2026-01-05" max="2026-08-01"
                       onChange={(e) => setBase({ ...base, start: e.target.value })} />
                <span aria-hidden>to</span>
                <input type="date" aria-label="Baseline end (exclusive)" value={base.end} min="2026-01-05" max="2026-08-01"
                       onChange={(e) => setBase({ ...base, end: e.target.value })} />
              </span>
            </div>
            <div className="field"><span id="res-label">Chart by</span>
              <span className="segmented" role="radiogroup" aria-labelledby="res-label">
                {RES.map((r) => <button key={r} type="button" role="radio" aria-checked={res === r} onClick={() => setRes(r)}>{r}</button>)}
              </span>
            </div>
            <p>End dates are exclusive. Pace compares orders per day, so windows of any length are comparable.</p>
          </div>
        )}

        {tab === "overview" && (
          <>
            <div className="stats">
              <Stat label={`${p.label}, ${place.name}`} value={total.data ? fmt(total.data.value) : "–"}
                    delta={<Delta change={totalC.data} base={base} />}
                    foot={acc?.diagnostics?.expected !== undefined ? `${fmt(acc.diagnostics.expected)} expected at the earlier pace` : null}>
                <Status status={acc?.diagnostics?.status} />
              </Stat>
              <Stat label="per 1,000 renter households" value={p.rate ? (rate.data ? fmt(rate.data.value, 1) : "–") : "n/a"}
                    delta={p.rate && <Delta change={rateC.data} base={base} />}
                    foot={rate.data?.diagnostics?.range_95 ? `95% range ${rate.data.diagnostics.range_95.join("–")}` : null} />
              <Stat label="highest ward rate, per 1,000 renters" value={topWard ? fmt(topWard.value, 1) : "–"}
                    foot={topWard ? `${wardName.get(topWard.site_id) || topWard.site_id}${p.rate ? "" : " · eviction orders"}` : null} />
              <Stat label={`median arrears in eviction orders, ${place.name}`} value={money(arrearsNow.data?.value)}
                    delta={<Delta change={arrearsC.data} base={base} />}
                    foot="Read from order PDFs (L1)" />
            </div>

            <div className="hero">
              <Card className="map-card"
                    title={active ? SIGNALS[active.key].short : (
                      <select className="title-select" aria-label="Map shows" value={metric} onChange={(e) => setMetric(e.target.value)}>
                        {MAP_METRICS.map((x) => <option key={x.key} value={x.key}>{x.label}</option>)}
                      </select>)}
                    name={`map_${metric}_${level}`}
                    actions={<>
                      {active && <button type="button" className="text-btn" onClick={() => setSignal(null)}>Clear</button>}
                      <div className="segmented small" role="radiogroup" aria-label="Map areas">{["ward", "neighbourhood"].map((l) => (
                        <button key={l} type="button" role="radio" aria-checked={level === l} onClick={() => setLevel(l)}>{l === "ward" ? "Wards" : "Neighbourhoods"}</button>))}</div>
                    </>}
                    table={map.data && <DataTable rows={[...map.data.values].sort((a, b) => (b.value ?? -1e9) - (a.value ?? -1e9))}
                      columns={[{ key: "id", label: "Place", render: (r) => r.site_id || r.zone },
                        { key: "value", label: "Value", num: true, render: (r) => fmt(r.value, 2) },
                        { key: "lc", label: "Note", render: (r) => [r.low_confidence ? "low confidence" : "", r.status || ""].join(" ") }]} />}>
                {geo.data && map.data && !map.loading ? (
                  <MapChart geo={geo.data} values={map.data.values} diverging={!!mm.diverging} mid={mm.mid || 0}
                            unit={mm.unit} digits={mm.key === "concentration_shift" ? 2 : 1} highlight={highlight}
                            selectedId={place.id} onSelect={selectPlace} height={0.5} />
                ) : map.error ? <Loading s={map} /> : <div className="skeleton map" aria-label="Loading map" />}
              </Card>

              <section className="rail" aria-label="Early-warning signals">
                <div className="rail-head">
                  <h2>Warning signals</h2>
                  {sig.data && <span className="rail-count"><b>{firing}</b> of {sig.data.signals.length} firing</span>}
                </div>
                {sig.data ? (
                  <ul className="sig-list">
                    {sig.data.signals.map((s) => {
                      const m = SIGNALS[s.key];
                      const on = fired(s);
                      return (
                        <li key={s.key}>
                          <button type="button" className={`sig${on ? " on" : ""}`} aria-pressed={signal === s.key}
                                  onClick={() => pickSignal(s)} title={`${s.warns_of}. Threshold: ${s.threshold}`}>
                            <span className="sig-icon"><Icon name={s.key} size={17} /></span>
                            <span className="sig-name">{m.short}<span className="sig-sub">{m.sub(s.triggered)}</span></span>
                            <span className="sig-val">{m.value(s.triggered)}</span>
                          </button>
                        </li>
                      );
                    })}
                  </ul>
                ) : <div style={{ padding: "0 18px 18px" }}><Loading s={sig} /></div>}
                {active && (
                  <div className="sig-detail">
                    <ol className="places">
                      {activePlaces.slice(0, 6).map(([id, name, v]) => (
                        <li key={id}><span>{name}</span><b>{v}</b></li>
                      ))}
                      {activePlaces.length > 6 && <li className="more">and {activePlaces.length - 6} more on the map</li>}
                    </ol>
                    <p><b>Next step:</b> {active.action}</p>
                  </div>
                )}
                {!active && <p className="rail-foot">Select a signal to outline its places on the map. Signals say where to look, not what will happen.</p>}
              </section>
            </div>

            <Card title={`${p.label} by ${res}, ${place.name}`} name="trend_vs_baseline" className="trend"
                  table={compare.data && <DataTable rows={compare.data.points} columns={[
                    { key: "period", label: "Period" }, { key: "value", label: "Orders", num: true },
                    { key: "baseline_mean", label: "Earlier average", num: true, render: (r) => fmt(r.baseline_mean, 1) },
                    { key: "out", label: "Outside usual range", render: (r) => (r.outside_band ? "yes" : "") }]} />}>
              {compare.data ? <TimeChart points={compare.data.points} height={210} /> : <Loading s={compare} />}
            </Card>
          </>
        )}

        {tab === "who" && (who.data ? (
          <>
            <div className="stats">
              <Stat label="orders per 1,000 renters in Improvement Areas" value={fmt(who.data.nia_comparison.nia.rate_per_1000, 1)} />
              <Stat label="everywhere else" value={fmt(who.data.nia_comparison.other.rate_per_1000, 1)} />
              <Stat label="spatial clustering (Moran’s I)" value={fmt(who.data.spatial.rate_morans_i.I, 2)}
                    foot={`${fmt(who.data.spatial.residual_morans_i.I, 2)} after census factors`} />
              {types.data && <Stat label="neighbourhood types" value={types.data.types.length} foot={`stability ${types.data.mean_ari}`} />}
            </div>
            <div className="duo">
              <Card title="What goes with higher eviction rates" name="who_rate_ratios"
                    table={<DataTable rows={who.data.nb_eviction.multivariable.irr} columns={[
                      { key: "label", label: "Census share (per 1 SD)" }, { key: "irr_per_sd", label: "Rate ratio", num: true },
                      { key: "r", label: "95% range", render: (r) => r.range_95.join("–") }, { key: "p", label: "p", num: true }]} />}>
                <RatioChart rows={who.data.nb_eviction.multivariable.irr} />
                <Info>
                  Model across {who.data.nb_eviction.neighbourhoods} neighbourhoods, all factors together, renter households as
                  exposure. Right of 1 means a higher eviction rate for one SD more of that group. These describe
                  neighbourhoods, not households, and are not causes. Unexplained: places where more tenants pay 30%+ on rent
                  have lower rates (partial ρ {who.data.rent_burden_check.partial_rho_given_young}).
                </Info>
              </Card>
              {types.data ? (
                <Card title="Eviction rate by neighbourhood type" name="neighbourhood_types"
                      table={<DataTable rows={types.data.types} columns={[
                        { key: "name", label: "Type" }, { key: "neighbourhoods", label: "Neighbourhoods", num: true },
                        { key: "eviction_rate", label: "Rate", num: true },
                        { key: "examples", label: "Examples", render: (r) => r.examples.slice(0, 4).join(", ") }]} />}>
                  <HBarChart rows={types.data.types.map((t) => ({ label: `${t.name} (${t.neighbourhoods})`, v: t.eviction_rate,
                    tip: `e.g. ${t.examples.slice(0, 3).join(", ")}` }))} valueKey="v" labelKey="label" digits={1}
                    note="Orders per 1,000 renters" />
                  <Info>{types.data.caveat} {types.data.weakly_assigned} neighbourhoods are weakly assigned.</Info>
                </Card>
              ) : <Loading s={types} />}
            </div>
          </>
        ) : <Loading s={who} />)}

        {tab === "why" && (
          <>
            <div className="stats">
              <Stat label="of tenants absent at the hearing" value={pct(absent.data?.value)}
                    foot={absent.data?.diagnostics?.range_95 ? `95%: ${pct(absent.data.diagnostics.range_95[0])}–${pct(absent.data.diagnostics.range_95[1])}` : null} />
              <Stat label="median arrears in the order" value={money(arrears.data?.value)}
                    foot={arrears.data?.diagnostics?.p25 ? `middle half ${money(arrears.data.diagnostics.p25)}–${money(arrears.data.diagnostics.p75)}` : null} />
              <Stat label="units under above-guideline rises" value={fmt(units.data?.value)}
                    foot={units.data?.diagnostics ? `${units.data.diagnostics.orders} building-wide orders` : null} />
            </div>
            <div className="duo">
              <Card title={`How non-payment orders end, ${place.name}`} name="l1_outcomes">
                {[evicted, plan, paid, cond, otherOutcome].every((x) => x.data) ? (
                  <StackBar parts={[
                    { label: "Eviction", v: evicted.data.value },
                    { label: "Payment plan", v: plan.data.value },
                    { label: "Paid before hearing", v: paid.data.value },
                    { label: "Conditions", v: cond.data.value },
                    { label: "Other", v: otherOutcome.data.value },
                  ]} />
                ) : <Loading s={[evicted, plan, paid, cond, otherOutcome].find((x) => x.error)} />}
                <Info>
                  Read from the order PDFs by rules (numbers and categories only; no names or unit numbers kept), weighted to
                  all orders. These are extracted figures, not official LTB statistics. Most eviction orders can still be voided by paying.
                </Info>
              </Card>
              <Card title="Grounds in L2 eviction orders" name="l2_grounds">
                <HBarChart rows={grounds.filter((x) => x.s.data?.value !== undefined && x.s.data?.value !== null).map((x) => ({
                  label: { ownuse: "Own use / purchaser", persistentlate: "Persistent late payment", interference: "Interfering with others",
                    damage: "Damage", safety: "Safety", illegal: "Illegal act", renovation: "Demolition / renovation" }[x.g],
                  v: x.s.data.value * 100, tip: `${x.s.data.diagnostics.pdfs_used} PDFs · 95% ${pct(x.s.data.diagnostics.range_95[0])}–${pct(x.s.data.diagnostics.range_95[1])}`,
                })).sort((a, b) => b.v - a.v)} valueKey="v" labelKey="label" digits={0} note="% of L2 orders naming each ground" />
              </Card>
            </div>
          </>
        )}

        {tab === "forecast" && (fc.data ? (
          <>
            <div className="stats">
              <Stat label="method in use" value="8-week avg" foot={`error ${fc.data.eviction.backtest.scores.last8.mae} orders per ward`} />
              <Stat label="best learned: ensemble" value="Not adopted" foot={`error ${fc.data.eviction.backtest.scores.ensemble.mae}, under the 5% gain required`} />
              <Stat label="skill at warning of spikes" value={fmt(fc.data.eviction.backtest.spike.skill_vs_climatology, 2)} foot="0 or less means none" />
              <Stat label="of 80% ranges held" value={pct(fc.data.eviction.backtest.interval_80_coverage)} foot="target 80%" />
            </div>
            <div className="duo">
              <Card title="Next 4 weeks, by ward" name="forecast_nowcast"
                    table={<DataTable rows={fc.data.eviction.nowcast} columns={[
                      { key: "ward", label: "Ward", render: (r) => wardName.get(r.ward) || r.ward }, { key: "expected", label: "Expected", num: true },
                      { key: "r", label: "80% range", render: (r) => r.range_80.join("–") },
                      { key: "p_spike", label: "Spike chance", num: true, render: (r) => pct(r.p_spike) }]} />}>
                <RangeChart rows={[...fc.data.eviction.nowcast].sort((a, b) => b.expected - a.expected).slice(0, 12).map((r) => ({
                  label: wardName.get(r.ward) || r.ward, v: r.expected, lo: r.range_80[0], hi: r.range_80[1], ref: r.recent_pace_4wk,
                  tip: `${fmt(r.expected, 1)} expected (80%: ${r.range_80.join("–")}) · recent pace ${fmt(r.recent_pace_4wk, 1)}`,
                }))} ref2="Recent 4-week pace" />
                <Info>Expected eviction orders for the 12 busiest wards. A monitoring aid, not a warning: spike chances have no skill yet.</Info>
              </Card>
              <Card title="Which method predicts best" name="forecast_backtest">
                <HBarChart rows={Object.entries(fc.data.eviction.backtest.scores).map(([k, v]) => ({
                  label: { last4: "Last 4 weeks", last8: "8-week average", wardmean: "Ward average",
                    nbglm: "Negative binomial", gbm: "Gradient boosting (ML)", ensemble: "Ensemble (weighted)" }[k], v: v.mae,
                  tip: `RMSE ${v.rmse} · ${v.mape_pct}% average error` })).sort((a, b) => a.v - b.v)}
                  valueKey="v" labelKey="label" digits={2} note="Average error, orders per ward per 4 weeks (lower is better)" />
                <Info>{fc.data.eviction.backtest.predictions} back-tested forecasts. {fc.data.ml_decision}</Info>
              </Card>
            </div>
          </>
        ) : <Loading s={fc} />)}

        {tab === "bigpicture" && (bp.data ? (
          <>
            <div className="stats">
              <Stat label="of eviction orders are in RentSafeTO buildings" value={pct(bp.data.buildings_pod3_pod4.share_of_all_eviction_orders)}
                    foot={`${fmt(bp.data.buildings_pod3_pod4.buildings_matched)} buildings (Pods 3, 4)`} />
              <Stat label="eviction rate per 10 points better score" value={`${bp.data.buildings_pod3_pod4.model.coefficients.score_10.irr}×`}
                    foot={`95%: ${bp.data.buildings_pod3_pod4.model.coefficients.score_10.range_95.join("–")}`} />
              <Stat label="TCHC against private buildings" value={`${bp.data.buildings_pod3_pod4.model.coefficients.type_tchc.irr}×`} />
              <Stat label="do 311 complaints lead orders?" value="No" foot="Pod 4 data, 1–4 weeks" />
            </div>
            <div className="duo">
              <Card title="Eviction orders per 100 units, by building score" name="bp_building_score">
                <HBarChart rows={bp.data.buildings_pod3_pod4.by_score_band.map((b) => ({ label: `Score ${b.band}`, v: b.per_100_units,
                  tip: `${b.buildings} buildings` }))} valueKey="v" labelKey="label" digits={2} note="Orders per 100 units, Jan–Jul 2026" />
                <Info>RentSafeTO evaluations joined to orders by address. Model allows for building age, size and owner type. Association, not cause.</Info>
              </Card>
              <Card title="Do 311 complaints come before orders?" name="bp_lead_lag">
                <LagChart rows={Object.entries(bp.data.complaints_pod4.weekly_within_ward_lead_lag)
                  .sort((a, b) => +a[0] - +b[0]).map(([k, v]) => ({ label: `${+k > 0 ? "+" : ""}${k}`, v: v.r, p: v.p_perm,
                    tip: `${k} weeks: r ${v.r}, p ${v.p_perm}` }))} note="Weeks between complaint and order" />
                <ul className="nulls">
                  <li>Complaints and eviction rates move together (ρ {bp.data.complaints_pod4.spearman_ward_rates.rho}) only because both follow vulnerability</li>
                  <li>No link found with shelter use (Pod 2)</li>
                  <li>Demolitions and renovation orders: {bp.data.demolitions_pod3_pod4.verdict}</li>
                </ul>
                <Info label="Why show what did not hold up">
                  So nobody builds on it. Positive lags compare complaints with orders that many weeks later. Cross-check with
                  Pod 4 on the same LTB file: {bp.data.cross_pod_check_pod4.l5_toronto.pod1} vs {bp.data.cross_pod_check_pod4.l5_toronto.pod4} L5 orders in Toronto.
                </Info>
              </Card>
            </div>
          </>
        ) : <Loading s={bp} />)}

        {tab === "limits" && (
          <>
          <h2 className="section-title">Definitions</h2>
          <dl className="limits">
            {[
              ["Eviction orders", "First-decision LTB orders that end or can end a tenancy (L1, L2 and L4 applications), excluding building-wide orders. Counted by the date the order was issued."],
              ["Per 1,000 renter households", "Orders in the window divided by renter households in the 2021 census, times 1,000. The 95% range reflects how few orders some places have."],
              ["Change vs the comparison window", "Orders per day in the selected window against orders per day in the comparison window, so windows of different length compare fairly."],
              ["Slowing / Accelerating", "Shown only when the change in pace is statistically clear (z of 1.96 or more, about 95% confidence); otherwise the pace is marked Stable."],
              ["Highest ward rate", "The ward with the most orders per 1,000 renter households in the window, leaving out wards with too few renters or orders to be reliable."],
              ["Median arrears", "The middle arrears amount written in non-payment (L1) eviction orders, read from the order PDFs."],
              ["Warning signals", "Seven rules with stated thresholds that point to places worth a closer look. They are prompts for attention, not forecasts."],
            ].map(([t, d]) => (
              <div className="limit" key={t}><dt>{t}</dt><dd>{d}</dd></div>
            ))}
          </dl>
          <h2 className="section-title">Limits</h2>
          <dl className="limits">
            {[
              ["Seven months of data", "Read any change as “since earlier in 2026”. No seasons, no year-on-year."],
              ["Orders, not filings", "Settled cases never reach an order, and orders come late. Treat rates as a floor."],
              ["Census from 2021", "Compare places with each other, not with other years or cities."],
              ["Places, not people", "Never use these results to describe or screen a tenant. Nothing here is causal."],
              ["Extracted from PDFs", "Order details are read by rules from the order PDFs after masking. They are not official LTB statistics."],
              ["Other pods’ data", "Pod 1 read these datasets itself. Confirm with the owning pod before acting."],
            ].map(([t, d]) => (
              <div className="limit" key={t}><dt>{t}</dt><dd>{d}</dd></div>
            ))}
          </dl>
          </>
        )}
      </main>
      <footer className="foot">
        <span>KinesisIQ Affordable Housing Behavioural Intelligence Initiative · Pod 1</span>
        <span>Sources: Landlord and Tenant Board orders; Statistics Canada census 2021; City of Toronto open data</span>
      </footer>
    </div>
  );
}
