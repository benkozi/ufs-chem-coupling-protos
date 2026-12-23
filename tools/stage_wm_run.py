"""Stage a run directory for one rung's configuration set, the way a weather-model regression test would.

    uv run python -m tools.stage_wm_run --rung catchem_cece_control --set configs/wm/catchem_cece_control \\
        --out <run directory> --manifest data/C48_realistic/manifest.yaml

The rung (tools/defaults/ladder.yaml) says which files the set holds. They are copied unmodified; CATChem's
species file is copied from the submodule when the rung has CHM; the data directories the set's `cece.yaml`
names (`ExtData`, `inventories`) are linked from the manifest's directory; the field dictionary is the
prototype's base dictionary with the set's fragment appended (as the weather model appends it to fd_ufs.yaml);
and the driver configuration is the set's template with its `@[...]` placeholders filled, followed by a
delimited block of the keys only the prototype driver reads: the run's name, the manifest, the grid source,
the decomposition, the CCPP suite of a rung whose processes MET runs (`ccpp_suite:`), and the table of CECE
exports MET hosts (`met_hosted_imports::`, from the rung). The path
keys of the generated configurations are left out: the driver defaults to the run-directory names.
`--fault` stages one of the driver-configuration failure cases. `--verify` compares a staged (and possibly
run) directory with the set again and names every difference. Exit status 0 on success, 1 for a missing input
or a difference (logged), 2 for a usage error.
"""

from __future__ import annotations

import argparse
import re
import shutil
import sys
from collections.abc import Sequence
from enum import StrEnum, unique
from pathlib import Path
from typing import get_args

import pydantic
import yaml
from pydantic import Field, model_validator

from tools import catchem_yaml as cy
from tools import cece_yaml as cz
from tools import driver_config as dc
from tools import ladder as ld
from tools import log
from tools import manifest as mf
from tools.manifest import Strict
from tools.settings import LogLevel, get_settings

logger = log.get_logger("stage_wm_run")

DELIMITER = "# ---- prototype-only keys (tools/stage_wm_run.py); everything above is the filled weather-model template ----\n"
PLACEHOLDER = re.compile(r"@\[([A-Za-z0-9_]+)\]")
# The data directory a weather-model run directory has; --extdata names its target.
EXTDATA = "ExtData"
REPO_ROOT = Path(__file__).resolve().parents[1]


def repo_path(path: Path) -> Path:
    """A settings path: relative ones are relative to the repository root, whatever the working directory."""
    return path if path.is_absolute() else (REPO_ROOT / path).resolve()


class StageError(Exception):
    """An input the staging refuses, named."""


class UsageError(Exception):
    """A request the staging cannot honour (exit 2)."""


@unique
class GridSource(StrEnum):
    """Where the driver takes the cubed-sphere grid from."""

    MOSAIC = "mosaic"
    ANALYTIC = "analytic"


@unique
class Fault(StrEnum):
    """A driver-configuration mistake staged on purpose, for the failure cases."""

    COMPONENT_ORDER = "component_order"
    PHASE_ORDER = "phase_order"
    UNKNOWN_SUITE = "unknown_suite"
    RUN_HOURS = "run_hours"
    LATE_PROVIDER = "late_provider"
    UNHOSTED_IMPORT = "unhosted_import"


