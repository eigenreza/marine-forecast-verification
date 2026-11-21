import * as Plot from "@observablehq/plot";
import { useEffect, useMemo, useState } from "react";
import { CellMap } from "../components/CellMap";
import { PlotFigure } from "../components/PlotFigure";
import { Details, Gate, Intro, Segmented, useData } from "../components/ui";
import { API_URL, type Next3 as N3 } from "../lib/data";
import { fmtDay, fmtTime, knots } from "../lib/format";
import { MODEL_COLOR } from "../lib/theme";

type Certainty = "50" | "80" | "95";
const RANGE: Record<Certainty, [string, string]> = { "50": ["q250", "q750"], "80": ["q100", "q900"], "95": ["q025", "q975"] };

interface Pick {
  name: string;
  times: string[];
  series: Record<string, (number | null)[]>;
}

interface Registry {
  champion: { version: string; train_start: string; cutoff: string; calib_end: string; out_of_sample_from: string; scores: Record<string, number> } | null;
  challenger: { version: string; scores: Record<string, number> } | null;
  decisions: { kind: string; latest?: string; promoted?: boolean; reason: string }[];
}

interface Evaluation {
  reliability: { level: number; observed: number; n: number }[];
}

function Sentence({ p, c }: { p: Pick; c: Certainty }) {
  // Tomorrow 12:00 UTC if available, else the first step.
  const i = Math.max(0, p.times.findIndex((t) => t.slice(11, 13) === "12" && t > p.times[0].slice(0, 10) + "T23"));
  const med = p.series.q500?.[i];
  const [lo, hi] = RANGE[c].map((k) => p.series[k]?.[i]);
  if (med == null || lo == null || hi == null) return null;
  return (
    <p className="sentence">
      At {p.name} {fmtDay(p.times[i], false)} {fmtTime(p.times[i])}: about {Math.round(med)} m/s ({knots(med)} knots), likely between {Math.round(lo)} and{" "}
      {Math.round(hi)} m/s ({c}% range).
    </p>
  );
}

function Fan({ p, c }: { p: Pick; c: Certainty }) {
  const options = useMemo<Plot.PlotOptions>(() => {
    const [lo, hi] = RANGE[c];
    const rows = p.times.map((t, i) => ({
      t: new Date(t),
      lo: p.series[lo]?.[i] ?? null,
      hi: p.series[hi]?.[i] ?? null,
      med: p.series.q500?.[i] ?? null,
      ai: p.series.aifs?.[i] ?? null,
      ph: p.series.ifs?.[i] ?? null,
    }));
    const last = rows[rows.length - 1];
    return {
      height: 320,
      marginRight: 80,
      y: { label: "Wind speed (m/s)", grid: true, zero: true },
      x: { type: "utc", label: "UTC", tickFormat: "%a %H:%M", ticks: "12 hours" },
      marks: [
        Plot.areaY(rows, { x: "t", y1: "lo", y2: "hi", fill: "#1C1C1A", fillOpacity: 0.12 }),
        Plot.lineY(rows, { x: "t", y: "ai", stroke: MODEL_COLOR.aifs, strokeWidth: 1 }),
        Plot.lineY(rows, { x: "t", y: "ph", stroke: MODEL_COLOR.ifs, strokeWidth: 1 }),
        Plot.lineY(rows, { x: "t", y: "med", stroke: MODEL_COLOR.corrected, strokeWidth: 2.5 }),
        Plot.text([last], { x: "t", y: "med", text: () => "Corrected", dx: 6, textAnchor: "start", fontWeight: 600 }),
        Plot.text([last], { x: "t", y: "ai", text: () => "AI", dx: 6, textAnchor: "start", fill: MODEL_COLOR.aifs }),
        Plot.text([last], { x: "t", y: "ph", text: () => "Physics", dx: 6, textAnchor: "start", fill: MODEL_COLOR.ifs }),
      ],
    };
  }, [p, c]);
  return (
    <>
      <PlotFigure options={options} label={`Corrected wind speed for the next 3 days at ${p.name}, median with the ${c}% range shaded, and the raw AI and physics forecasts.`} />
      <p className="small">The shaded band is the {c}% range: the satellite value should fall inside it {c} times in 100.</p>
    </>
  );
}

