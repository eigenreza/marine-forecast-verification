import * as Plot from "@observablehq/plot";
import { useMemo, useState } from "react";
import { CellMap, type CellFeature } from "../components/CellMap";
import { PlotFigure } from "../components/PlotFigure";
import { type Choice, DateStepper, Details, Gate, Intro, Segmented, useData } from "../components/ui";
import type { DayFile, ForecastKey, Index } from "../lib/data";
import { count, fmtDay, ms, msKnots } from "../lib/format";
import { BALANCE_STOPS, errorColor, LONG, REGION_LABEL, SHORT } from "../lib/theme";

const LIMIT = 5; // m/s, symmetric color limits, the same on every day
const FORECASTS: ForecastKey[] = ["aifs", "ifs", "meps", "corrected"];
const PARAM: Record<string, ForecastKey> = { ai: "aifs", physics: "ifs", regional: "meps", corrected: "corrected" };
const BACK: Record<ForecastKey, string> = { aifs: "ai", ifs: "physics", meps: "regional", corrected: "corrected" };

function Legend() {
  return (
    <div className="legend" aria-hidden="true">
      <div className="bar" style={{ background: `linear-gradient(to right, ${BALANCE_STOPS.join(",")})` }} />
      <div className="legend-labels">
        <span>forecast too weak (-{LIMIT} m/s)</span>
        <span>0</span>
        <span>forecast too strong (+{LIMIT} m/s)</span>
      </div>
    </div>
  );
}

function Card({ d, layerKey, i, k }: { d: DayFile; layerKey: string; i: number; k: ForecastKey }) {
  const L = d.layers[layerKey];
  const c = d.cells;
  const sat = c.sat_speed[i];
  const fc = L?.speed[i];
  const err = L?.error[i];
  if (fc == null || sat == null) return null;
  const when = c.n[i] > 1 ? `${c.n[i]} passes, ${c.t0[i]} to ${c.t1[i]} UTC` : `pass at ${c.t0[i]} UTC`;
  const dir = L.dir[i] != null ? ` from ${L.dir[i]}°` : "";
  return (
    <p className="card" role="status">
      {LONG[k]}: {msKnots(fc)}
      {dir}; satellite: {msKnots(sat)} from {c.sat_dir[i]}°; error {err != null ? `${err > 0 ? "+" : ""}${err.toFixed(1)} m/s` : "n/a"}; {when}.
    </p>
  );
}

function Density({ d }: { d: DayFile }) {
  const raw: ForecastKey[] = ["aifs", "ifs", "meps"];
  const rows = raw.flatMap((k) =>
    (d.density.counts[k] ?? []).flatMap((row, si) => row.flatMap((v, fi) => (v > 0 ? [{ k: SHORT[k], sat: si + 0.5, fc: fi + 0.5, v }] : []))),
  );
  if (!rows.length) return null;
  return (
    <PlotFigure
      label="Density of satellite wind speed against forecast wind speed, one panel per forecast, 1 day ahead."
      options={{
        width: 900,
        height: 300,
        marginLeft: 50,
        fx: { label: null },
        x: { label: "Satellite wind (m/s)", domain: [0, 25] },
        y: { label: "Forecast wind (m/s)", domain: [0, 25] },
        color: { scheme: "blues", type: "log", legend: false },
        marks: [
          Plot.rect(rows, { fx: "k", x1: (r) => r.sat - 0.5, x2: (r) => r.sat + 0.5, y1: (r) => r.fc - 0.5, y2: (r) => r.fc + 0.5, fill: "v" }),
          Plot.line([[0, 0], [25, 25]], { stroke: "#57534E", strokeDasharray: "3,3" }),
        ],
      }}
    />
  );
}

