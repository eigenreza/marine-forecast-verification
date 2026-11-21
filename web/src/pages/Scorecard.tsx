import * as Plot from "@observablehq/plot";
import { useMemo } from "react";
import { PlotFigure } from "../components/PlotFigure";
import { Details, Gate, Intro, Segmented, TooFew, useData } from "../components/ui";
import type { ForecastKey, Scorecard as SC, Series, TableRow } from "../lib/data";
import { count, fmtDay, parseDay } from "../lib/format";
import { ENSEMBLE_COLOR, ENSEMBLE_LABEL, errorColor, LONG, MODEL_COLOR, REGION_LABEL, SHORT } from "../lib/theme";

type WindowKey = "30" | "90" | "all";
type Measure = "error" | "bias" | "spread";
const ORDER: ForecastKey[] = ["aifs", "ifs", "meps", "corrected"];
const CLASSES = ["0 to 5", "5 to 10", "10 to 15", "15 to 20", "over 20"];

function cut(series: Series, start: string) {
  const i = series.day.findIndex((d) => d >= start);
  return i < 0 ? series.day.length : i;
}

function lineRows(series: Series, start: string, key: "rmse" | "bias", weekly = false) {
  const i0 = cut(series, start);
  const rows: { day: Date; v: number; k: ForecastKey }[] = [];
  for (const k of ORDER) {
    const s = series.forecasts[k];
    if (!s) continue;
    if (!weekly) {
      for (let i = i0; i < series.day.length; i++) {
        const v = s[key][i];
        if (v != null) rows.push({ day: parseDay(series.day[i]), v, k });
      }
      continue;
    }
    // Weekly values pooled exactly from the daily ones: RMSE from n-weighted
    // squared daily RMSE, bias from n-weighted daily bias.
    for (let i = i0; i < series.day.length; i += 7) {
      let num = 0;
      let n = 0;
      for (let j = i; j < Math.min(i + 7, series.day.length); j++) {
        const v = s[key][j];
        if (v == null) continue;
        num += key === "rmse" ? v * v * s.n[j] : v * s.n[j];
        n += s.n[j];
      }
      if (n >= 30) rows.push({ day: parseDay(series.day[Math.min(i + 3, series.day.length - 1)]), v: key === "rmse" ? Math.sqrt(num / n) : num / n, k });
    }
  }
  return rows;
}

function MeasureChart({ sc, w, measure }: { sc: SC; w: WindowKey; measure: Measure }) {
  const win = sc.windows[w];
  const options = useMemo<Plot.PlotOptions>(() => {
    const rule = w === "all" ? [Plot.ruleX([parseDay(sc.model_change)], { stroke: "#57534E", strokeDasharray: "2,3" }), Plot.text([parseDay(sc.model_change)], { text: () => "model upgrade", dy: -6, frameAnchor: "top", fill: "#57534E" })] : [];
    if (measure === "spread") {
      const s = sc.spread;
      const i0 = s.day.findIndex((d) => d >= win.start);
      const rows: { day: Date; v: number; k: string; kind: string }[] = [];
      for (const [k, f] of Object.entries(s.forecasts)) {
        for (let i = Math.max(0, i0); i < s.day.length; i++) {
          if (f.spread[i] != null) rows.push({ day: parseDay(s.day[i]), v: f.spread[i]!, k, kind: "spread" });
          if (f.error[i] != null) rows.push({ day: parseDay(s.day[i]), v: f.error[i]!, k, kind: "error" });
        }
      }
      const color = (k: string) => ENSEMBLE_COLOR[k] ?? MODEL_COLOR.corrected;
      return {
        height: 340,
        marginRight: 140,
        y: { label: "m/s", grid: true, zero: true },
        x: { type: "utc", label: null },
        marks: [
          ...rule,
          ...Object.keys(s.forecasts).flatMap((k) => [
            Plot.lineY(rows.filter((r) => r.k === k && r.kind === "error"), { x: "day", y: "v", stroke: color(k), strokeWidth: k === "corrected" ? 2.5 : 1.3 }),
            Plot.lineY(rows.filter((r) => r.k === k && r.kind === "spread"), { x: "day", y: "v", stroke: color(k), strokeDasharray: "4,3", strokeWidth: k === "corrected" ? 2.5 : 1.3 }),
            Plot.text(rows.filter((r) => r.k === k && r.kind === "error"), Plot.selectLast({ x: "day", y: "v", text: () => `${ENSEMBLE_LABEL[k]} error`, dx: 6, textAnchor: "start", fill: color(k) })),
            Plot.text(rows.filter((r) => r.k === k && r.kind === "spread"), Plot.selectLast({ x: "day", y: "v", text: () => `${ENSEMBLE_LABEL[k]} spread`, dx: 6, textAnchor: "start", fill: color(k) })),
          ]),
        ],
      };
    }
    const key = measure === "error" ? "rmse" : "bias";
    const rows = lineRows(sc.series.lead_1, win.start, key, w === "all");
    return {
      height: 340,
      marginRight: 90,
      y: { label: measure === "error" ? "Typical error (m/s)" : "Bias (m/s)", grid: true, zero: measure === "bias" },
      x: { type: "utc", label: null },
      marks: [
        ...rule,
        ...(measure === "bias" ? [Plot.ruleY([0], { stroke: "#A8A29E" })] : []),
        ...ORDER.map((k) => Plot.lineY(rows.filter((r) => r.k === k), { x: "day", y: "v", stroke: MODEL_COLOR[k], strokeWidth: k === "corrected" ? 2.8 : 1.3 })),
        ...ORDER.map((k) => Plot.text(rows.filter((r) => r.k === k), Plot.selectLast({ x: "day", y: "v", text: () => SHORT[k], dx: 6, textAnchor: "start", fill: MODEL_COLOR[k], fontWeight: 600 }))),
      ],
    };
  }, [sc, w, measure, win.start]);
  const label =
    measure === "spread"
      ? "Daily ensemble spread (dashed) and ensemble-mean error (solid) for the AI and physics ensembles and the corrected forecast."
      : `${w === "all" ? "Weekly" : "Daily"} ${measure === "error" ? "typical error" : "bias"} of each forecast, 1 day ahead, ${fmtDay(win.start)} to ${fmtDay(win.end)}.`;
  return <PlotFigure options={options} label={label} />;
}