function ModelDetails() {
  const reg = useData<Registry>("model/registry.json");
  const ev = useData<Evaluation>("model/evaluation_initial.json");
  return (
    <Details summary="Details: how the correction model works">
      <p>
        The corrected forecast combines the AI, physics and regional forecasts and both ensembles. A gradient boosting model (LightGBM) predicts seven
        quantiles of the satellite wind speed from the forecasts, the lead time, the place and the time of day and year; a calibration step on recent
        weeks (conformal prediction) widens or narrows its ranges so they hold as often as they claim. It is retrained every week; a new version replaces
        the current one only if it is clearly better on weeks neither has seen.
      </p>
      <Gate data={reg} missing="No model information yet.">
        {(r) =>
          r.champion ? (
            <p>
              Current version {r.champion.version}: trained on {fmtDay(r.champion.train_start)} to {fmtDay(r.champion.cutoff)}, calibrated to{" "}
              {fmtDay(r.champion.calib_end)}; shown and scored from {fmtDay(r.champion.out_of_sample_from)}. Latest decision: {r.decisions[r.decisions.length - 1]?.reason}.
              {r.champion.scores?.crps != null && ` Champion on its held-out days: CRPS ${r.champion.scores.crps.toFixed(2)} m/s.`}
              {r.challenger?.scores?.crps != null && ` Challenger ${r.challenger.version} on the latest 14 days: CRPS ${r.challenger.scores.crps.toFixed(2)} m/s.`}
            </p>
          ) : (
            <p>No model has been trained yet.</p>
          )
        }
      </Gate>
      <Gate data={ev} missing="">
        {(e) => (
          <PlotFigure
            label="Reliability diagram: stated probability level against the observed share of satellite values below it; the diagonal is perfect calibration."
            options={{
              width: 320,
              height: 300,
              x: { label: "Stated level", domain: [0, 1] },
              y: { label: "Observed share below", domain: [0, 1], grid: true },
              marks: [Plot.line([[0, 0], [1, 1]], { stroke: "#A8A29E", strokeDasharray: "3,3" }), Plot.line(e.reliability, { x: "level", y: "observed" }), Plot.dot(e.reliability, { x: "level", y: "observed", fill: "#1C1C1A" })],
            }}
          />
        )}
      </Gate>
      <p>
        Where it is less trustworthy: the model learns only where and when satellites pass (mostly open sea, at pass times) but is applied to every sea
        cell at every step; near the coast, where satellites measure little, and in rare extreme winds it has seen few examples.
      </p>
    </Details>
  );
}

export function Next3({ params, set }: { params: Record<string, string>; set: (p: Record<string, string>) => void }) {
  const data = useData<N3>("demo/next3/areas.json");
  const c = (["50", "80", "95"].includes(params.range) ? params.range : "80") as Certainty;
  const [point, setPoint] = useState<Pick | null>(null);
  const [waking, setWaking] = useState<string | null>(null);

  useEffect(() => {
    // Wake the forecast service in the background when the page opens.
    if (API_URL) fetch(`${API_URL}/health`).catch(() => undefined);
  }, []);

  const pickPoint = async (lat: number, lon: number) => {
    if (!API_URL) return setWaking("The forecast service is not available; the named areas still work.");
    setWaking("Waking the forecast service, this can take up to a minute.");
    try {
      const r = await fetch(`${API_URL}/forecast?lat=${lat.toFixed(3)}&lon=${lon.toFixed(3)}`, { signal: AbortSignal.timeout(80000) });
      const body = await r.json();
      if (!r.ok) return setWaking(body.detail ?? "No forecast for this point.");
      setPoint({ name: `${lat.toFixed(2)} N, ${lon.toFixed(2)} E`, times: body.times, series: body });
      setWaking(null);
      set({ place: "" });
    } catch {
      setWaking("The forecast service did not answer. The named areas above still work.");
    }
  };

  return (
    <section>
      <Intro what="The corrected forecast for the next three days, with how sure it is." how="Pick a place and how wide a range you want." />
      <Gate data={data} missing="No corrected forecast is available yet.">
        {(d) => {
          const area = d.areas.find((a) => a.key === params.place) ?? (point ? null : d.areas[0]);
          const pick: Pick | null = area
            ? { name: area.name, times: d.times, series: area as unknown as Record<string, (number | null)[]> }
            : point;
          return (
            <div className="next3">
              <div className="next3-picker">
                <CellMap cells={[]} height={300} label="Map to pick a place: click the sea for a point forecast." onClickMap={pickPoint} />
                <div className="area-buttons" role="group" aria-label="Named areas">
                  {d.areas.map((a) => (
                    <button key={a.key} type="button" className={area?.key === a.key ? "on" : ""} onClick={() => (setPoint(null), set({ place: a.key }))}>
                      {a.name}
                    </button>
                  ))}
                </div>
                {waking && (
                  <p className="small" role="status">
                    {waking}
                  </p>
                )}
              </div>
              <div className="next3-chart">
                <Segmented<Certainty>
                  label="Certainty"
                  value={c}
                  choices={[
                    { key: "50", label: "50% range" },
                    { key: "80", label: "80% range" },
                    { key: "95", label: "95% range" },
                  ]}
                  onChange={(v) => set({ range: v })}
                />
                {pick && <Sentence p={pick} c={c} />}
                {pick && <Fan p={pick} c={c} />}
                <p className="small">
                  From the 00 UTC run of {fmtDay(d.run)}, model version {d.model}.
                </p>
              </div>
            </div>
          );
        }}
      </Gate>
      <ModelDetails />
    </section>
  );
}
