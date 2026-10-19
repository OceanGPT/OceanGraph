"""Regenerate the deterministic NetCDF3 fixture used by OG-402 tests."""

from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from scipy.io import netcdf_file


OUTPUT = (
    Path(__file__).parents[2]
    / "src/oceangraph/data/observations/argo_core_profiles_v1.nc"
)
FILL = np.float32(99999.0)
ORIGIN = datetime(1950, 1, 1, tzinfo=timezone.utc)


def juld(year: int, month: int, day: int) -> float:
    return (datetime(year, month, day, 12, tzinfo=timezone.utc) - ORIGIN).total_seconds() / 86400


def chars(rows):
    return np.asarray([[item.encode("ascii") for item in row] for row in rows], dtype="S1")


def add_numeric(dataset, name, dtype, dimensions, values, units=None, fill=False):
    variable = dataset.createVariable(name, dtype, dimensions)
    if units is not None:
        variable.units = units
    if fill:
        variable._FillValue = FILL
    variable[:] = np.asarray(values, dtype=dtype)
    return variable


def add_chars(dataset, name, dimensions, values):
    variable = dataset.createVariable(name, "c", dimensions)
    variable[:] = chars(values) if len(dimensions) == 2 else np.asarray(values, dtype="S1")
    return variable


def main() -> None:
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    with netcdf_file(str(OUTPUT), "w", version=1) as dataset:
        dataset.history = "Synthetic CC0 fixture for OceanGraph OG-402; no real float data."
        dataset.createDimension("N_PROF", 3)
        dataset.createDimension("N_LEVELS", 4)
        dataset.createDimension("N_CHAR", 8)

        add_numeric(dataset, "LATITUDE", "f8", ("N_PROF",), [10.0, 12.0, 40.0], "degree_north")
        add_numeric(dataset, "LONGITUDE", "f8", ("N_PROF",), [170.0, 185.0, 210.0], "degree_east")
        time = add_numeric(
            dataset,
            "JULD",
            "f8",
            ("N_PROF",),
            [juld(2023, 1, 10), juld(2023, 1, 20), juld(2023, 2, 1)],
        )
        time.units = "days since 1950-01-01 00:00:00 UTC"
        add_chars(dataset, "POSITION_QC", ("N_PROF",), [b"1", b"1", b"1"])
        add_chars(dataset, "JULD_QC", ("N_PROF",), [b"1", b"1", b"1"])
        add_chars(dataset, "PLATFORM_NUMBER", ("N_PROF", "N_CHAR"), ["5900001 ", "5900002 ", "5900003 "])
        add_numeric(dataset, "CYCLE_NUMBER", "i4", ("N_PROF",), [7, 8, 9])
        add_chars(dataset, "DATA_MODE", ("N_PROF",), [b"D", b"R", b"D"])

        pressure_raw = [
            [0.0, 50.0, 100.0, 200.0],
            [0.0, 20.0, 75.0, 150.0],
            [0.0, 25.0, 50.0, 100.0],
        ]
        pressure_adjusted = [
            [1.0, 51.0, 101.0, 201.0],
            [FILL, FILL, FILL, FILL],
            [1.0, 26.0, 51.0, 101.0],
        ]
        add_numeric(dataset, "PRES", "f4", ("N_PROF", "N_LEVELS"), pressure_raw, "decibar", True)
        add_chars(dataset, "PRES_QC", ("N_PROF", "N_LEVELS"), ["1111", "1114", "1111"])
        add_numeric(dataset, "PRES_ADJUSTED", "f4", ("N_PROF", "N_LEVELS"), pressure_adjusted, "decibar", True)
        add_chars(dataset, "PRES_ADJUSTED_QC", ("N_PROF", "N_LEVELS"), ["1111", "9999", "1111"])

        temperature_raw = [
            [29.0, 28.0, 26.0, 22.0],
            [28.0, 27.0, 24.0, 20.0],
            [18.0, 17.0, 16.0, 14.0],
        ]
        temperature_adjusted = [
            [29.1, 28.1, 26.1, 22.1],
            [FILL, FILL, FILL, FILL],
            [18.1, 17.1, 16.1, 14.1],
        ]
        add_numeric(dataset, "TEMP", "f4", ("N_PROF", "N_LEVELS"), temperature_raw, "degree_Celsius", True)
        add_chars(dataset, "TEMP_QC", ("N_PROF", "N_LEVELS"), ["1111", "1211", "1111"])
        add_numeric(dataset, "TEMP_ADJUSTED", "f4", ("N_PROF", "N_LEVELS"), temperature_adjusted, "degree_Celsius", True)
        add_chars(dataset, "TEMP_ADJUSTED_QC", ("N_PROF", "N_LEVELS"), ["1141", "9999", "1111"])

        salinity_raw = [
            [34.8, 34.9, 35.0, FILL],
            [34.0, 34.1, FILL, 34.5],
            [35.0, 35.1, 35.2, 35.3],
        ]
        salinity_adjusted = [
            [34.9, 35.0, 35.1, FILL],
            [FILL, FILL, FILL, FILL],
            [35.1, 35.2, 35.3, 35.4],
        ]
        add_numeric(dataset, "PSAL", "f4", ("N_PROF", "N_LEVELS"), salinity_raw, "psu", True)
        add_chars(dataset, "PSAL_QC", ("N_PROF", "N_LEVELS"), ["1111", "1111", "1111"])
        add_numeric(dataset, "PSAL_ADJUSTED", "f4", ("N_PROF", "N_LEVELS"), salinity_adjusted, "psu", True)
        add_chars(dataset, "PSAL_ADJUSTED_QC", ("N_PROF", "N_LEVELS"), ["1119", "9999", "1111"])


if __name__ == "__main__":
    main()
