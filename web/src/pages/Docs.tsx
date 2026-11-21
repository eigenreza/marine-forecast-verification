import { API_URL } from "../lib/data";

const REPO = "https://github.com/eigenreza/marine-forecast-verification";
const API = API_URL || "https://<api-host>";

export function HowItWorks() {
  return (
    <article className="prose">
      <h1>How it works</h1>
      <h2>How to use this site</h2>
      <ul>
        <li>
          <strong>Today</strong>: which forecast was closest to the satellites on the latest satellite day, place by place.
        </li>
        <li>
          <strong>Map</strong>: where at sea each forecast was too weak or too strong; pick a forecast and how many days ahead.
        </li>
        <li>
          <strong>Scorecard</strong>: how the forecasts compare over weeks and months.
        </li>
        <li>
          <strong>Next 3 days</strong>: the corrected forecast for a place, with how sure it is.
        </li>
        <li>
          <strong>Bulletin</strong>: the day in plain words, and a box to ask about the data.
        </li>
        <li>
          <strong>Operations</strong>: whether the daily pipeline is healthy right now.
        </li>
      </ul>
      <h2>Questions</h2>
      <h3>What is checked against what?</h3>
      <p>
        Four wind forecasts for the seas off Norway are compared with wind measured from space: the AI forecast (ECMWF AIFS), the physics forecast (ECMWF
        IFS), the regional forecast (MET Norway MEPS) and the corrected forecast, which combines them. All are 10 m wind speed forecasts from the 00 UTC
        run, matched to each satellite measurement at its own time and place.
      </p>
      <h3>Why satellites?</h3>
      <p>
        Scatterometers on the Metop-B and Metop-C satellites measure wind over the open sea every day, where weather stations are few. A satellite value
        is a measurement with its own error, not the truth; that error is in every score and is the same for every forecast. Scatterometers measure
        stress-equivalent wind, which differs slightly from the true 10 m wind in stable or unstable air; every forecast is compared the same way.
      </p>
      <h3>Why do some days have few measurements?</h3>
      <p>
        The satellites cover the area in swaths; rain, sea ice and land near the coast make measurements unusable, and the scores leave out cells closer
        than 25 km to the coast. On some days only parts of the area are seen. Every score shows how many measurements it rests on, and a score from fewer
        than 30 measurements or 5 days is shown as "too few to tell".
      </p>
      <h3>Why does the corrected forecast start late?</h3>
      <p>
        A model must not be scored on the days it learned from. The corrected forecast is shown and scored only on days after its training and
        calibration period.
      </p>
      <h3>What are the limits?</h3>
      <p>
        On the day itself (1 day ahead) the forecasts have already seen earlier satellite passes through data assimilation, so short-range scores are not
        fully independent of the satellites. Coastal waters and the Skagerrak have few usable measurements because the satellite footprint touches land;
        they are reported separately. The corrected forecast learns where and when satellites pass and is applied everywhere at every hour.
      </p>
      <h3>How are differences called clear?</h3>
      <p>
        Intervals come from resampling whole weeks of days (a moving-block bootstrap), because errors on neighboring days are related. A difference
        between two forecasts is called clear only when its 95% interval leaves out zero.
      </p>
      <p>
        Full method: <a href={`${REPO}/blob/main/docs/verification.md`}>verification</a>,{" "}
        <a href={`${REPO}/blob/main/docs/correction-model.md`}>correction model</a>, <a href={`${REPO}/blob/main/docs/pipeline.md`}>pipeline</a>.
      </p>
    </article>
  );
}

export function DataApi() {
  return (
    <article className="prose">
      <h1>Data and API</h1>
      <h2>Published files</h2>
      <p>
        Everything on this site is read from static files published next to it each day, listed with sizes and checksums in{" "}
        <a href="./data/manifest.json">data/manifest.json</a> and catalogued in STAC at <a href="./data/stac/catalog.json">data/stac/catalog.json</a>.
      </p>
      <ul>
        <li>
          <code>data/scores/*.parquet</code>: daily score sums for every forecast, lead day, region and wind class, whole history.
        </li>
        <li>
          <code>data/collocated/YYYY/YYYYMMDD.parquet</code>: every satellite measurement matched with every forecast, last 90 days (GeoParquet).
        </li>
        <li>
          <code>data/fields/YYYY/YYYYMMDD/</code>: daily error fields, Cloud Optimized GeoTIFF per forecast and lead day, and NetCDF, last 14 days.
        </li>
        <li>
          <code>data/cube/verification.zarr</code>: the same fields as one Zarr cube.
        </li>
        <li>
          <code>data/corrected/YYYY/YYYYMMDD/</code>: corrected forecast for the next 3 days with quantiles (NetCDF) and previews (GeoTIFF), last 14 runs.
        </li>
        <li>
          <code>data/satwind/YYYY/YYYYMMDD.parquet</code>: satellite winds on 0.25 degree cells, last 14 days.
        </li>
        <li>
          <code>data/demo/</code> and <code>data/ops/</code>: the small JSON files this site reads, each with a schema version.
        </li>
      </ul>
      <h2>API</h2>
      <p>
        A small HTTP API serves scores, the corrected forecast at a point and catalogue search. Interactive documentation:{" "}
        <a href={`${API}/docs`}>{API}/docs</a>. It may take up to a minute to wake.
      </p>
      <pre tabIndex={0}>{`curl "${API}/scores?lead_day=1&region=north_sea&window=last_30_days"
curl "${API}/forecast?lat=59.3&lon=4.5"
curl "${API}/catalog/search?collection=verification-fields&start=2026-11-01"
curl "${API}/health"`}</pre>
      <h2>Sources and licences</h2>
      <ul>
        <li>
          Satellite winds: Copernicus Marine Service, product WIND_GLO_PHY_L3_NRT_012_002. Generated using E.U. Copernicus Marine Service Information;{" "}
          <a href="https://doi.org/10.48670/moi-00182">doi:10.48670/moi-00182</a>.
        </li>
        <li>
          Forecasts: this service is based on data and products of the European Centre for Medium-Range Weather Forecasts (ECMWF). This ECMWF data is
          published under a Creative Commons Attribution 4.0 International (CC BY 4.0) licence. ECMWF does not accept any liability whatsoever for any
          error or omission in the data, their availability, or for any loss or damage arising from their use. The data were subset, interpolated and
          combined by this project.
        </li>
        <li>Ensembles and AIFS: ECMWF forecast data processed by dynamical.org from ECMWF Open Data (CC BY 4.0).</li>
        <li>Regional forecast: based on data from MET Norway (NLOD and CC BY 4.0).</li>
        <li>
          Contains data under the Norwegian licence for Open Government data (NLOD) distributed by NVE (offshore wind areas) and by Kystverket
          (fairways).
        </li>
        <li>Basemap: OpenFreeMap © OpenMapTiles Data from OpenStreetMap. Coastline: Made with Natural Earth.</li>
      </ul>
      <p>
        Exact attribution texts: <a href={`${REPO}/blob/main/DATA_NOTICE.md`}>DATA_NOTICE.md</a>. Code: MIT licence.
      </p>
    </article>
  );
}
