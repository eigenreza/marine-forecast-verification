import { useMemo } from "react";
import { CellMap, type CellFeature } from "../components/CellMap";
import { DateStepper, Details, Gate, useData } from "../components/ui";
import type { DayFile, ForecastKey, Index, Status } from "../lib/data";
import { count, fmtDay, hoursAgo, ms, outOf100 } from "../lib/format";
import { LONG, MODEL_COLOR, SHORT } from "../lib/theme";

const RAW: ForecastKey[] = ["aifs", "ifs", "meps"];
const SWATH = "#D6D3D1";

const IN_SENTENCE: Record<ForecastKey, string> = {
  aifs: "the AI forecast",
  ifs: "the physics forecast",
  meps: "the regional forecast",
  corrected: "the corrected forecast",
};

// Model names carry their color as a thin underline, not as colored text.
function Name({ k }: { k: ForecastKey }) {
  return (
    <span className="model-name" style={{ textDecorationColor: MODEL_COLOR[k] }}>
      {IN_SENTENCE[k]}
    </span>
  );
}

function Headline({ d }: { d: DayFile }) {
  const h = d.headline;
  const f = h.forecasts;
  const best = h.ranking[0];
  if (!best) return <h1 className="headline">On {fmtDay(d.day, false)} there were too few satellite measurements to tell which forecast was closest.</h1>;
  const other: ForecastKey = best === "ifs" ? h.ranking[1] : "ifs";
  return (
    <h1 className="headline">
      On {fmtDay(d.day, false)} <Name k={best} /> was closest to the satellites: typical error {ms(f[best]?.rmse)}
      {other && f[other] ? (
        <>
          , against {ms(f[other]?.rmse)} for <Name k={other} />.
        </>
      ) : (
        "."
      )}
    </h1>
  );
}

function Numbers({ d }: { d: DayFile }) {
  const f = d.headline.forecasts;
  const shown = RAW.filter((k) => f[k]);
  // The check mark follows the headline: the lowest typical error.
  const best = d.headline.ranking[0] ?? null;
  const c = f.corrected;
  return (
    <div>
      <div className="numbers">
        {shown.map((k) => (
          <div key={k} className="number" style={{ borderTopColor: MODEL_COLOR[k] }}>
            <div className="number-label">
              {LONG[k]} {k === best && <span aria-label="lowest typical error">✓</span>}
            </div>
            {f[k]!.too_few ? (
              <div className="number-main">Too few to tell</div>
            ) : (
              <>
                <div className="number-main">within 2 m/s in {outOf100(f[k]!.within2)} places</div>
                <div className="number-sub">typical error {ms(f[k]!.rmse)}</div>
              </>
            )}
          </div>
        ))}
      </div>
      {c && !c.too_few && (
        <p className="corrected-line">
          Corrected forecast: within 2 m/s in {outOf100(c.within2)} places, typical error {ms(c.rmse)}.
        </p>
      )}
      <p className="small">Checked against {count(d.headline.n_obs)} satellite measurements.</p>
      {d.headline.few_obs && <p className="small caution">Few satellite measurements on this day, read with care.</p>}
    </div>
  );
}

export function Today({ date, setDate }: { date: string | null; setDate: (d: string) => void }) {
  const index = useData<Index>("demo/index.json");
  const status = useData<Status>("ops/status.json");
  const day = index.state === "ready" ? (date && index.data.day_files.includes(date) ? date : index.data.latest_day) : null;
  const file = useData<DayFile>(day ? `demo/day/${day}.json` : null);

  const cells: CellFeature[] = useMemo(() => {
    if (file.state !== "ready") return [];
    const c = file.data.cells;
    // Cells the satellites saw but where not every forecast had a value are drawn
    // in pale grey, so the swath stays visible.
    return c.lat.map((lat, i) => ({ index: i, lat, lon: c.lon[i], color: c.closest[i] ? MODEL_COLOR[c.closest[i]!] : SWATH }));
  }, [file]);

  const stale = status.state === "ready" && status.data.last_run ? hoursAgo(status.data.last_run.ended) : 0;

  return (
    <section>
      <p className="context">Wind at sea off Norway · checked by satellite every day</p>
      <Gate data={index} missing="No data for this day yet.">
        {(idx) => (
          <Gate data={file} missing="No data for this day yet.">
            {(d) => (
              <>
                <Headline d={d} />
                <div className="today-grid">
                  <figure className="today-map">
                    <CellMap
                      cells={cells}
                      outlines={false}
                      height={440}
                      label={`Map of which raw forecast was closest to the satellite in each place on ${fmtDay(d.day)}.`}
                    />
                    <div className="key" aria-hidden="true">
                      <span>
                        <i style={{ background: SWATH }} />
                        Measured, not compared
                      </span>
                      {RAW.map((k) => (
                        <span key={k}>
                          <i style={{ background: MODEL_COLOR[k] }} />
                          {SHORT[k]}
                        </span>
                      ))}
                    </div>
                    <figcaption>Closest forecast, place by place. Forecasts made at 00 UTC on the same day (1 day ahead).</figcaption>
                  </figure>
                  <div>
                    <Numbers d={d} />
                    <DateStepper value={d.day} days={idx.day_files} provisional={idx.provisional} onChange={setDate} />
                    {stale > 30 && <p className="small caution">Data last updated {Math.round(stale)} hours ago.</p>}
                  </div>
                </div>
                <Details summary="Details: how this is measured">
                  <p>
                    Scatterometers on the Metop-B and Metop-C satellites measure the wind just above the sea surface by the way the surface scatters radar
                    pulses. Each measurement covers a cell of about 25 km and carries its own time. Every forecast is taken at that time and place and
                    compared with the measurement.
                  </p>
                  <p>
                    "Typical error" is the root mean square difference between forecast and satellite wind speed: lower is better. "Within 2 m/s" counts
                    the places where the forecast was that close.
                  </p>
                  <p>
                    The latest complete satellite day is shown, not today: the satellite data for a day are published around midday on the following day,
                    and the last three days are updated as late passes arrive (marked provisional). "1 day ahead" means the forecast made at 00 UTC on
                    the same day.
                  </p>
                  <p>Satellites used on this day: {d.satellites.join(", ")}. The main scores use Metop-B and Metop-C only.</p>
                </Details>
              </>
            )}
          </Gate>
        )}
      </Gate>
    </section>
  );
}
