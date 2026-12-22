"""The CECE configuration the generator emits: the task-4 multi-tile form, every export nz deep.

Stream timing (issue #18) follows each file's own time coordinate: a daily series is named by its date-token
pattern (`.../CEDS.2019.emis.%y4%m2%d2.nc`), which CECE expands from the simulation time and joins with the
neighbouring day's file when a step needs it (ufs-community/CECE#205); its `taxmode` is `limit` when the set
holds a file on each side of the run and `extend` when it does not, so that the first or last day's record is
held as CATChem holds it; a monthly file whose explicit axis does not bracket the run (the 2010 HTAP, 2011 DMS and
2022 FENGSHA climatologies) wraps by year with `taxmode: cycle`, a bracketing one (GMI, Dec 2020 to Jan 2022)
keeps `limit`; a static file is one record (`series`/`extend`); a point table has no stream.

One CECE component has one `driver.grid.nz` (its cap realizes every export with that depth and keeps its config
path in module globals, so there is one instance per executable): `nz` is the manifest's level count, a surface
category's stream variable declares `levels: 1` (CECE gives a variable without `levels` the grid's nz,
`cece_io.cpp`, and then refuses a 2-D record; task 6) and its species layer keeps the default vertical
distribution (`single`, layer 0), so the flux sits in export level 1; the 3-D category declares `levels: nz`
and is exported level for level without a flip. Stream paths are absolute (CECE resolves them against the process directory).
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Literal

import yaml
from pydantic import Field

from tools import gen_defaults as gd
from tools import manifest as mf
from tools.catchem_yaml import rooted, species_key, standard_name
from tools.manifest import Strict

StreamCadence = Literal["series", "daily", "monthly"]
TaxMode = Literal["limit", "extend", "cycle"]


class DriverGrid(Strict):
    nz: int = Field(
        description="Levels of every export (the manifest's n_levels).", gt=0
    )


class Driver(Strict):
    start_time: str = Field(
        description="Run start, YYYY-MM-DDTHH:MM:SS (the manifest clock)."
    )
    end_time: str = Field(
        description="Run end; a shorter end freezes the export after CECE reports completion."
    )
    timestep_seconds: int = Field(description="The coupling step.", gt=0)
    gridspec_file: str | None = Field(
        default=None,
        description="Never set: the parent grid wins on the host-block path.",
    )
    grid: DriverGrid = Field(
        description="The only grid key CECE reads on the parent-grid path."
    )
    amio_worker_threads: int = Field(
        description="AMIO background I/O threads per PET (cece_amio).", gt=0
    )
    amio_staging_buffer_count: int = Field(
        description="AMIO staging buffers per data file per PET (cece_amio).", gt=0
    )
    amio_staging_buffer_capacity_bytes: int = Field(
        description="Nominal bytes per AMIO staging buffer (cece_amio).", gt=0
    )
    amio_prefetch_depth: int = Field(
        description="AMIO records read ahead per stream variable; 0 for none (cece_amio).",
        ge=0,
    )
    amio_staging_max_idle_bytes: int = Field(
        description="Bytes AMIO keeps on released staging buffers per data file; -1 keeps all (cece_amio).",
        ge=-1,
    )


class StreamVariable(Strict):
    file: str = Field(description="Variable name in the inventory file.")
    model: str = Field(description="CECE field name, <category>_<variable>.")
    levels: int = Field(
        description="Declared level count: 1 for a 2-D variable, nz for a 3-D one (CECE refuses any other value above 1, and a missing one means nz).",
        gt=0,
    )


class Stream(Strict):
    name: str = Field(description="Stream name: the category.")
    file: str = Field(
        description="Inventory path (absolute, or as the run directory sees it); a daily series carries its %y4%m2%d2 date tokens, which CECE expands."
    )
    cadence: StreamCadence = Field(
        description="series (hourly and static files), daily (one file per day) or monthly."
    )
    tintalgo: Literal["linear", "nearest"] = Field(
        description="linear blends the two bracketing records; nearest holds one (CATChem's time_interpolation none: with CECE's time_label auto a midnight-stamped daily record is held for its day)."
    )
    taxmode: TaxMode = Field(
        description="limit (fail outside the axis), extend (a single static record, or a daily series without a file on each side of the run) or cycle (a climatology read by year wrap)."
    )
    mapalgo: str = Field(
        description="The manifest's cece_mapalgo (consd, bilinear, passthrough)."
    )
    geometry_reconstruction: Literal["rectilinear_midpoint"] | None = Field(
        default=None,
        description="How CECE builds source cell boundaries when the file has none: rectilinear_midpoint for a conservative stream on a lat-lon file without bounds (CECE refuses conservative regridding from centres alone); left out when the file carries CF bounds or the method samples centres.",
    )
    variables: list[StreamVariable] = Field(
        description="The category's variables.", min_length=1
    )


CONSERVATIVE_MAPALGOS = frozenset({"consd", "consf"})


def source_reconstruction(
    category: mf.Category, mapalgo: str
) -> Literal["rectilinear_midpoint"] | None:
    """The stream's geometry_reconstruction: midpoint boundaries for a conservative read of a file without bounds.

    The analytic CF files carry lon/lat bounds (no layout, or one that writes them), which CECE reads itself.
    A real-layout inventory has centres only, and CECE's conservative methods then need a declared policy.
    """
    if mapalgo not in CONSERVATIVE_MAPALGOS:
        return None
    if category.layout is None or category.layout.write_bounds_and_area:
        return None
    return "rectilinear_midpoint"


class CeceData(Strict):
    streams: list[Stream] = Field(description="One stream per category.", min_length=1)


class SpeciesLayer(Strict):
    field: str = Field(description="The stream variable's model name.")
    operation: str = Field(default="add", description="Layer operation.")


class ExportField(Strict):
    standard_name: str = Field(
        description="NUOPC standard name, <prefix>_<category>_<variable>."
    )
    units: str = Field(description="Units string (the NUOPC Units attribute).")


class Nuopc(Strict):
    export_fields: dict[str, ExportField] = Field(description="Exports by species key.")


class Output(Strict):
    enabled: bool = Field(
        description="NetCDF output; refused on a host block, so false."
    )


class CeceConfig(Strict):
    driver: Driver = Field(description="Clock and nz.")
    species: dict[str, list[SpeciesLayer]] = Field(
        description="One species per stream variable, one add layer each."
    )
    cece_data: CeceData = Field(description="The streams.")
    nuopc: Nuopc = Field(description="The exports.")
    output: Output = Field(description="Output off.")

    def to_yaml(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            yaml.safe_dump(
                self.model_dump(mode="json", exclude_none=True), sort_keys=False
            )
        )


def axis_brackets(axis: mf.ExplicitTimeAxis, clock: mf.Clock) -> bool:
    """Whether the file's own records enclose the run (first record at or before the start, last at or after the end)."""
    stamps = axis.stamps()
    return stamps[0] <= clock.start and stamps[-1] >= clock.end