class StageRequest(Strict):
    rung: ld.Rung = Field(
        description="The rung: the set's files, the hosted imports, the run's name."
    )
    driver: ld.DriverSpec = Field(
        description="The driver template of the rung's component list."
    )
    config_set: Path = Field(
        description="The rung's configuration set (configs/wm/<set> or a generated directory): the YAML files "
        "and the driver template."
    )
    out: Path = Field(description="The run directory to stage.")
    manifest: Path = Field(
        description="The mock-data manifest the prototype driver reads (clock, fix files, analytic meteorology); "
        "its directory holds the data directories the set's paths start with."
    )
    extdata: Path | None = Field(
        default=None,
        description="Target of the run directory's ExtData link; null for <manifest directory>/ExtData.",
    )
    pets: int = Field(description="PET count; every component runs on all PETs.", gt=0)
    regdecomp: tuple[int, int] | None = Field(
        default=None,
        description="Per-tile decomposition nx ny (regdecomp_per_tile:), product = pets / tiles; null for the "
        "driver's default, 1 x pets/tiles.",
    )
    grid_source: GridSource = Field(
        default=GridSource.MOSAIC,
        description="mosaic (the fix files) or analytic (the file-free debug grid).",
    )
    hours: int | None = Field(
        default=None,
        ge=1,
        description="Run length in hours (run_hours:), at most the manifest's clock; null for the whole clock.",
    )
    ccpp_block_size: int | None = Field(
        default=None,
        ge=1,
        description="Columns per call of the CCPP run phase (ccpp_block_size:): MET runs each group of the suite "
        "once per block of at most this many of a PET's columns. Null for the fork's host's way, one call over "
        "all of them. Only for a rung with a ccpp_suite.",
    )
    fault: Fault | None = Field(
        default=None,
        description="A driver-configuration mistake to stage: the component list with CECE before ATM, or "
        "ATM's two run phases swapped.",
    )
    prototype: str = Field(
        description="The run's name (summary line, pass expression).", min_length=1
    )
    data_root: Path = Field(
        description="Directory the manifest's relative paths are relative to."
    )

    @model_validator(mode="after")
    def _one_de_per_pet_on_every_tile(self) -> StageRequest:
        tiles = get_settings().n_tiles
        if self.pets % tiles:
            raise ValueError(
                f"PET count {self.pets} must be a multiple of {tiles} (one DE per PET on {tiles} tiles)"
            )
        if (
            self.regdecomp is not None
            and self.regdecomp[0] * self.regdecomp[1] != self.pets // tiles
        ):
            raise ValueError(
                f"regdecomp {self.regdecomp[0]} x {self.regdecomp[1]} must equal the PET count per tile "
                f"{self.pets // tiles}"
            )
        if self.ccpp_block_size is not None and self.rung.ccpp_suite is None:
            raise ValueError("--ccpp-block-size needs a rung with a ccpp_suite")
        needs = {Fault.COMPONENT_ORDER: "CECE", Fault.PHASE_ORDER: "ATM"}
        if self.fault is Fault.UNKNOWN_SUITE:
            if self.rung.ccpp_suite is None:
                raise ValueError(f"fault {self.fault} needs a rung with a ccpp_suite")
        elif self.fault is Fault.RUN_HOURS:
            if self.hours is not None:
                raise ValueError(
                    f"fault {self.fault} sets the run length; it does not take --hours"
                )
        elif self.fault is Fault.LATE_PROVIDER:
            if self.driver.run_sequence[0] != "CECE":
                raise ValueError(
                    f"fault {self.fault} needs a run sequence that starts with CECE, not "
                    f"{self.driver.run_sequence}"
                )
        elif self.fault is Fault.UNHOSTED_IMPORT:
            if self.rung.pathways.get("extemis") is not ld.Pathway.CCPP:
                raise ValueError(
                    f"fault {self.fault} needs a rung with extemis on the ccpp pathway (the emission scheme's "
                    "list is MET's hosted imports)"
                )
        elif self.fault is not None and needs[self.fault] not in self.rung.components:
            raise ValueError(
                f"fault {self.fault} needs {needs[self.fault]} in components {self.rung.components}"
            )
        return self

    @property
    def set_files(self) -> list[str]:
        """The set's YAML files: the rung's list without the driver template."""
        return [
            name
            for name in ld.set_files(self.rung, self.driver)
            if name != self.driver.template
        ]

    def has(self, name: str) -> bool:
        return name in self.set_files

    @property
    def copies(self) -> dict[str, Path]:
        """What the run directory holds as unmodified copies, by name: the set's files and the species file."""
        sources = {name: self.config_set / name for name in self.set_files}
        if self.rung.has_science_config:
            species = repo_path(get_settings().catchem_species_file)
            sources[species.name] = species
        return sources

    @property
    def data_paths(self) -> list[Path]:
        """The data files the set's configurations name: cece.yaml's streams and the science config's source files.

        CATChem's own readers open a category's `source_file` in the file-path run (gen_configs
        --catchem-source-files), with or without CECE in the run.
        """
        settings = get_settings()
        paths: list[Path] = []
        if self.has(settings.cece_config_filename):
            paths += [Path(s.file) for s in cece_config(self).cece_data.streams]
        if self.has(settings.catchem_config_filename):
            config = self.config_set / settings.catchem_config_filename
            paths += catchem_source_files(config)
            paths += catchem_mie_files(config)
        return paths

    @property
    def mie_files(self) -> list[Path]:
        """The optics tables the set's science config reads, where staging finds them (through the links)."""
        settings = get_settings()
        if not self.has(settings.catchem_config_filename):
            return []
        links = self.links
        return [
            links[table.parts[0]] / Path(*table.parts[1:])
            for table in catchem_mie_files(
                self.config_set / settings.catchem_config_filename
            )
            if table.parts[0] in links
        ]

    @property
    def links(self) -> dict[str, Path]:
        """The data directories the set reads from, by the name the run directory links them under.

        A data path is relative to the run directory (`ExtData/...`, `inventories/...`); its first component
        is linked from the manifest's directory, the layout make_mock_data writes. ExtData can be given another
        target. A set that names no file gets no link.
        """
        names: list[str] = []
        for path in self.data_paths:
            if not path.is_absolute() and len(path.parts) > 1:
                names.append(path.parts[0])
        return {
            name: self.extdata
            if name == EXTDATA and self.extdata is not None
            else self.manifest.resolve().parent / name
            for name in dict.fromkeys(names)
        }


