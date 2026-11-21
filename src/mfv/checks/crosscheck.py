"""Cross-check the dynamical.org Zarr copies against ECMWF GRIB2 open data.

For a given run and steps, 10 m wind is read from both sources over the area
and compared grid point by grid point.

dynamical.org rounds float32 values to a few mantissa bits to improve
compression, so the expected difference at each point is at most one GRIB2
packing step plus the relative rounding 2**-(bits + 1) times the value. The
number of kept bits is measured from the Zarr data, not assumed.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import httpx
import numpy as np

from mfv.config import USER_AGENT
from mfv.sources import dynamical, ecmwf_grib

# (Zarr model, GRIB2 product, members to compare)
CASES = (
    ("aifs", "aifs", None),
    ("ifs_ens", "ifs_ens", (1, 50)),  # open-data index lists no control member for IFS ENS
    ("aifs_ens", "aifs_ens_cf", (0,)),
    ("aifs_ens", "aifs_ens_pf", (1, 50)),
)


def kept_mantissa_bits(values: np.ndarray) -> int:
    """Smallest number of float32 mantissa bits that represents every value exactly."""
    m = values.astype(np.float32).ravel().view(np.uint32) & 0x7FFFFF
    for k in range(24):
        if np.all((m & ((1 << (23 - k)) - 1)) == 0):
            return k
    return 23


def compare(run: datetime, steps: tuple[int, ...] = (0, 24, 72)) -> list[dict]:
    rows: list[dict] = []
    with httpx.Client(headers={"User-Agent": USER_AGENT}, follow_redirects=True) as client:
        for zmodel, gproduct, members in CASES:
            z = dynamical.read_run(zmodel, run, steps)
            for step in steps:
                url = ecmwf_grib.grib_url(gproduct, run, step)
                blob, _ = ecmwf_grib.fetch_messages(url, client=client, numbers=members)
                g = ecmwf_grib.decode(blob)
                prec = ecmwf_grib.packing_precision(blob)
                for var, short in (("u10", "10u"), ("v10", "10v")):
                    for m in members if members is not None else (None,):
                        zf = z[var].sel(step=np.timedelta64(step, "h"))
                        gf = g[var]
                        if m is not None:
                            zf = zf.sel(number=m)
                            if "number" in gf.dims:
                                gf = gf.sel(number=m)
                        zf, gf = (
                            zf.transpose("latitude", "longitude"),
                            gf.transpose("latitude", "longitude"),
                        )
                        if (
                            zf.shape != gf.shape
                            or not np.allclose(zf.latitude, gf.latitude)
                            or not np.allclose(zf.longitude, gf.longitude)
                        ):
                            raise ValueError(f"grid mismatch for {zmodel} {var} step {step}")
                        gv = gf.values.astype(np.float64)
                        diff = np.abs(zf.values.astype(np.float64) - gv)
                        step_size, packing = prec[f"{short}:{m or 0}"]
                        bits = kept_mantissa_bits(zf.values)
                        tol = step_size + np.abs(gv) * 2.0 ** -(bits + 1)
                        rows.append(
                            {
                                "zarr_model": zmodel,
                                "grib_product": gproduct,
                                "run": run.strftime("%Y-%m-%dT%HZ"),
                                "step_h": step,
                                "var": var,
                                "member": m,
                                "n_points": int(diff.size),
                                "nan_zarr": int(np.isnan(zf.values).sum()),
                                "max_abs_diff": float(np.nanmax(diff)),
                                "mean_abs_diff": float(np.nanmean(diff)),
                                "grib_packing": packing,
                                "grib_step": step_size,
                                "zarr_mantissa_bits": bits,
                                "max_diff_over_tolerance": float(np.nanmax(diff / tol)),
                                "within_tolerance": bool(np.all(diff <= tol + 1e-6)),
                            }
                        )
    return rows


def run_crosscheck(runs: list[datetime], out: Path) -> dict:
    rows = [r for run in runs for r in compare(run)]
    result = {
        "schema_version": 1,
        "check": "zarr_vs_grib2",
        "rows": rows,
        "all_within_tolerance": all(r["within_tolerance"] for r in rows),
        "max_abs_diff": max(r["max_abs_diff"] for r in rows),
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=2))
    return result