function bestOf(rows: TableRow[], key: "rmse" | "bias" | "closest") {
  const ok = rows.filter((r) => !r.too_few && r[key] != null);
  if (!ok.length) return null;
  return ok.reduce((b, r) => {
    if (key === "bias") return Math.abs(r.bias!) < Math.abs(b.bias!) ? r : b;
    if (key === "closest") return r.closest! > b.closest! ? r : b;
    return r.rmse! < b.rmse! ? r : b;
  }).forecast;
}

function Table({ rows }: { rows: TableRow[] }) {
  const sorted = ORDER.map((k) => rows.find((r) => r.forecast === k)).filter(Boolean) as TableRow[];
  const best = { rmse: bestOf(sorted, "rmse"), bias: bestOf(sorted, "bias"), closest: bestOf(sorted.filter((r) => r.forecast !== "corrected"), "closest") };
  const cell = (r: TableRow, key: "rmse" | "bias" | "closest") => {
    if (r.too_few) return <TooFew />;
    const v = r[key];
    if (v == null) return "n/a";
    const txt = key === "closest" ? `${Math.round(v * 100)} of 100` : `${v.toFixed(2)} m/s`;
    return <span className={best[key] === r.forecast ? "best" : ""}>{txt}</span>;
  };
  return (
    <table className="scores">
      <thead>
        <tr>
          <th scope="col">Forecast</th>
          <th scope="col">Typical error</th>
          <th scope="col">Bias</th>
          <th scope="col">How often closest</th>
        </tr>
      </thead>
      <tbody>
        {sorted.map((r) => (
          <tr key={r.forecast}>
            <th scope="row">
              <i className="swatch" style={{ background: MODEL_COLOR[r.forecast] }} />
              {LONG[r.forecast]}
            </th>
            <td title={r.rmse_lo != null ? `95% range ${r.rmse_lo.toFixed(2)} to ${r.rmse_hi!.toFixed(2)}` : undefined}>
              {cell(r, "rmse")}
              {!r.too_few && r.rmse_lo != null && (
                <small>
                  95% range {r.rmse_lo.toFixed(2)} to {r.rmse_hi!.toFixed(2)}
                </small>
              )}
              <small>n = {count(r.n)}</small>
            </td>
            <td>
              {cell(r, "bias")}
              <small>n = {count(r.n)}</small>
            </td>
            <td>{r.forecast === "corrected" ? <small>not counted</small> : cell(r, "closest")}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function SkillGrid({ rows }: { rows: SC["windows"]["all"]["grid"] }) {
  const main = rows.filter((r) => r.obs_set === "main");
  const regions = ["all", "north_sea", "norwegian_sea", "skagerrak", "coastal_waters"];
  const cols = [1, 2, 3].flatMap((k) => regions.map((g) => ({ k, g })));
  const get = (f: ForecastKey, k: number, g: string) => main.find((r) => r.forecast === f && r.lead_day === k && r.region === g);
  return (
    <div className="grid-scroll">
      <table className="skill-grid">
        <caption>Typical error relative to the physics forecast (percent; negative is better). A dot marks a clear difference.</caption>
        <thead>
          <tr>
            <th />
            {[1, 2, 3].map((k) => (
              <th key={k} colSpan={regions.length} scope="colgroup">
                Lead day {k}
              </th>
            ))}
          </tr>
          <tr>
            <th />
            {cols.map((c) => (
              <th key={`${c.k}${c.g}`} scope="col" className="vertical">
                {REGION_LABEL[c.g]}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {ORDER.map((f) => (
            <tr key={f}>
              <th scope="row">{SHORT[f]}</th>
              {cols.map((c) => {
                const r = get(f, c.k, c.g);
                if (!r || r.too_few || r.skill_vs_physics_pct == null) return <td key={`${c.k}${c.g}`} className="na">{r?.too_few ? "few" : ""}</td>;
                const v = r.skill_vs_physics_pct;
                const bg = f === "ifs" ? "#F5F5F4" : errorColor(Math.max(-30, Math.min(30, v)) / 6, 5);
                return (
                  <td key={`${c.k}${c.g}`} style={{ background: bg, color: Math.abs(v) > 18 ? "#FAFAF9" : "#1C1C1A" }} title={`n = ${count(r.n)}`}>
                    {f === "ifs" ? "ref" : `${v > 0 ? "+" : ""}${v.toFixed(0)}${r.clear ? " •" : ""}`}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function LeadMultiples({ sc, start }: { sc: SC; start: string }) {
  const rows = (["lead_1", "lead_2", "lead_3"] as const).flatMap((lk, i) => lineRows(sc.series[lk], start, "rmse", true).map((r) => ({ ...r, lead: `Lead day ${i + 1}` })));
  return (
    <PlotFigure
      label="Typical error per day for lead days 1, 2 and 3, one panel each with the same axes."
      options={{
        height: 220,
        width: 900,
        fx: { type: "utc", label: null },
        y: { label: "Typical error (m/s)", grid: true, zero: true },
        x: { type: "utc", label: null, ticks: 3 },
        marks: ORDER.map((k) => Plot.lineY(rows.filter((r) => r.k === k), { fx: "lead", x: "day", y: "v", stroke: MODEL_COLOR[k], strokeWidth: k === "corrected" ? 2 : 1 })),
      }}
    />
  );
}

function WindClasses({ rows }: { rows: SC["windows"]["all"]["wind_classes"] }) {
  const sat = rows.filter((r) => r.class_basis === "satellite" && !r.too_few && r.bias != null);
  const fc = rows.filter((r) => r.class_basis === "forecast" && !r.too_few && r.bias != null);
  const mk = (rs: typeof rows, basis: string) => rs.map((r) => ({ cls: CLASSES[r.wind_class], k: SHORT[r.forecast], bias: r.bias!, basis }));
  return (
    <>
      <p className="small">
        Classed by satellite speed, every forecast looks too weak in strong winds and too strong in light winds (the satellite's own scatter is in the
        class choice); the same scores classed by forecast speed are shown alongside.
      </p>
      <PlotFigure
        label="Bias of each forecast by wind speed class, classed by satellite speed and by forecast speed."
        options={{
          height: 240,
          width: 900,
          fx: { type: "utc", label: null },
          x: { label: "Wind class (m/s)", domain: CLASSES },
          y: { label: "Bias (m/s)", grid: true },
          color: { domain: ORDER.map((k) => SHORT[k]), range: ORDER.map((k) => MODEL_COLOR[k]) },
          marks: [Plot.ruleY([0], { stroke: "#A8A29E" }), Plot.dot([...mk(sat, "Classed by satellite"), ...mk(fc, "Classed by forecast")], { fx: "basis", x: "cls", y: "bias", fill: "k", r: 4 })],
        }}
      />
    </>
  );
}

function Probabilistic({ win }: { win: SC["windows"]["all"] }) {
  const rows = [...win.ensemble, ...win.corrected];
  return (
    <>
      <table className="scores">
        <caption>CRPS (lower is better) and calibration, all regions.</caption>
        <thead>
          <tr>
            <th scope="col">Forecast</th>
            <th scope="col">Lead day</th>
            <th scope="col">CRPS</th>
            <th scope="col">Spread / error</th>
            <th scope="col">80% range holds</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={`${r.forecast}${r.lead_day}`}>
              <th scope="row">{ENSEMBLE_LABEL[r.forecast] ?? r.forecast}</th>
              <td>{r.lead_day}</td>
              <td>
                {r.too_few ? <TooFew /> : `${r.crps?.toFixed(2)} m/s`}
                <small>n = {count(r.n)}</small>
              </td>
              <td>{r.spread_error_ratio != null ? r.spread_error_ratio.toFixed(2) : r.spread != null && r.median_rmse ? (r.spread / r.median_rmse).toFixed(2) : "n/a"}</td>
              <td>{r.coverage80 != null ? `${Math.round(r.coverage80 * 100)} of 100` : "n/a"}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="small">
        The ensembles' CRPS is the fair estimate from their members. The corrected forecast's comes from its seven quantiles, which reads slightly
        lower than a full CRPS of the same forecast (the size is given in the documentation).
      </p>
      <PlotFigure
        label="Rank histograms of the satellite value among the ensemble members, lead day 1; flat means well calibrated."
        options={{
          height: 200,
          width: 900,
          fx: { type: "utc", label: null },
          y: { label: "Share", grid: true },
          x: { label: "Rank of the satellite value", ticks: [] },
          marks: Object.entries(win.rank_histograms)
            .filter(([k]) => k.endsWith("_1"))
            .map(([k, h]) =>
              Plot.barY(
                h.counts.map((c, i) => ({ i, share: c / h.n, who: ENSEMBLE_LABEL[k.replace(/_1$/, "")] })),
                { fx: "who", x: "i", y: "share", fill: ENSEMBLE_COLOR[k.replace(/_1$/, "")] },
              ),
            ),
        }}
      />
    </>
  );
}

export function Scorecard({ params, set }: { params: Record<string, string>; set: (p: Record<string, string>) => void }) {
  const sc = useData<SC>("demo/scorecard.json");
  const w = (["30", "90", "all"].includes(params.window) ? params.window : "90") as WindowKey;
  const measure = (["error", "bias", "spread"].includes(params.measure) ? params.measure : "error") as Measure;
  return (
    <section>
      <Intro what="How the forecasts compare over time, for forecasts made 1 day ahead." how="Choose a period and a measure." />
      <div className="control-bar">
        <Segmented<WindowKey>
          label="Window"
          value={w}
          choices={[
            { key: "30", label: "30 days" },
            { key: "90", label: "90 days" },
            { key: "all", label: "All" },
          ]}
          onChange={(v) => set({ window: v })}
        />
        <Segmented<Measure>
          label="Measure"
          value={measure}
          choices={[
            { key: "error", label: "Error" },
            { key: "bias", label: "Bias" },
            { key: "spread", label: "Spread" },
          ]}
          onChange={(v) => set({ measure: v })}
        />
      </div>
      <Gate data={sc} missing="No scores yet.">
        {(d) => {
          const win = d.windows[w];
          return (
            <>
              <MeasureChart sc={d} w={w} measure={measure} />
              {w === "all" && measure !== "spread" && <p className="small">Weekly values over the whole period; 30 and 90 days show daily values.</p>}
              {d.corrected_from && <p className="small">Corrected forecast shown only on days it did not learn from (from {fmtDay(d.corrected_from)}).</p>}
              {measure === "spread" && <p className="small">The regional model has no ensemble in this project.</p>}
              <Table rows={win.table} />
              <p className="small">
                {fmtDay(win.start)} to {fmtDay(win.end)}. The 95% range comes from resampling whole weeks of days.
              </p>
              <Details summary="Details">
                <SkillGrid rows={win.grid} />
                <h3>By lead day</h3>
                <LeadMultiples sc={d} start={win.start} />
                <h3>By wind speed</h3>
                <WindClasses rows={win.wind_classes} />
                <h3>Ensembles and the corrected forecast</h3>
                <Probabilistic win={win} />
              </Details>
            </>
          );
        }}
      </Gate>
    </section>
  );
}
