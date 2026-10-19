"""Regenerate the deterministic NetCDF3 fixture used by OG-403 tests."""

from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from scipy.io import netcdf_file


OUTPUT = Path(__file__).parents[2] / "src/oceangraph/data/grids/noaa_crw_grid_v1.nc"
FILL = np.int16(-32768)
ORIGIN = datetime(1970, 1, 1, tzinfo=timezone.utc)


def day(year: int, month: int, value: int) -> float:
    return (datetime(year, month, value, tzinfo=timezone.utc) - ORIGIN).total_seconds() / 86400


def add_packed(dataset, name, values, units, long_name):
    variable = dataset.createVariable(name, "i2", ("time", "lat", "lon"))
    variable._FillValue = FILL
    variable.missing_value = FILL
    variable.scale_factor = np.float32(0.1)
    variable.add_offset = np.float32(0.0)
    variable.valid_min = np.int16(-1000)
    variable.valid_max = np.int16(5000)
    variable.units = units
    variable.long_name = long_name
    variable[:] = np.asarray(values, dtype=np.int16)


def main() -> None:
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    with netcdf_file(str(OUTPUT), "w", version=1) as dataset:
        dataset.Conventions = "CF-1.8"
        dataset.title = "Synthetic NOAA CRW-like grid fixture for OceanGraph OG-403"
        dataset.history = "Invented CC0 values; not a NOAA product or scientific evidence."
        dataset.geospatial_bounds_crs = "EPSG:4326"
        dataset.createDimension("time", 3)
        dataset.createDimension("lat", 3)
        dataset.createDimension("lon", 4)

        time = dataset.createVariable("time", "f8", ("time",))
        time.units = "days since 1970-01-01 00:00:00 UTC"
        time.calendar = "gregorian"
        time.standard_name = "time"
        time[:] = np.asarray(
            [day(2023, 7, 1), day(2023, 7, 2), day(2023, 7, 3)], dtype=np.float64
        )

        latitude = dataset.createVariable("lat", "f4", ("lat",))
        latitude.units = "degrees_north"
        latitude.standard_name = "latitude"
        latitude[:] = np.asarray([20.0, 10.0, 0.0], dtype=np.float32)

        longitude = dataset.createVariable("lon", "f4", ("lon",))
        longitude.units = "degrees_east"
        longitude.standard_name = "longitude"
        longitude[:] = np.asarray([160.0, 170.0, 185.0, 200.0], dtype=np.float32)

        add_packed(
            dataset,
            "CRW_SST",
            [
                [[270, 271, 272, 273], [280, 290, FILL, 300], [300, 301, 302, 303]],
                [[271, 272, 273, 274], [281, 291, 292, 301], [301, 302, 303, 304]],
                [[272, 273, 274, 275], [282, 293, 294, 302], [302, 303, 304, 305]],
            ],
            "degree_C",
            "Synthetic sea-surface temperature",
        )
        add_packed(
            dataset,
            "CRW_SSTA",
            [
                [[-10, 0, 10, 20], [0, 10, 20, 30], [5, 10, 15, 20]],
                [[-5, 5, 15, 25], [1, FILL, 30, 31], [6, 11, 16, 21]],
                [[0, 10, 20, 30], [2, 20, 40, 32], [7, 12, 17, 22]],
            ],
            "degree_C",
            "Synthetic sea-surface temperature anomaly",
        )
        add_packed(
            dataset,
            "CRW_HOTSPOT",
            [
                [[0, 0, 0, 0], [0, 5, 10, 15], [0, 0, 5, 10]],
                [[0, 0, 5, 10], [0, 10, 20, 20], [0, 5, 10, 15]],
                [[0, 5, 10, 15], [5, 15, 25, 30], [5, 10, 15, 20]],
            ],
            "degree_C",
            "Synthetic coral bleaching hotspot",
        )
        add_packed(
            dataset,
            "CRW_DHW",
            [
                [[0, 0, 0, 0], [0, 0, 10, 20], [0, 10, 20, 30]],
                [[0, 0, 10, 20], [0, 20, 30, 40], [10, 20, 30, 40]],
                [[0, 10, 20, 30], [10, 30, 50, 60], [20, 30, 40, 50]],
            ],
            "degree_C_week",
            "Synthetic degree heating weeks",
        )


if __name__ == "__main__":
    main()
