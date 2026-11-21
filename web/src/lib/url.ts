import { useCallback, useEffect, useState } from "react";

// Control state lives in the address (?tab=map&date=2026-11-19&forecast=ai&lead=2),
// so any view can be shared.

export type Params = Record<string, string>;

function read(): Params {
  return Object.fromEntries(new URLSearchParams(window.location.search));
}

export function useParams(): [Params, (update: Params, push?: boolean) => void] {
  const [params, setParams] = useState<Params>(read);
  useEffect(() => {
    const onPop = () => setParams(read());
    window.addEventListener("popstate", onPop);
    return () => window.removeEventListener("popstate", onPop);
  }, []);
  const update = useCallback((patch: Params, push = false) => {
    const next = { ...read(), ...patch };
    for (const k of Object.keys(next)) if (next[k] === "") delete next[k];
    const qs = new URLSearchParams(next).toString();
    const url = `${window.location.pathname}${qs ? `?${qs}` : ""}`;
    if (push) window.history.pushState(null, "", url);
    else window.history.replaceState(null, "", url);
    setParams(next);
  }, []);
  return [params, update];
}
