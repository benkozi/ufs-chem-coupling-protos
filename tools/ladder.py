"""The ladder: every prototype run as one row of a checked-in table (issue #21).

`tools/defaults/ladder.yaml` (`--ladder` / `PROTOS_LADDER` select another) holds two tables. `drivers` gives
each component list its driver template: the weather model's `ufs.configure.atmaero.IN` with the lines of the
components that differ taken out or added. `rungs` gives each run its components, its CATChem processes with
their pathway (CATChem's NUOPC cap, or CCPP with MET as the host), its category defaults and what staging
appends for the prototype. `tools/gen_configs.py --rung`
writes a rung's configuration set and `tools/stage_wm_run.py --rung` stages it. Every model forbids unknown
keys and describes every field.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from enum import StrEnum, unique
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator, model_validator

from tools.manifest import Strict
from tools.settings import get_settings

# The driver's components: the label of ufs.configure -> the <PFX>_model value the driver selects by (UFSDriver
# does the same: `CHM_model: catchem`). ATM is the analytic meteorology provider standing in for the FV3 cap.
COMPONENT_MODELS = {"ATM": "proto_met", "CHM": "catchem", "CECE": "cece"}
# One host runs a rung's processes: CATChem's cap (CHM) or MET through CCPP (issue #30). Processes on both
# pathways in one run are the hybrid this issue would implement; until then it is a usage error that names it.
HYBRID_ISSUE = "benkozi/ufs-chem-coupling-protos#32"
PAIR = re.compile(r"[^/\s]+/[^/\s]+")


class LadderError(Exception):
    """A rung the ladder does not have, named with the ones it has."""


@unique
class Pathway(StrEnum):
    """Where a CATChem process runs."""

    NUOPC = "nuopc"
    CCPP = "ccpp"
    OFF = "off"


def split_pair(pair: str) -> tuple[str, str]:
    """`<category>/<variable>` as its two names."""
    category, _, variable = pair.partition("/")
    return category, variable


class DriverSpec(Strict):
    """The driver template of one component list."""

    name: str | None = Field(
        default=None,
        description="The row's name, which a rung's `driver:` selects. A component list has at most one row "
        "without a name, the one its rungs take by default.",
        min_length=1,
    )
    components: list[str] = Field(
        description="EARTH_component_list in order (ATM, CHM, CECE): the initialize order; ATM precedes CECE.",
        min_length=1,
    )
    template: str = Field(
        description="File name of the template in a configuration set (ufs.configure.<name>.IN).",
        min_length=1,
    )
    run_sequence: list[str] = Field(
        description="Lines of runSeq::, in order; inside the @@[coupling_interval_sec] loop when time_loop is set.",
        min_length=1,
    )
    time_loop: bool = Field(
        default=True,
        description="Whether runSeq:: wraps its lines in the @@[coupling_interval_sec] loop. The weather model's "
        "ATM-only file has none: its one line runs at the driver's own time step.",
    )
    component_attributes: dict[str, list[str]] = Field(
        default_factory=dict,
        description="Per component label, lines of its <LABEL>_attributes:: block after `Verbosity = 0`, as the "
        "weather model's file has them (`Diagnostic = 0` for ATM alone).",
    )

    @model_validator(mode="after")
    def _the_drivers_rules(self) -> DriverSpec:
        labels = self.components
        unknown = [c for c in labels if c not in COMPONENT_MODELS]
        if unknown:
            raise ValueError(
                f"unknown components {unknown}; the driver knows {', '.join(COMPONENT_MODELS)}"
            )
        if len(set(labels)) != len(labels):
            raise ValueError(f"components {labels} name a component more than once")
        # CECE takes its grid from ATM's realized tracer field (CECE_SetHostGeometry); the driver initializes
        # its children in list order, so the host comes first.
        if "CECE" in labels and (
            "ATM" not in labels or labels.index("ATM") > labels.index("CECE")
        ):
            raise ValueError(
                f"components {labels}: list ATM before CECE (CECE's grid comes from ATM's tracer field)"
            )
        for line in self.run_sequence:
            names = (
                [part.strip() for part in line.split("->")]
                if "->" in line
                else [line.split()[0]]
            )
            for name in names:
                if name not in labels:
                    raise ValueError(
                        f"run_sequence line {line!r} names a component outside {labels}"
                    )
        strangers = [c for c in self.component_attributes if c not in labels]
        if strangers:
            raise ValueError(
                f"component_attributes names {', '.join(strangers)}, outside the components {labels}"
            )
        # ATM has the weather model's run phases: beside other components phase1 fills its exports before
        # them and phase2 reads what they produced in the step; alone it runs its default phase, which is
        # both (the weather model's ufs.configure.atm.IN).
        if "ATM" in labels:
            atm_lines = [
                line
                for line in self.run_sequence
                if line.split()[0] == "ATM" and "->" not in line
            ]
            if labels == ["ATM"]:
                if atm_lines != ["ATM"]:
                    raise ValueError(
                        f"run_sequence runs ATM as {atm_lines}; ATM alone runs as one `ATM` line (its default "
                        "phase is phase1 then phase2)"
                    )
            elif atm_lines != ["ATM phase1", "ATM phase2"]:
                raise ValueError(
                    f"run_sequence runs ATM as {atm_lines}; it must name `ATM phase1` and then `ATM phase2`, once each"
                )
        return self


class CeceSelection(Strict):
    """What a rung's cece.yaml takes from the manifest, when not everything."""

    only: list[str] | None = Field(
        default=None,
        description="The <category>/<variable> pairs CECE reads and exports; null for every variable of the manifest.",
    )
    nz: int | None = Field(
        default=None,
        description="driver.grid.nz and the level count of every export; null for the manifest's n_levels.",
        gt=0,
    )

    @field_validator("only")
    @classmethod
    def _pairs(cls, only: list[str] | None) -> list[str] | None:
        for pair in only or []:
            if not PAIR.fullmatch(pair):
                raise ValueError(f"{pair!r} is not a <category>/<variable> pair")
        return only


