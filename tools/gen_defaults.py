"""The config generator's parameter set: what the emitted files need that the manifest does not carry.

The checked-in files are `tools/defaults/gen_configs.yaml` and `gen_configs_realistic.yaml` (a rung's
`category_defaults` names one; `--defaults` selects another):
per category the CATChem settings and the emission map (file variable -> species, scale), the sea-salt scheme
and diagnostics of the reduced science config, the unit spellings and CECE's AMIO sizes. What makes a run (its
components, processes, run sequence, hosted imports and name) is the ladder's (tools/ladder.py). Every model
forbids unknown keys and describes every field; a test pins the file's digest, so a change is a change to the
code.
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field, model_validator

from tools.manifest import Strict

ApplyMethod = Literal["add", "replace"]
TimeInterpolation = Literal["linear", "none"]


class EmissionMapVariable(Strict):
    long_name: str = Field(
        description="Descriptive name written to the CATChem emission map."
    )
    scale: list[float] = Field(
        description="Scale factor per mapped species (the emission map's `scale`), same length as `map`."
    )
    map: list[str] = Field(
        description="CATChem species, or MET_* met-state targets, the file variable feeds; empty when it is not applied."
    )

    @model_validator(mode="after")
    def _lengths_agree(self) -> EmissionMapVariable:
        if len(self.scale) != len(self.map):
            raise ValueError("scale and map must have the same length")
        return self


class CategoryDefaults(Strict):
    apply_method: ApplyMethod = Field(
        description="CATChem apply_method: add accumulates an emission flux, replace overwrites a concentration or met input."
    )
    vertical_dist: str = Field(
        default="none",
        description="CATChem vertical_dist of the category (none, P100, P500, Ppbl, aviation, ...).",
    )
    plume_rise: str | None = Field(
        default=None,
        description="CATChem plume_rise scheme of the category, or null for none.",
    )
    diurnal_bb: bool = Field(
        default=False,
        description="CATChem diurnal_bb: scale the category's daily-mean flux by the biomass-burning local-time cycle "
        "(the production config sets it on fire); CATChem applies it after the import, so CECE delivers the daily mean.",
    )
    use_oc_fbb: bool = Field(
        default=False,
        description="CATChem use_oc_fbb: apply the humidity-dependent biomass-burning factor to organic and brown "
        "carbon (the production config sets it on fire).",
    )
    diagnostics: bool = Field(
        default=False, description="CATChem per-category diagnostics switch."
    )
    scale_factor: float = Field(
        default=1.0,
        description="CATChem scale_factor of the category (the production config scales fire by 0.7778).",
    )
    time_interpolation: TimeInterpolation = Field(
        default="linear",
        description="CATChem's time_interpolation of the category on its file path, which CECE must reproduce on the import path: linear blends the two bracketing records (CECE tintalgo linear), none holds the record of the current period (tintalgo nearest; a CEDS day, a GMI month).",
    )
    inactive: bool = Field(
        default=False,
        description="Write the category to processes/extemis with activate: false and no map entry or import (the volcanic point table: CECE has no point path); the manifest category must have no variables.",
    )
    variables: dict[str, EmissionMapVariable] = Field(
        description="Emission map entries by file variable name (the manifest's variable names)."
    )

    @model_validator(mode="after")
    def _inactive_has_no_variables(self) -> CategoryDefaults:
        if self.inactive and self.variables:
            raise ValueError("an inactive category has no emission map variables")
        return self


class DiagnosticsDefaults(Strict):
    enabled: bool = Field(
        description="Whether the cap writes its NetCDF diagnostics (aqmio)."
    )
    directory: str = Field(
        description="Output directory of the diagnostics, relative to the run directory."
    )
    prefix: str = Field(description="File name prefix of the diagnostics.")
    frequency: int = Field(description="Diagnostics write interval in seconds.", gt=0)
    format: str = Field(description="Diagnostics format: netcdf or latlon.")
    diag_list: list[str] = Field(description="Species written to the diagnostics.")


class CeceAmio(Strict):
    worker_threads: int = Field(
        description="driver.amio_worker_threads: AMIO background I/O threads per PET.",
        gt=0,
    )
    staging_buffer_count: int = Field(
        description="driver.amio_staging_buffer_count: staging buffers per data file per PET.",
        gt=0,
    )
    staging_buffer_capacity_bytes: int = Field(
        description=(
            "driver.amio_staging_buffer_capacity_bytes: nominal bytes per staging buffer; a record larger "
            "than this still gets a buffer of its own size."
        ),
        gt=0,
    )
    prefetch_depth: int = Field(
        description=(
            "driver.amio_prefetch_depth: records AMIO keeps read ahead per stream variable. 0 reads a record "
            "when it is needed and holds none between reads."
        ),
        ge=0,
    )
    staging_max_idle_bytes: int = Field(
        description=(
            "driver.amio_staging_max_idle_bytes: bytes of storage AMIO keeps on released staging buffers, per "
            "data file. 0 frees a buffer when its read is done; -1 keeps all (CECE's default)."
        ),
        ge=-1,
    )


class GenDefaults(Strict):
    seasalt_scheme: str = Field(description="Sea-salt scheme of the science config.")
    diagnostics: DiagnosticsDefaults = Field(
        description="The science config's diagnostics.output block."
    )
    catchem_units: dict[str, str] = Field(
        description=(
            "Manifest (CF) unit string -> the spelling CATChem's emission map needs: catchem_emis_apply converts "
            "only its own spellings (kg/m2/s, mol/mol, molec/cm3, nmol/l) and applies anything else as zero."
        )
    )
    cece_amio: CeceAmio = Field(
        description=(
            "CECE's AMIO staging-pool sizes, written into cece.yaml's driver block. CECE's defaults (8 "
            "buffers of 32 MiB, prefetch 2, one pool per data file) fill about 2.1 GB per PET at C48; the "
            "look-ahead records and the storage kept on released buffers are what stays after the reads."
        )
    )
    categories: dict[str, CategoryDefaults] = Field(
        description="Per-category CATChem settings and emission map, by manifest category name."
    )
