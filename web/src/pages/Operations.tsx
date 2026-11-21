import * as Plot from "@observablehq/plot";
import { PlotFigure } from "../components/PlotFigure";
import { Details, Gate, useData } from "../components/ui";
import type { Status } from "../lib/data";
import { fmtDay, fmtTime, hoursAgo, shiftDay } from "../lib/format";

// Staleness is judged here, in the visitor's browser, against the current time:
// a pipeline that stopped shows as overdue even though its last file says "ok".

const OVERDUE_H = 30;

function StatusLine({ s }: { s: Status }) {
  const now = Date.now();
  const stale = s.sources.filter((x) => !x.newest || hoursAgo(x.newest, now) > x.limit_hours);
  const last = s.last_run;
  const age = last ? hoursAgo(last.ended, now) : Infinity;
  if (!last || age > OVERDUE_H) {
    return (
      <p className="status amber">
        <i className="dot" /> Last run is overdue{last ? ` (finished ${Math.round(age)} hours ago)` : ""}.
      </p>
    );
  }
  const ok = stale.length === 0 && last.status === "ok";
  return (
    <p className={`status ${ok ? "green" : "amber"}`}>
      <i className="dot" /> {stale.length === 0 ? "All sources fresh." : `${stale.length} source${stale.length > 1 ? "s" : ""} late.`} Last run finished{" "}
      {fmtTime(last.ended)}, {Math.round(last.seconds / 60)} minutes{last.status !== "ok" ? ", with failures" : ""}.
    </p>
  );
}

export function Operations() {
  const st = useData<Status>("ops/status.json");
  return (
    <section>
      <Gate data={st} missing="No operations data yet.">
        {(s) => {
          const now = Date.now();
          return (
            <>
              <StatusLine s={s} />
              <table className="scores">
                <thead>
                  <tr>
                    <th scope="col">Source</th>
                    <th scope="col">Last data received</th>
                    <th scope="col">Freshness limit</th>
                    <th scope="col">Status</th>
                  </tr>
                </thead>
                <tbody>
                  {s.sources.map((x) => {
                    const fresh = x.newest != null && hoursAgo(x.newest, now) <= x.limit_hours;
                    return (
                      <tr key={x.key}>
                        <th scope="row" title={x.why}>
                          {x.label}
                        </th>
                        <td>
                          {x.received ? `${fmtDay(x.received)} ${fmtTime(x.received)}` : "none"}
                          {x.newest && (
                            <small>
                              {x.key === "satwind" ? `satellite day ${fmtDay(shiftDay(x.newest, -1))}` : `00 UTC run of ${fmtDay(x.newest)}`}
                            </small>
                          )}
                        </td>
                        <td>{x.limit_hours} hours</td>
                        <td className={fresh ? "ok" : "late"}>{fresh ? "fresh" : x.newest ? "late" : "missing"}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
              <PlotFigure
                label="Run time of each daily run over the last 30 days, in minutes."
                options={{
                  height: 180,
                  y: { label: "Minutes", grid: true, zero: true },
                  x: { type: "utc", label: null, domain: [new Date(now - 30 * 864e5), new Date(now)], tickFormat: "%d %b" },
                  marks: [Plot.rectY(s.runs.map((r) => ({ d: new Date(r.started), m: r.seconds / 60, ok: r.status === "ok" })), { x: "d", y: "m", fill: (r) => (r.ok ? "#1D4E89" : "#B45309"), interval: "day", inset: 1 })],
                }}
              />
              <h2>Recent incidents</h2>
              {s.incidents.length === 0 && s.open_alerts.length === 0 ? (
                <p>No incidents in the last 60 days.</p>
              ) : (
                <ul className="incidents">
                  {s.open_alerts.map((a) => (
                    <li key={a.key}>
                      <strong>Open since {fmtDay(a.opened)}:</strong> {a.message} {a.action}
                    </li>
                  ))}
                  {s.incidents.map((a) => (
                    <li key={`${a.key}${a.opened}`}>
                      {fmtDay(a.opened)}: {a.message} {a.action} Cleared {fmtDay(a.cleared!)}.
                    </li>
                  ))}
                </ul>
              )}
              <Details summary="Details">
                <p>
                  Quality checks in the last run: {s.quality.checked}, errors {s.quality.errors}, warnings {s.quality.warnings}.
                </p>
                {s.quality.problems.length > 0 && (
                  <ul>
                    {s.quality.problems.map((p, i) => (
                      <li key={i}>
                        {p.product} {p.key}: {p.check} {p.detail}
                      </li>
                    ))}
                  </ul>
                )}
                <p>Why each freshness limit: {s.sources.map((x) => `${x.label}: ${x.why}`).join(" ")}</p>
                {s.delivery.length > 0 && (
                  <PlotFigure
                    label="Hours from forecast run time to storage by the pipeline, per source."
                    options={{
                      height: 200,
                      y: { label: "Hours after run time", grid: true },
                      x: { type: "utc", label: null },
                      color: { legend: true },
                      marks: [Plot.dot(s.delivery.map((x) => ({ ...x, t: new Date(x.data_time) })), { x: "t", y: "hours", fill: "source" })],
                    }}
                  />
                )}
                {s.delivery.length > 0 && (
                  <table className="scores">
                    <caption>Data received in the last 60 days</caption>
                    <thead>
                      <tr>
                        <th scope="col">Source</th>
                        <th scope="col">Runs</th>
                        <th scope="col">Volume</th>
                      </tr>
                    </thead>
                    <tbody>
                      {Object.entries(
                        s.delivery.reduce<Record<string, { n: number; bytes: number }>>((acc, x) => {
                          acc[x.source] = { n: (acc[x.source]?.n ?? 0) + 1, bytes: (acc[x.source]?.bytes ?? 0) + x.bytes };
                          return acc;
                        }, {}),
                      ).map(([src, v]) => (
                        <tr key={src}>
                          <th scope="row">{src}</th>
                          <td>{v.n}</td>
                          <td>{(v.bytes / 1e6).toFixed(0)} MB</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
                <p>The drift report and model decisions are on the Next 3 days page under Details.</p>
              </Details>
            </>
          );
        }}
      </Gate>
    </section>
  );
}