class Rung(Strict):
    """One prototype run: what its configuration set holds and what staging appends for the prototype."""

    components: list[str] = Field(
        description="EARTH_component_list of the run; the ladder's `drivers` table must have this list.",
        min_length=1,
    )
    driver: str | None = Field(
        default=None,
        description="Name of the `drivers` row the rung runs on; null for the unnamed row of its component list.",
    )
    prototype: str = Field(
        description="The run's name: `prototype:` of the staged driver config (esmApp's summary line, the ESMF "
        "log prefix) and the science config's simulation name.",
        min_length=1,
    )
    category_defaults: Path = Field(
        description="The generator's category parameter set (tools.gen_defaults.GenDefaults), relative to the "
        "repository root; gen_configs --defaults overrides it."
    )
    catchem_base_config: Path | None = Field(
        default=None,
        description="A CATChem science config (the production file) to patch in processes.extemis and the "
        "activate flags, instead of the prototype's reduced config (sea salt and the external emissions only); "
        "relative to the repository root.",
    )
    pathways: dict[str, Pathway] = Field(
        description="Per CATChem process of the science config written, where it runs: nuopc (CATChem's cap, "
        "which needs CHM), ccpp (MET is the host; no CHM) or off. The order of the ccpp processes is the order "
        "of their schemes in the rung's suite. Empty for a rung that runs no CATChem process."
    )
    ccpp_suite: str | None = Field(
        default=None,
        description="Name of the CCPP suite the rung runs (protos/ccpp/suites/suite_<name>.xml, written by "
        "tools/ccpp_suite.py from the rung's ccpp processes and compiled into esmApp); staging writes it as "
        "ccpp_suite:. Required with a process on the ccpp pathway, null otherwise.",
    )
    catchem_diagnostics: bool | None = Field(
        default=None,
        description="diagnostics.output.enabled of the reduced science config; null for the category defaults' value.",
    )
    cece: CeceSelection | None = Field(
        default=None,
        description="A selection of the manifest for cece.yaml; null for every variable on the manifest's levels.",
    )
    hosted_imports: list[str] | Literal["all"] = Field(
        default_factory=list,
        description="CECE exports MET also consumes, as <category>/<variable>, or `all` for every export of "
        "the set's cece.yaml: staging writes them as met_hosted_imports:: and the driver adds the "
        "`CECE -> ATM` connector when the run sequence has none; the conservation checks read MET's totals "
        "of them.",
    )
    fv3_like: bool = Field(
        default=False,
        description="MET treats its coupler fields as UFSATM does: unconnected exports are removed and the "
        "hosted imports must be at phase1's time, so their provider runs before `ATM phase1`. Staging writes "
        "it as met_fv3_like:. A rung with a ccpp_suite has it without asking.",
    )
    checked_in: Path | None = Field(
        default=None,
        description="Directory of the set's reviewable hard copy (configs/wm/<set>), relative to the repository "
        "root; null for a set that lives in the build tree only.",
    )

    @field_validator("pathways", mode="before")
    @classmethod
    def _off_is_quoted(cls, pathways: object) -> object:
        # YAML 1.1 reads a bare `off` (and `on`) as a boolean; say so instead of "input should be 'nuopc' ...".
        if isinstance(pathways, dict):
            for process, value in pathways.items():
                if isinstance(value, bool):
                    raise ValueError(  # noqa: TRY004 (pydantic reports a ValueError, not a TypeError)
                        f"pathway of {process} is the YAML boolean {str(value).lower()}: write 'off' in quotes"
                    )
        return pathways

    @field_validator("hosted_imports")
    @classmethod
    def _pairs(cls, hosted: list[str] | str) -> list[str] | str:
        for pair in [] if isinstance(hosted, str) else hosted:
            if not PAIR.fullmatch(pair):
                raise ValueError(
                    f"hosted import {pair!r} is not a <category>/<variable> pair"
                )
        return hosted

    @model_validator(mode="after")
    def _pathways_fit_the_components(self) -> Rung:
        for process, pathway in self.pathways.items():
            if pathway is Pathway.CCPP and "ATM" not in self.components:
                raise ValueError(
                    f"process {process}: the ccpp pathway needs ATM in components {self.components} (MET is "
                    "the CCPP host)"
                )
            if pathway is Pathway.CCPP and "CHM" in self.components:
                raise ValueError(
                    f"process {process}: the ccpp pathway runs in ATM without CHM in components "
                    f"{self.components}; a run with both hosts is not implemented ({HYBRID_ISSUE})"
                )
            if pathway is Pathway.NUOPC and "CHM" not in self.components:
                raise ValueError(
                    f"process {process}: the nuopc pathway needs CHM in components {self.components}"
                )
        if self.ccpp_processes and self.ccpp_suite is None:
            raise ValueError(
                "ccpp_suite is required with a process on the ccpp pathway (suites are build inputs: the run "
                "names the one compiled for it)"
            )
        if self.ccpp_suite is not None and not self.ccpp_processes:
            raise ValueError(
                f"ccpp_suite {self.ccpp_suite} needs a process on the ccpp pathway"
            )
        if (
            "CHM" not in self.components
            and not self.ccpp_processes
            and self.catchem_base_config is not None
        ):
            raise ValueError(
                f"catchem_base_config needs CHM in components {self.components} or a process on the ccpp pathway"
            )
        if self.catchem_diagnostics is not None and (
            "CHM" not in self.components or self.catchem_base_config is not None
        ):
            raise ValueError(
                "catchem_diagnostics switches the reduced science config's output: it needs CHM in components "
                f"{self.components} and no catchem_base_config (a base config keeps its own)"
            )
        if self.pathways.get("extemis") is Pathway.CCPP:
            # The emission scheme reads the host's list, which MET fills from its hosted imports, and stops by
            # name at a configured field the list lacks.
            if "CECE" not in self.components:
                raise ValueError(
                    f"extemis on the ccpp pathway needs CECE in components {self.components} (the emission "
                    "scheme reads CECE's exports from the host's list)"
                )
            if self.hosted_imports != "all":
                raise ValueError(
                    "extemis on the ccpp pathway needs hosted_imports: all (the emission scheme reads every "
                    "configured field from the host's list, which MET fills from its hosted imports)"
                )
        if self.fv3_like and "ATM" not in self.components:
            raise ValueError(
                f"fv3_like needs ATM in components {self.components} (it is MET's switch)"
            )
        if "CECE" not in self.components:
            if self.hosted_imports:
                raise ValueError(
                    f"hosted_imports need CECE in components {self.components} (they are CECE exports)"
                )
            if self.cece is not None:
                raise ValueError(
                    f"a cece selection needs CECE in components {self.components}"
                )
        return self

    def runs(self, process: str) -> bool:
        """Whether the process is on (pathway nuopc or ccpp); a process the rung does not name is off."""
        return self.pathways.get(process, Pathway.OFF) is not Pathway.OFF

    @property
    def ccpp_processes(self) -> list[str]:
        """The processes MET runs through CCPP, in the rung's order: the scheme order of its suite."""
        return [p for p, pathway in self.pathways.items() if pathway is Pathway.CCPP]

    @property
    def process_pathway(self) -> Pathway:
        """Which host runs the rung's processes: nuopc (CATChem's cap), ccpp (MET), or off when none is on.

        The validator leaves no rung with both.
        """
        on = {
            pathway for pathway in self.pathways.values() if pathway is not Pathway.OFF
        }
        return on.pop() if on else Pathway.OFF

    @property
    def has_science_config(self) -> bool:
        """Whether the rung's set holds CATChem's science config: with the cap, or with a process through CCPP."""
        return "CHM" in self.components or bool(self.ccpp_processes)

    def hosted_among(
        self, exported: Sequence[tuple[str, str]]
    ) -> list[tuple[str, str]]:
        """The hosted imports as (category, variable): the rung's list, or with `all` every exported pair."""
        if isinstance(self.hosted_imports, str):
            return list(exported)
        return [split_pair(pair) for pair in self.hosted_imports]


