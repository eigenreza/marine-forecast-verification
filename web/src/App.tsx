import { lazy, type ReactNode, Suspense, useEffect } from "react";
import { Loading, PageBoundary } from "./components/ui";
import { useParams } from "./lib/url";
import { Today } from "./pages/Today";

// Today loads first; the other pages (and the chart library) load when opened.
const MapPage = lazy(() => import("./pages/MapPage").then((m) => ({ default: m.MapPage })));
const Scorecard = lazy(() => import("./pages/Scorecard").then((m) => ({ default: m.Scorecard })));
const Next3 = lazy(() => import("./pages/Next3").then((m) => ({ default: m.Next3 })));
const Bulletin = lazy(() => import("./pages/Bulletin").then((m) => ({ default: m.Bulletin })));
const Operations = lazy(() => import("./pages/Operations").then((m) => ({ default: m.Operations })));
const DataApi = lazy(() => import("./pages/Docs").then((m) => ({ default: m.DataApi })));
const HowItWorks = lazy(() => import("./pages/Docs").then((m) => ({ default: m.HowItWorks })));

const REPO = "https://github.com/eigenreza/marine-forecast-verification";
const TABS = [
  ["today", "Today"],
  ["map", "Map"],
  ["scorecard", "Scorecard"],
  ["next3", "Next 3 days"],
  ["bulletin", "Bulletin"],
  ["operations", "Operations"],
] as const;
const PAGES = ["data", "how"] as const;

export function App() {
  const [params, set] = useParams();
  const tab = params.tab ?? "today";
  const go = (t: string) => set({ tab: t === "today" ? "" : t, window: "", measure: "", forecast: "", lead: "", place: "", range: "" }, true);

  useEffect(() => {
    const label = TABS.find(([k]) => k === tab)?.[1] ?? (tab === "data" ? "Data and API" : tab === "how" ? "How it works" : "");
    document.title = label && tab !== "today" ? `${label} · Marine forecast verification` : "Marine forecast verification";
  }, [tab]);

  let page: ReactNode;
  switch (tab) {
    case "map":
      page = <MapPage params={params} set={(p) => set(p)} />;
      break;
    case "scorecard":
      page = <Scorecard params={params} set={(p) => set(p)} />;
      break;
    case "next3":
      page = <Next3 params={params} set={(p) => set(p)} />;
      break;
    case "bulletin":
      page = <Bulletin />;
      break;
    case "operations":
      page = <Operations />;
      break;
    case "data":
      page = <DataApi />;
      break;
    case "how":
      page = <HowItWorks />;
      break;
    default:
      page = <Today date={params.date ?? null} setDate={(d) => set({ date: d })} />;
  }

  return (
    <>
      <a className="skip" href="#main">
        Skip to content
      </a>
      <header className="site-header">
        <a className="brand" href="./" onClick={(e) => (e.preventDefault(), go("today"))}>
          Marine forecast verification
        </a>
        <nav aria-label="Sections">
          <ul className="tabs">
            {TABS.map(([k, label]) => (
              <li key={k}>
                <a
                  href={k === "today" ? "./" : `?tab=${k}`}
                  aria-current={tab === k ? "page" : undefined}
                  onClick={(e) => {
                    e.preventDefault();
                    go(k);
                  }}
                >
                  {label}
                </a>
              </li>
            ))}
          </ul>
        </nav>
        <a className="gh" href={REPO}>
          GitHub
        </a>
      </header>
      <main id="main" className={PAGES.includes(tab as (typeof PAGES)[number]) ? "content doc" : "content"}>
        <PageBoundary key={tab}>
          <Suspense fallback={<Loading />}>{page}</Suspense>
        </PageBoundary>
      </main>
      <footer className="site-footer">
        <p>
          Developed by Reza Azad Gholami · <a href={REPO}>GitHub</a> ·{" "}
          <a href="?tab=data" onClick={(e) => (e.preventDefault(), go("data"))}>
            Data and API
          </a>{" "}
          ·{" "}
          <a href="?tab=how" onClick={(e) => (e.preventDefault(), go("how"))}>
            How it works
          </a>
        </p>
        <p className="attribution">
          Generated using E.U. Copernicus Marine Service Information;{" "}
          <a href="https://doi.org/10.48670/moi-00182">doi:10.48670/moi-00182</a> · Based on data and products of the European Centre for
          Medium-Range Weather Forecasts (ECMWF), CC BY 4.0 · Based on data from MET Norway · NVE and Kystverket data under NLOD · OpenFreeMap ©
          OpenMapTiles Data from OpenStreetMap
        </p>
      </footer>
    </>
  );
}