def cece_config(request: StageRequest) -> cz.CeceConfig:
    """The set's cece.yaml."""
    path = request.config_set / get_settings().cece_config_filename
    try:
        return cz.CeceConfig.from_yaml(path)
    except pydantic.ValidationError as exc:
        raise StageError(f"{path} is not a CECE configuration: {exc}") from exc


def catchem_source_files(path: Path) -> list[Path]:
    """The `source_file` of every category of an active `processes.extemis` in a CATChem science config.

    Read as plain YAML: a rung's science config can be CATChem's production file, which has more keys than
    the reduced model of tools/catchem_yaml.py.
    """
    document: object = yaml.safe_load(path.read_text())
    processes = document.get("processes") if isinstance(document, dict) else None
    extemis = processes.get("extemis") if isinstance(processes, dict) else None
    if not isinstance(extemis, dict) or not extemis.get("activate"):
        return []
    return [
        Path(str(category["source_file"]))
        for category in extemis.values()
        if isinstance(category, dict) and category.get("source_file")
    ]


def staged_path(request: StageRequest, file: Path) -> Path:
    """Where the run reads a manifest file: under the --extdata directory when the ExtData link points there.

    The manifest names the file under its own directory's ExtData; the run opens it through the run
    directory's link, so with another target that is the file to look at.
    """
    path = cy.rooted(file, request.data_root)
    if request.extdata is None:
        return path
    own = request.manifest.resolve().parent / EXTDATA
    if not path.is_relative_to(own):
        return path
    return request.extdata.resolve() / path.relative_to(own)


def read_manifest(request: StageRequest) -> mf.Manifest:
    try:
        return mf.Manifest.from_yaml(request.manifest)
    except pydantic.ValidationError as exc:
        raise StageError(f"manifest {request.manifest}: {exc}") from exc


def placeholder_values(pets: int, step_seconds: int) -> dict[str, str]:
    """What the weather model's regression-test scripts would put into the template's placeholders, for this prototype."""
    values = {
        "esmf_logkind": "ESMF_LOGKIND_MULTI",
        "ESMF_THREADING": "false",
        "coupling_interval_sec": str(step_seconds),
    }
    for label, model in ld.COMPONENT_MODELS.items():
        stem = label.lower()
        values[f"{stem}_model"] = model
        values[f"{stem}_petlist_bounds"] = f"0 {pets - 1}"
        values[f"{stem}_omp_num_threads"] = "1"
    return values


def fill_template(template: str, values: dict[str, str]) -> str:
    unknown = sorted(set(PLACEHOLDER.findall(template)) - set(values))
    if unknown:
        raise StageError(
            "unknown placeholder(s) "
            + ", ".join(f"@[{name}]" for name in unknown)
            + " in the driver template"
        )
    return PLACEHOLDER.sub(lambda match: values[match.group(1)], template)


def filled_template(request: StageRequest) -> str:
    template = request.config_set / request.driver.template
    step = read_manifest(request).clock.step_seconds
    return fill_template(template.read_text(), placeholder_values(request.pets, step))