def stream_timing(
    category: mf.Category, clock: mf.Clock
) -> tuple[StreamCadence, TaxMode]:
    """CATChem cadence and the file's time axis -> CECE stream cadence and axis mode (the table in the module docstring)."""
    cadence = category.cadence
    if cadence == "hourly":
        return "series", "limit"
    if cadence == "daily":
        # CECE joins a day's file with the neighbour a step needs. With no file for the day before the run or
        # the day after it, the step falls outside the one file there is: extend holds the record, limit refuses
        # the step (ufs-community/CECE#205 from 21d469f on; before it a lone one-record file was not checked).
        bracketed = clock.daily_days_before > 0 and clock.daily_days_after > 0
        return "daily", "limit" if bracketed else "extend"
    if cadence == "monthly":
        axis = category.layout.time_axis if category.layout is not None else None
        if axis is not None and not axis_brackets(axis, clock):
            return "monthly", "cycle"
        return "monthly", "limit"
    if cadence == "static":
        return "series", "extend"
    raise ValueError(f"unknown cadence {cadence!r}")


def stream_file(category: mf.Category, data_root: Path | None) -> Path:
    """The file CECE reads for the category: the inventory, or a daily series' date-token pattern as it stands.

    Without a data root the manifest's path is written as it is (the run-directory layout, where the paths are
    already relative to the directory CECE runs in).
    """
    return category.file if data_root is None else rooted(category.file, data_root)


def cece_config(
    manifest: mf.Manifest,
    data_root: Path | None,
    amio: gd.CeceAmio,
    omit: frozenset[tuple[str, str]] = frozenset(),
    time_interpolation: Mapping[str, gd.TimeInterpolation] | None = None,
    nz: int | None = None,
) -> CeceConfig:
    """The CECE YAML for the manifest; `omit` (category, variable) pairs are neither read nor exported.

    `omit` exists for the unconnected-import failure case (gen_configs --cece-omit): CATChem still advertises
    the field, CECE does not provide it. A category with every variable omitted has no stream, nor has a point
    table. `time_interpolation` maps a category to CATChem's linear or none (default linear). `nz` is the
    level count of the driver grid and of every 3-D export (default: the manifest's n_levels); a rung that
    exports surface fields only runs CECE on one level.
    """
    interpolation = time_interpolation or {}
    nz = manifest.clock.n_levels if nz is None else nz
    streams: list[Stream] = []
    species: dict[str, list[SpeciesLayer]] = {}
    exports: dict[str, ExportField] = {}
    for name, category in manifest.categories.items():
        if category.is_point_table:
            continue
        stream_cadence, taxmode = stream_timing(category, manifest.clock)
        variables = [
            StreamVariable(
                file=variable,
                model=species_key(name, variable),
                levels=nz if category.is_3d else 1,
            )
            for variable in category.variables
            if (name, variable) not in omit
        ]
        if not variables:
            continue
        mapalgo = category.cece_mapalgo or "consd"
        streams.append(
            Stream(
                name=name,
                file=str(stream_file(category, data_root)),
                cadence=stream_cadence,
                tintalgo="nearest" if interpolation.get(name) == "none" else "linear",
                taxmode=taxmode,
                mapalgo=mapalgo,
                geometry_reconstruction=source_reconstruction(category, mapalgo),
                variables=variables,
            )
        )
        for variable, spec in category.variables.items():
            if (name, variable) in omit:
                continue
            key = species_key(name, variable)
            species[key] = [SpeciesLayer(field=key)]
            exports[key] = ExportField(
                standard_name=standard_name(name, variable), units=spec.units
            )
    return CeceConfig(
        driver=Driver(
            start_time=manifest.clock.start.strftime("%Y-%m-%dT%H:%M:%S"),
            end_time=manifest.clock.end.strftime("%Y-%m-%dT%H:%M:%S"),
            timestep_seconds=manifest.clock.step_seconds,
            grid=DriverGrid(nz=nz),
            amio_worker_threads=amio.worker_threads,
            amio_staging_buffer_count=amio.staging_buffer_count,
            amio_staging_buffer_capacity_bytes=amio.staging_buffer_capacity_bytes,
            amio_prefetch_depth=amio.prefetch_depth,
            amio_staging_max_idle_bytes=amio.staging_max_idle_bytes,
        ),
        species=species,
        cece_data=CeceData(streams=streams),
        nuopc=Nuopc(export_fields=exports),
        output=Output(enabled=False),
    )
