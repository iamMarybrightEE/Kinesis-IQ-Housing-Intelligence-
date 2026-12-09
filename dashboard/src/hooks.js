import { useEffect, useState } from "react";
import { get } from "./api.js";

// Fetch an API path; re-fetches when the serialized params change.
export function useApi(path, params, enabled = true) {
  const key = JSON.stringify([path, params]);
  const [state, setState] = useState({ data: null, error: null, loading: !!enabled });
  useEffect(() => {
    if (!enabled || !path) return undefined;
    let live = true;
    setState((s) => ({ ...s, loading: true, error: null }));
    get(path, params)
      .then((data) => live && setState({ data, error: null, loading: false }))
      .catch((error) => live && setState({ data: null, error, loading: false }));
    return () => {
      live = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, enabled]);
  return state;
}

// Width of a container element, kept in sync with its size (charts draw in real pixels).
export function useWidth(ref, fallback = 720) {
  const [w, setW] = useState(fallback);
  useEffect(() => {
    if (!ref.current || typeof ResizeObserver === "undefined") return undefined;
    // Ignore changes under 4px so a scrollbar or rounding cannot start a resize loop.
    const ro = new ResizeObserver((e) => {
      const next = Math.max(300, Math.floor(e[0].contentRect.width));
      setW((prev) => (Math.abs(prev - next) < 4 ? prev : next));
    });
    ro.observe(ref.current);
    return () => ro.disconnect();
  }, [ref]);
  return w;
}