def with_fault(text: str, request: StageRequest) -> str:
    """The filled template with the request's fault applied; unchanged without one."""
    lines = text.splitlines(keepends=True)
    if request.fault is Fault.COMPONENT_ORDER:
        # CECE takes its grid from ATM's realized field: listed first, it initializes before its host.
        components = request.driver.components
        at = lines.index(f"EARTH_component_list: {' '.join(components)}\n")
        swapped = ["CECE", *[c for c in components if c != "CECE"]]
        lines[at] = f"EARTH_component_list: {' '.join(swapped)}\n"
    elif request.fault is Fault.PHASE_ORDER:
        # phase2 reads what the step produced: run first, it reads before phase1 filled the exports.
        first, second = (
            lines.index(f"    ATM {phase}\n") for phase in ("phase1", "phase2")
        )
        lines[first], lines[second] = lines[second], lines[first]
    elif request.fault is Fault.LATE_PROVIDER:
        # phase1 checks its imports' time: run before their provider, it finds the previous step's.
        lines.insert(
            lines.index("    CECE\n"), lines.pop(lines.index("    ATM phase1\n"))
        )
    return "".join(lines)


def hosted_rows(request: StageRequest) -> list[dc.HostedImportRow]:
    """The met_hosted_imports:: rows of the rung's hosted imports: each a manifest variable the set's CECE exports."""
    if not request.rung.hosted_imports:
        return []
    manifest = read_manifest(request)
    exports = {
        field.standard_name
        for field in cece_config(request).nuopc.export_fields.values()
    }
    # `hosted_imports: all` is every manifest variable the set's CECE exports, in the manifest's order
    exported = [
        (name, variable)
        for name, category in manifest.categories.items()
        for variable in category.variables
        if cy.standard_name(name, variable) in exports
    ]
    pairs = request.rung.hosted_among(exported)
    rows: list[dc.HostedImportRow] = []
    for name, variable in pairs:
        category = manifest.categories.get(name)
        if category is None or variable not in category.variables:
            raise StageError(
                f"hosted import {name}/{variable} is not a variable of the manifest {request.manifest}"
            )
        standard_name = cy.standard_name(name, variable)
        if standard_name not in exports:
            raise StageError(
                f"hosted import {name}/{variable}: {standard_name} is not an export of the set's "
                f"{get_settings().cece_config_filename}"
            )
        rows.append(
            dc.HostedImportRow(
                standard_name=standard_name,
                category=name,
                variable=variable,
                file=staged_path(request, category.file),
            )
        )
    if request.fault is Fault.UNHOSTED_IMPORT:
        # The emission list's failure case: MET does not host the first export, so the list the CCPP emission
        # scheme is given lacks a field its configuration applies.
        return rows[1:]
    return rows


def catchem_mie_files(path: Path) -> list[Path]:
    """The optics tables an active `processes.settling` of a CATChem science config reads.

    GOCART's settling with `simple_scheme` takes the wet particle sizes from every table of the config's
    `mie:` section, and CATChem does not initialize without them. Read as plain YAML, like the source files.
    """
    document: object = yaml.safe_load(path.read_text())
    if not isinstance(document, dict):
        return []
    processes = document.get("processes")
    settling = processes.get("settling") if isinstance(processes, dict) else None
    mie = document.get("mie")
    if (
        not isinstance(settling, dict)
        or not settling.get("activate")
        or not isinstance(mie, dict)
    ):
        return []
    gocart = settling.get("gocart")
    files = mie.get("files")
    if (
        not isinstance(gocart, dict)
        or not gocart.get("simple_scheme")
        or not isinstance(files, dict)
    ):
        return []
    directory = Path(str(mie.get("directory", ".")))
    return [directory / str(name) for name in files.values()]


def reads(request: StageRequest, file: Path) -> bool:
    """Whether the set names the manifest file: by its absolute path, or relative to the manifest's directory.

    The second is the run directory's own path (`ExtData/...`), the one the generator writes.
    """
    path = cy.rooted(file, request.data_root)
    own = request.manifest.resolve().parent
    names = {path}
    if path.is_relative_to(own):
        names.add(path.relative_to(own))
    return any(name in names for name in request.data_paths)


