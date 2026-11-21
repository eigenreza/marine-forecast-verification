# Data notice

This project uses the data below. Every published product (site, data files, API answers) carries the credits listed here. All derived data were changed by this project: values are subset to the area 56 to 71 N, 0 to 20 E, interpolated to satellite observation times and positions, averaged over 0.25 degree cells, scored and, for the corrected forecast, combined by a statistical model.

## Satellite winds: Copernicus Marine Service

- Product: Global Ocean Daily Gridded Sea Surface Winds from Scatterometer, `WIND_GLO_PHY_L3_NRT_012_002`, 0.25 degree datasets (Metop-B and Metop-C ASCAT, HY-2B and HY-2C HSCAT, Oceansat-3 OSCAT, FY-3E WindRAD).
- DOI: https://doi.org/10.48670/moi-00182
- Licence: Licence to use the Copernicus Marine Service products (https://marine.copernicus.eu/user-corner/service-commitments-and-licence).
- Credit (value-added products): **Generated using E.U. Copernicus Marine Service Information; https://doi.org/10.48670/moi-00182**
- Credit (redistributed satellite cells): **E.U. Copernicus Marine Service Information; https://doi.org/10.48670/moi-00182**

## Forecasts: ECMWF open data (AIFS Single, IFS, AIFS ENS, IFS ENS)

- Source: www.ecmwf.int, open data (https://www.ecmwf.int/en/forecasts/datasets/open-data), read from the ECMWF open-data mirror on Amazon Web Services and, for AIFS Single and both ensembles, from the dynamical.org copies.
- Licence: Creative Commons Attribution 4.0 International (CC BY 4.0, https://creativecommons.org/licenses/by/4.0/) and the ECMWF Terms of Use for open data.
- Copyright: **© European Centre for Medium-Range Weather Forecasts (ECMWF)**, for the years of the forecast runs used (2025 and 2026).
- Credit: **This service is based on data and products of the European Centre for Medium-Range Weather Forecasts (ECMWF).**
- Licence statement: **This ECMWF data is published under a Creative Commons Attribution 4.0 International (CC BY 4.0).**
- Disclaimer: ECMWF does not accept any liability whatsoever for any error or omission in the data, their availability, or for any loss or damage arising from their use.
- Changes: the data were subset, interpolated, averaged and combined as described at the top of this notice.

## Forecasts: dynamical.org

- Datasets: ECMWF AIFS Single forecast, ECMWF AIFS ENS forecast, ECMWF IFS ENS forecast (15 day, 0.25 degree), Icechunk Zarr stores (https://dynamical.org/catalog/).
- Licence: CC BY 4.0 and the ECMWF Terms of Use.
- Credit: **ECMWF AIFS ENS forecast data processed by dynamical.org from ECMWF Open Data. ECMWF IFS ENS forecast data processed by dynamical.org from ECMWF Open Data.** AIFS Single likewise.

## Regional forecast: MET Norway

- Product: MEPS (MetCoOp Ensemble Prediction System), deterministic member, from the MET Norway THREDDS server (https://thredds.met.no).
- Licence: Norwegian Licence for Open Government Data (NLOD) and Creative Commons Attribution 4.0 International (CC BY 4.0) (https://www.met.no/en/free-meteorological-data/Licensing-and-crediting).
- Credit: **Based on data from MET Norway** (The Norwegian Meteorological Institute).

## Offshore wind areas: NVE

- Dataset: Havvind (Norwegian Water Resources and Energy Directorate, NVE), map service https://kart.nve.no/enterprise/rest/services/Havvind/MapServer. Used: the outlines of Utsira Nord and Sørlige Nordsjø II.
- Licence: Norwegian Licence for Open Government Data (NLOD) 1.0, as listed on data.norge.no.
- Credit: **Contains data under the Norwegian licence for Open Government data (NLOD) distributed by the Norwegian Water Resources and Energy Directorate (NVE).**

## Fairways: Kystverket

- Dataset: Hovedled og biled (Norwegian Coastal Administration, Kystverket), WFS https://wfs.geonorge.no/skwms1/wfs.farled.
- Licence: Norwegian Licence for Open Government Data (NLOD) 2.0 (https://data.norge.no/nlod/en/2.0).
- Credit: **Contains data under the Norwegian licence for Open Government data (NLOD) distributed by the Norwegian Coastal Administration (Kystverket).** Main fairways were selected and clipped to the area, and three passages were widened by 3 km to form named areas.

## Coastline and land: Natural Earth

- Dataset: Natural Earth 1:10m land polygons (https://www.naturalearthdata.com).
- Licence: public domain. Credit (optional): **Made with Natural Earth.**

## Basemap: OpenFreeMap and OpenStreetMap

- Vector tiles from OpenFreeMap (https://openfreemap.org), map data from OpenStreetMap (https://www.openstreetmap.org/copyright), Open Database License.
- Credit (shown on every map): **OpenFreeMap © OpenMapTiles Data from OpenStreetMap**

## Code

The code of this project is released under the MIT licence (see `LICENSE`). The licences above apply to the data, not to the code.
