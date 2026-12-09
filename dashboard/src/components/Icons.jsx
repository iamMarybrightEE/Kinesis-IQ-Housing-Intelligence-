// Small stroke icons (24px grid, currentColor). Decorative: always paired with a text label.
const P = {
  overview: "M4 4h7v7H4zM13 4h7v4h-7zM13 10h7v10h-7zM4 13h7v7H4z",
  who: "M9 11a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM3 20c0-3.3 2.7-6 6-6s6 2.7 6 6M16 5.5a3 3 0 0 1 0 5.6M18 14.5c1.8.8 3 2.6 3 5.5",
  why: "M7 3h7l5 5v13H7zM14 3v5h5M10 12h6M10 16h6",
  forecast: "M3 20h18M5 16l4-5 3 3 4-6 3 4",
  bigpicture: "M12 3l9 5-9 5-9-5zM3 13l9 5 9-5M3 17.5l9 5 9-5",
  limits: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM12 11v6M12 7.5v.5",
  ward_shift: "M7 7h11l-3-3M18 7l-3 3M17 17H6l3 3M6 17l3-3",
  sustained_acceleration: "M4 18a8 8 0 1 1 16 0M12 18l4-6",
  vulnerable_high: "M12 3l9 16H3zM12 10v4M12 16.5v.5",
  above_expected: "M4 20V10M10 20V6M16 20v-8M3 13h18",
  building_watch: "M5 21V4h9v17M14 9h5v12M8 8h3M8 12h3M8 16h3M3 21h18",
  agi_pressure: "M12 3v18M16 7c-1-1.3-2.4-2-4-2-2.2 0-4 1.3-4 3s1.8 2.6 4 3 4 1.3 4 3-1.8 3-4 3c-1.8 0-3.3-.8-4-2",
  landlord_grounds: "M3 11l9-7 9 7M5 10v10h14V10M10 20v-5h4v5",
  table: "M3 5h18v14H3zM3 10h18M3 15h18M9 5v14",
  chart: "M4 20V10M10 20V4M16 20v-7M3 20h18",
  download: "M12 4v11M7 10l5 5 5-5M5 20h14",
  settings: "M4 7h10M18 7h2M4 17h4M12 17h8M14 4v6M8 14v6",
  theme: "M12 3a9 9 0 1 0 9 9 7 7 0 0 1-9-9z",
  close: "M6 6l12 12M18 6L6 18",
  arrowUp: "M12 19V5M6 11l6-6 6 6",
  arrowDown: "M12 5v14M6 13l6 6 6-6",
  dot: "M12 12h.01",
  info: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM12 11v5M12 7.6v.4",
};

export default function Icon({ name, size = 18, className = "" }) {
  return (
    <svg className={`icon ${className}`} width={size} height={size} viewBox="0 0 24 24" fill="none"
         stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d={P[name] || ""} />
    </svg>
  );
}