def require_daily_files(request: StageRequest) -> None:
    """Every file a daily date-token pattern the set reads stands for in this run exists.

    CECE expands the pattern at run time. A daily series of the manifest that the set does not name (a rung
    with a `cece.only` selection) is not this run's.
    """
    manifest = read_manifest(request)
    for template, categories in manifest.categories_by_file().items():
        first = manifest.categories[categories[0]]
        if first.cadence != "daily" or first.is_point_table:
            continue
        if not reads(request, template):
            continue
        for file in first.files_for(manifest.clock):
            path = staged_path(request, file)
            if not path.is_file():
                raise StageError(
                    f"daily file {path} does not exist (pattern {template}, categories {', '.join(categories)})"
                )


def prototype_block(request: StageRequest) -> str:
    """The keys only the prototype driver reads, after the delimiter line."""
    settings = get_settings()
    keys: list[tuple[str, object]] = [
        ("prototype", request.prototype),
        ("manifest", request.manifest.resolve()),
        ("data_root", request.data_root.resolve()),
        ("field_dictionary", settings.field_dictionary_filename),
        ("grid_source", request.grid_source.value),
    ]
    if request.fault is Fault.RUN_HOURS:
        # one hour more than the data has: the driver refuses it
        keys.append(("run_hours", read_manifest(request).clock.duration_hours + 1))
    elif request.hours is not None:
        keys.append(("run_hours", request.hours))
    if request.regdecomp is not None:
        keys.append(
            ("regdecomp_per_tile", f"{request.regdecomp[0]} {request.regdecomp[1]}")
        )
    if not request.has(settings.catchem_mapping_filename):
        # MET builds its export list from CATChem's field mapping in every run; a set without CHM has none.
        keys.append(
            (
                "catchem_field_mapping_file",
                repo_path(settings.catchem_field_mapping),
            )
        )
    if request.rung.ccpp_suite is not None:
        # MET is the CCPP host of this run: the suite it dispatches to, one of those compiled into esmApp.
        # (the unknown_suite fault names one that no build holds)
        unknown = "_unknown" if request.fault is Fault.UNKNOWN_SUITE else ""
        keys.append(("ccpp_suite", request.rung.ccpp_suite + unknown))
        if request.ccpp_block_size is not None:
            keys.append(("ccpp_block_size", request.ccpp_block_size))
    if request.rung.fv3_like:
        # MET removes its unconnected exports and checks the hosted imports' time at phase1, as UFSATM does.
        keys.append(("met_fv3_like", "true"))
    block = DELIMITER + "".join(f"{key}: {value}\n" for key, value in keys)
    rows = hosted_rows(request)
    if rows:
        # The driver adds the `CECE -> ATM` connector that feeds these when the sequence has none (the
        # templates with the weather model's sequence); a sequence that runs CECE first has its own.
        block += (
            "met_hosted_imports::\n"
            + "".join(f"  {row.render()}\n" for row in rows)
            + "::\n"
        )
    return block


def merged_dictionary(base: Path, fragment: Path | None) -> dc.FieldDictionaryFile:
    """The base dictionary with the fragment's entries appended (a base entry of the same name gives way)."""
    dictionary = dc.load_field_dictionary(base)
    if fragment is None:
        return dictionary
    added = dc.FieldDictionaryFragment.model_validate(
        yaml.safe_load(fragment.read_text())["field_dictionary"]
    ).entries
    names = {entry.standard_name for entry in added}
    kept = [
        entry
        for entry in dictionary.field_dictionary.entries
        if entry.standard_name not in names
    ]
    return dc.FieldDictionaryFile(
        field_dictionary=dictionary.field_dictionary.model_copy(
            update={"entries": kept + added}
        )
    )


def staged_dictionary(request: StageRequest) -> tuple[dc.FieldDictionaryFile, str]:
    """The run directory's field dictionary, and what it is made of (for a message)."""
    settings = get_settings()
    fragment = settings.field_dictionary_fragment_filename
    has_fragment = request.has(fragment)
    dictionary = merged_dictionary(
        repo_path(settings.base_field_dictionary),
        request.config_set / fragment if has_fragment else None,
    )
    made_of = "the base dictionary" + (
        f" with the set's {fragment}" if has_fragment else ""
    )
    return dictionary, made_of