class Ladder(Strict):
    drivers: list[DriverSpec] = Field(
        description="One driver template per component list.", min_length=1
    )
    rungs: dict[str, Rung] = Field(description="The runs, by name.", min_length=1)

    @model_validator(mode="after")
    def _every_rung_has_a_driver(self) -> Ladder:
        lists = [d.components for d in self.drivers if d.name is None]
        for components in lists:
            if lists.count(components) > 1:
                raise ValueError(
                    f"drivers lists the components {' '.join(components)} more than once without a name; "
                    "name all but one row and let a rung pick it with `driver:`"
                )
        named = {d.name: d for d in self.drivers if d.name is not None}
        for driver_name in named:
            if [d.name for d in self.drivers].count(driver_name) > 1:
                raise ValueError(f"drivers name {driver_name} more than once")
        templates = [d.template for d in self.drivers]
        if len(set(templates)) != len(templates):
            raise ValueError(f"drivers name a template more than once: {templates}")
        for name, rung in self.rungs.items():
            if rung.driver is not None:
                row = named.get(rung.driver)
                if row is None:
                    raise ValueError(
                        f"rung {name}: no driver named {rung.driver} (drivers names "
                        f"{', '.join(named) or 'none'})"
                    )
                if row.components != rung.components:
                    raise ValueError(
                        f"rung {name}: driver {rung.driver} is for the components {' '.join(row.components)}, "
                        f"the rung has {' '.join(rung.components)}"
                    )
            elif rung.components not in lists:
                raise ValueError(
                    f"rung {name}: no driver template for the component list {' '.join(rung.components)} "
                    f"(drivers has {'; '.join(' '.join(c) for c in lists)})"
                )
        # One suite, one scheme list: rungs may share a suite only when they run the same processes in order.
        suites: dict[str, tuple[str, list[str]]] = {}
        for name, rung in self.rungs.items():
            if rung.ccpp_suite is None:
                continue
            first, processes = suites.setdefault(
                rung.ccpp_suite, (name, rung.ccpp_processes)
            )
            if rung.ccpp_processes != processes:
                raise ValueError(
                    f"suite {rung.ccpp_suite}: rung {name} runs {', '.join(rung.ccpp_processes)} and rung "
                    f"{first} runs {', '.join(processes)}; a suite is one list of processes"
                )
        return self

    def rung(self, name: str) -> Rung:
        if name not in self.rungs:
            raise LadderError(
                f"no rung {name!r} in the ladder; it has {', '.join(self.rungs)}"
            )
        return self.rungs[name]

    def driver_for(self, rung: Rung) -> DriverSpec:
        """The rung's driver row: the one it names, else the unnamed row of its component list (the model's
        validator guarantees there is one)."""
        return next(
            d
            for d in self.drivers
            if (d.name == rung.driver and d.name is not None)
            or (
                rung.driver is None
                and d.name is None
                and d.components == rung.components
            )
        )


def set_files(rung: Rung, driver: DriverSpec) -> list[str]:
    """The files of the rung's configuration set, by the settings' names: exactly these, no more and no fewer."""
    settings = get_settings()
    names: list[str] = []
    if "CECE" in rung.components:
        names.append(settings.cece_config_filename)
    if rung.has_science_config:
        names.append(settings.catchem_config_filename)
        if rung.runs("extemis"):
            names.append(settings.catchem_emission_filename)
    # The field mapping is the cap's table of NUOPC fields; a CCPP rung has none (the host's metadata is its table).
    if "CHM" in rung.components:
        names.append(settings.catchem_mapping_filename)
    if "CECE" in rung.components:
        names.append(settings.field_dictionary_fragment_filename)
    names.append(driver.template)
    return names