export function MapPage({ params, set }: { params: Record<string, string>; set: (p: Record<string, string>) => void }) {
  const index = useData<Index>("demo/index.json");
  const day = index.state === "ready" ? (params.date && index.data.day_files.includes(params.date) ? params.date : index.data.latest_day) : null;
  const file = useData<DayFile>(day ? `demo/day/${day}.json` : null);
  const k: ForecastKey = PARAM[params.forecast ?? "ai"] ?? "aifs";
  const lead = ["1", "2", "3"].includes(params.lead) ? params.lead : "1";
  const [picked, setPicked] = useState<number | null>(null);
  const layerKey = `${k}_${lead}`;

  const cells: CellFeature[] = useMemo(() => {
    if (file.state !== "ready") return [];
    const L = file.data.layers[layerKey];
    if (!L) return [];
    return file.data.cells.lat.flatMap((lat, i) =>
      L.error[i] == null ? [] : [{ index: i, lat, lon: file.data.cells.lon[i], color: errorColor(L.error[i]!, LIMIT) }],
    );
  }, [file, layerKey]);

  return (
    <section>
      <Intro
        what="Where each forecast was too weak or too strong compared with the satellite."
        how="Pick a forecast and how many days ahead it was made. Click a colored cell for the numbers."
      />
      <Gate data={index} missing="No data for this day yet.">
        {(idx) => (
          <Gate data={file} missing="No data for this day yet.">
            {(d) => {
              const corrDays = idx.corrected_from;
              const forecastChoices: Choice<ForecastKey>[] = FORECASTS.map((f) => ({
                key: f,
                label: SHORT[f],
                disabled:
                  f === "meps" && lead === "3"
                    ? "The regional model forecasts about 2.7 days ahead, so it has no 3-day forecast"
                    : f === "corrected" && (!corrDays || d.day < corrDays)
                      ? "The corrected forecast is only shown on days it did not learn from"
                      : undefined,
              }));
              const leadChoices: Choice<string>[] = ["1", "2", "3"].map((l) => ({
                key: l,
                label: l,
                disabled: l === "3" && k === "meps" ? "The regional model forecasts about 2.7 days ahead, so it has no 3-day forecast" : undefined,
              }));
              const worst = d.worst_regions[layerKey] ?? [];
              return (
                <>
                  <div className="control-bar">
                    <Segmented label="Forecast" value={k} choices={forecastChoices} onChange={(f) => set({ forecast: BACK[f] })} />
                    <Segmented label="Lead day" value={lead} choices={leadChoices} onChange={(l) => set({ lead: l })} />
                    <DateStepper value={d.day} days={idx.day_files} provisional={idx.provisional} onChange={(x) => set({ date: x })} />
                  </div>
                  <h2 className="map-title">
                    {LONG[k]}, {lead} {lead === "1" ? "day" : "days"} ahead, {fmtDay(d.day)}
                  </h2>
                  {cells.length ? (
                    <CellMap cells={cells} onClick={setPicked} label={`Map of ${LONG[k].toLowerCase()} error against the satellite, ${lead} days ahead, ${fmtDay(d.day)}.`} />
                  ) : (
                    <p className="notice">No satellite pass over this area on this day for this choice.</p>
                  )}
                  <Legend />
                  {picked != null && <Card d={d} layerKey={layerKey} i={picked} k={k} />}
                  <div className="sr-summary" tabIndex={0}>
                    {worst.length
                      ? worst.map((w) => `${REGION_LABEL[w.region] ?? w.region}: typical error ${ms(w.rmse)} over ${count(w.n)} measurements.`).join(" ")
                      : "Too few measurements to rank regions on this day."}
                  </div>
                  <Details summary="Details">
                    <p>
                      {count(cells.length)} satellite cells with a value. Each cell is 0.25 degrees (about 25 km); where satellites passed more than once,
                      the cell shows the mean error over its passes. Only measurements without rain, land, ice or quality flags, at least 25 km from the
                      coast, are used. Forecasts are interpolated to each measurement's own time and position (the regional forecast is averaged over the
                      sea part of each cell).
                    </p>
                    <p>Satellites: {d.satellites.join(", ")} (scores use Metop-B and Metop-C).</p>
                    <Density d={d} />
                  </Details>
                </>
              );
            }}
          </Gate>
        )}
      </Gate>
    </section>
  );
}