def _check_inputs(request: StageRequest) -> None:
    for name in [*request.set_files, request.driver.template]:
        if not (request.config_set / name).is_file():
            raise StageError(f"{name} is not in the set {request.config_set}")
    for name, target in request.links.items():
        if not target.is_dir():
            raise StageError(f"{name} directory {target} does not exist")
    if request.hours is not None:
        clock = read_manifest(request).clock
        if request.hours > clock.duration_hours:
            raise StageError(
                f"--hours {request.hours} is longer than the manifest's clock ({clock.duration_hours} hours)"
            )
    for table in request.mie_files:
        if not table.is_file():
            raise StageError(
                f"optics table {table} does not exist (processes.settling reads the tables of the science "
                "config's mie section; make_mock_data --profile realistic writes them)"
            )
    if request.data_paths:
        require_daily_files(request)


def _clear(out: Path) -> None:
    """An empty run directory; only an empty directory or one this tool staged is replaced."""
    marker = out / get_settings().wm_run_marker_filename
    if out.exists():
        if any(out.iterdir()) and not marker.exists():
            raise StageError(
                f"{out} is not empty and was not staged by this tool (no {marker.name}); remove it yourself"
            )
        shutil.rmtree(out)
    out.mkdir(parents=True)
    marker.write_text("staged by tools/stage_wm_run.py\n")


def stage(request: StageRequest) -> list[Path]:
    """Write the run directory; returns what it holds."""
    settings = get_settings()
    _check_inputs(request)
    configure = with_fault(filled_template(request), request) + prototype_block(request)
    out = request.out
    _clear(out)
    written: list[Path] = []
    for name, source in request.copies.items():
        written.append(Path(shutil.copyfile(source, out / name)))
    for name, target in request.links.items():
        (out / name).symlink_to(target.resolve(), target_is_directory=True)
        written.append(out / name)
    dictionary = out / settings.field_dictionary_filename
    staged_dictionary(request)[0].to_yaml(dictionary)
    written.append(dictionary)
    driver = out / settings.wm_run_configure_filename
    driver.write_text(configure)
    written.append(driver)
    return written


def differences(request: StageRequest) -> list[str]:
    """Every way the run directory differs from the set it was staged from (empty: it is the set, unmodified)."""
    settings = get_settings()
    out = request.out
    found: list[str] = []
    for name, source in request.copies.items():
        if not (out / name).is_file():
            found.append(f"{name} is missing from the run directory")
        elif (out / name).read_bytes() != source.read_bytes():
            found.append(f"{name} differs from the set's copy")
    driver = out / settings.wm_run_configure_filename
    if not driver.is_file():
        found.append(f"{driver.name} is missing from the run directory")
    elif not driver.read_text().startswith(filled_template(request) + DELIMITER):
        found.append(
            f"{driver.name} does not start with the filled {request.driver.template}"
        )
    dictionary = out / settings.field_dictionary_filename
    expected, made_of = staged_dictionary(request)
    if not dictionary.is_file():
        found.append(f"{dictionary.name} is missing from the run directory")
    elif dictionary.read_text() != expected.to_text():
        found.append(f"{dictionary.name} differs from {made_of}")
    for name, target in request.links.items():
        link = out / name
        if not link.is_symlink() or link.resolve() != target.resolve():
            found.append(f"{name} is not a link to {target}")
    return found


def build_parser() -> argparse.ArgumentParser:
    settings = get_settings()
    parser = argparse.ArgumentParser(
        prog="stage_wm_run", description=__doc__.split("\n\n")[0]
    )
    parser.add_argument(
        "--rung",
        required=True,
        help=f"the rung the set was generated for, a key of `rungs:` in the ladder file ({settings.ladder_file})",
    )
    parser.add_argument(
        "--ladder",
        type=Path,
        default=None,
        help=f"the ladder file (default: {settings.ladder_file}, or $PROTOS_LADDER)",
    )
    parser.add_argument(
        "--set",
        dest="config_set",
        required=True,
        type=Path,
        help="the rung's configuration set, e.g. build/gen/C48 or configs/wm/catchem_cece_control",
    )
    parser.add_argument(
        "--out", required=True, type=Path, help="the run directory to stage"
    )
    parser.add_argument(
        "--manifest",
        required=True,
        type=Path,
        help="the mock-data manifest, e.g. data/C48/manifest.yaml; the data directories are linked from its directory",
    )
    parser.add_argument(
        "--extdata",
        type=Path,
        default=None,
        help=f"another target for the {EXTDATA} link (default: <manifest directory>/{EXTDATA})",
    )
    parser.add_argument(
        "--pets",
        type=int,
        default=settings.n_tiles,
        help=f"PET count, a multiple of {settings.n_tiles} (default {settings.n_tiles}, one per tile)",
    )
    parser.add_argument(
        "--hours",
        type=int,
        default=None,
        help="run length in hours, at most the manifest's clock (default: the whole clock); written as run_hours:",
    )
    parser.add_argument(
        "--ccpp-block-size",
        type=int,
        default=None,
        help="columns per call of the CCPP run phase, for a rung with a ccpp_suite (default: one call over all "
        "of a PET's columns, as the fork's host makes); written as ccpp_block_size:",
    )
    parser.add_argument(
        "--regdecomp",
        nargs=2,
        type=int,
        metavar=("NX", "NY"),
        default=None,
        help="per-tile decomposition, product = pets / tiles (default: 1 x pets/tiles)",
    )
    parser.add_argument(
        "--grid-source",
        choices=[source.value for source in GridSource],
        default=GridSource.MOSAIC.value,
        help="mosaic: the fix files (default); analytic: the file-free debug grid",
    )
    parser.add_argument(
        "--fault",
        choices=[fault.value for fault in Fault],
        default=None,
        help="stage a failure case: component_order lists CECE before ATM, phase_order swaps ATM's two run "
        "phases, unknown_suite names a CCPP suite no build holds, run_hours asks for an hour more than the "
        "manifest's clock, late_provider runs ATM phase1 before the CECE that feeds it; such a directory is not "
        "the set and is not verified",
    )
    parser.add_argument(
        "--prototype",
        default=None,
        help="the run's name (default: the rung's `prototype`)",
    )
    parser.add_argument(
        "--data-root",
        type=Path,
        default=None,
        help="directory the manifest's relative paths are relative to (default: the working directory)",
    )
    parser.add_argument(
        "--verify",
        action="store_true",
        help="compare the run directory with the set instead of staging it",
    )
    parser.add_argument(
        "--log-level",
        default=None,
        choices=get_args(LogLevel),
        help=f"log level (default: $PROTOS_LOG_LEVEL or {settings.log_level})",
    )
    return parser


def build_request(args: argparse.Namespace) -> StageRequest:
    """The request of a command line; an unknown rung, a faulty ladder or a broken PET rule is a usage error."""
    if args.verify and args.fault is not None:
        raise UsageError(
            f"--verify does not take --fault: a directory staged with {args.fault} is not the set"
        )
    try:
        ladder = ld.Ladder.from_yaml(
            repo_path(args.ladder or get_settings().ladder_file)
        )
        rung = ladder.rung(args.rung)
        return StageRequest(
            rung=rung,
            driver=ladder.driver_for(rung),
            config_set=args.config_set,
            out=args.out,
            manifest=args.manifest,
            extdata=args.extdata,
            pets=args.pets,
            regdecomp=None
            if args.regdecomp is None
            else (args.regdecomp[0], args.regdecomp[1]),
            grid_source=GridSource(args.grid_source),
            hours=args.hours,
            ccpp_block_size=args.ccpp_block_size,
            fault=None if args.fault is None else Fault(args.fault),
            prototype=args.prototype or rung.prototype,
            data_root=(args.data_root or Path.cwd()).resolve(),
        )
    except (pydantic.ValidationError, ld.LadderError, OSError) as exc:
        raise UsageError(str(exc)) from exc


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    log.configure(args.log_level)
    try:
        request = build_request(args)
    except UsageError as exc:
        logger.error("%s", exc)
        return 2
    try:
        if args.verify:
            found = differences(request)
            for difference in found:
                logger.error("%s: %s", request.out, difference)
            if not found:
                logger.info("%s is the set, unmodified", request.out)
            return 1 if found else 0
        written = stage(request)
    except (StageError, OSError) as exc:
        logger.error("%s", exc)
        logger.debug("traceback", exc_info=True)
        return 1
    logger.info("staged %d entries under %s", len(written), request.out)
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
