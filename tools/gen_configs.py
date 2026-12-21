"""Generate the configuration set of one rung of the ladder (issue #21).

    uv run python -m tools.gen_configs --rung cece_met_catchem --manifest data/C48/manifest.yaml --out build/gen/C48

    uv run python -m tools.gen_configs --rung catchem_cece_control \\
        --from-defaults tools/defaults/manifest_realistic.yaml --out <dir>

A rung (tools/defaults/ladder.yaml, tools/ladder.py) names the components, the CATChem processes with their
pathway, the category defaults and the CECE selection. The set written under --out is exactly the rung's files:
the CECE YAML and the field-dictionary fragment when the rung has CECE, the CATChem science config, emission map
and field mapping when it has CHM (no emission map when extemis is off), and the driver template of its
component list. There is one layout: every path as the run directory sees it (`ExtData/...` or
`inventories/...`, a daily series as its date-token pattern, `./CATChem_species.yml`), a provenance comment on
every file and the same bytes on every run. tools/stage_wm_run.py makes a run directory of a set; the PET
count, the decomposition and the prototype-only keys are its options, not the generator's.
`--from-defaults` builds the manifest from a checked-in parameter set, so no mock data is needed; with
`--manifest` the run directory is the manifest's directory. Exit status 0 on success, 1 when a file cannot be
written or CECE's validator rejects the emitted YAML, 2 for a usage error (an unknown rung, a pathway the rung
cannot have, a removed option, an invalid manifest, a category the defaults do not know, an unknown map target).
"""

from __future__ import annotations

import argparse
import importlib.util
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import get_args

import pydantic
import yaml

from tools import catchem_yaml as cy
from tools import cece_yaml as cz
from tools import driver_config as dc
from tools import gen_defaults as gd
from tools import ladder as ld
from tools import log
from tools import manifest as mf
from tools.settings import LogLevel, get_settings

logger = log.get_logger("gen_configs")
REPO_ROOT = Path(__file__).resolve().parents[1]
# The one layout. `--layout` stays so that a command line of the removed layout is answered by name.
LAYOUT = "run-dir"
# The processes of the reduced science config (cy.ScienceConfig); a base config has its own `processes:` keys.
REDUCED_PROCESSES = ("seasalt", "extemis")
EXTEMIS = "extemis"


class UsageError(Exception):
    """A request the generator cannot honour (exit 2)."""


class GenerationError(Exception):
    """The emitted files are wrong (exit 1)."""


def repo_path(path: Path) -> Path:
    return path if path.is_absolute() else (REPO_ROOT / path).resolve()


def validate_cece_file(path: Path) -> list[str]:
    """CECE's own validator on an emitted file (empty when valid, or when the validator is absent)."""
    script = repo_path(get_settings().cece_validator)
    if not script.is_file():
        logger.warning(
            "CECE validator %s not found; the emitted CECE YAML was not validated",
            script,
        )
        return []
    spec = importlib.util.spec_from_file_location("validate_cece_config", script)
    if spec is None or spec.loader is None:  # pragma: no cover
        raise GenerationError(f"cannot load {script}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    errors = module.validate_file(path, str(path), module.load_config_module(), set())
    return [f"{display}:{line}: {message}" for display, line, message in errors]


def require_valid_cece(path: Path) -> None:
    """Stop the generation when CECE's validator rejects the emitted configuration."""
    errors = validate_cece_file(path)
    if errors:
        raise GenerationError(
            "CECE rejects the emitted configuration: " + "; ".join(errors)
        )


def load_rung(ladder_file: Path, name: str) -> tuple[ld.Rung, ld.DriverSpec]:
    """The rung and the driver template of its component list; an unknown name or a faulty ladder is a usage error."""
    try:
        ladder = ld.Ladder.from_yaml(ladder_file)
    except OSError as exc:
        raise UsageError(f"ladder {ladder_file}: {exc}") from exc
    try:
        rung = ladder.rung(name)
    except ld.LadderError as exc:
        raise UsageError(str(exc)) from exc
    return rung, ladder.driver_for(rung)


def manifest_pairs(manifest: mf.Manifest) -> list[tuple[str, str]]:
    """Every <category>/<variable> CECE can export: the gridded categories' variables, in manifest order."""
    return [
        (name, variable)
        for name, category in manifest.categories.items()
        if not category.is_point_table
        for variable in category.variables
    ]


def outside_selection(
    manifest: mf.Manifest, rung: ld.Rung
) -> frozenset[tuple[str, str]]:
    """The manifest pairs the rung's cece.only leaves out (none without a selection); each selected pair exists."""
    if rung.cece is None or rung.cece.only is None:
        return frozenset()
    known = manifest_pairs(manifest)
    only = [ld.split_pair(pair) for pair in rung.cece.only]
    for pair in only:
        if pair not in known:
            raise UsageError(
                f"cece.only {'/'.join(pair)}: not a <category>/<variable> of the manifest"
            )
    return frozenset(known) - frozenset(only)


def omitted_pairs(
    manifest: mf.Manifest, rung: ld.Rung, requests: Sequence[str]
) -> frozenset[tuple[str, str]]:
    """What cece.yaml leaves out: everything outside the rung's selection, and the --cece-omit pairs.

    A hosted import is always exported: MET cannot be left unconnected, and a selection that drops one is a
    mistake in the ladder.
    """
    known = manifest_pairs(manifest)
    omit = set(outside_selection(manifest, rung))
    for pair in rung.hosted_pairs:
        if pair not in known:
            raise UsageError(
                f"hosted import {'/'.join(pair)} is not a variable of the manifest"
            )
        if pair in omit:
            raise UsageError(
                f"hosted import {'/'.join(pair)} is not exported: the rung's cece.only leaves it out"
            )
    for request in requests:
        pair = ld.split_pair(request)
        if pair not in known:
            raise UsageError(
                f"--cece-omit {request}: not a <category>/<variable> of the manifest"
            )
        if pair in rung.hosted_pairs:
            raise UsageError(
                f"--cece-omit {request}: MET hosts this import, it cannot be left unconnected"
            )
        omit.add(pair)
    return frozenset(omit)


def written_processes(rung: ld.Rung) -> Sequence[str]:
    """The processes of the science config the rung writes: none without CHM, a base config's own, or the reduced two."""
    if "CHM" not in rung.components:
        return ()
    if rung.catchem_base_config is not None:
        return cy.base_processes(repo_path(rung.catchem_base_config))
    return REDUCED_PROCESSES


def check_pathways(
    rung: ld.Rung, written: Sequence[str], *, source_files: bool
) -> None:
    """The rung's pathway map covers exactly the processes of the science config written, and each can run."""
    missing = [p for p in written if p not in rung.pathways]
    extra = [p for p in rung.pathways if p not in written]
    if missing or extra:
        what = "the science config written" if written else "a rung without CHM"
        raise UsageError(
            "pathways must name exactly the processes of "
            + what
            + (f" ({', '.join(written)})" if written else " (none)")
            + "".join(f"; missing: {p}" for p in missing)
            + "".join(f"; not a process of it: {p}" for p in extra)
        )
    if rung.runs(EXTEMIS) and "CECE" not in rung.components and not source_files:
        raise UsageError(
            f"process {EXTEMIS}: the nuopc pathway needs CECE in components {rung.components} to provide its "
            "imports, or --catchem-source-files to read the inventory files"
        )
    if source_files and not rung.runs(EXTEMIS):
        raise UsageError(
            f"--catchem-source-files needs a rung whose {EXTEMIS} pathway is nuopc"
        )


def _display(path: Path) -> str:
    """A path as the provenance comment shows it: relative to the repository when under it, else the bare name."""
    try:
        return path.resolve().relative_to(REPO_ROOT).as_posix()
    except ValueError:
        return path.name


def provenance(defaults_file: Path, manifest_source: Path, from_defaults: bool) -> str:
    """The comment every file of a set starts with (no time, no absolute path), then a blank line."""
    kind = "Manifest defaults" if from_defaults else "Manifest"
    return (
        "# Generated by tools/gen_configs.py (ufs-chem-coupling-protos), run-directory layout. Do not edit.\n"
        f"# Generator defaults: {_display(defaults_file)}\n"
        f"# {kind}: {_display(manifest_source)}\n"
        "# Refresh a checked-in copy with its update_wm_configs_<set> build target.\n\n"
    )


def run_dir_manifest(
    *,
    manifest_path: Path | None,
    from_defaults: Path | None,
    resolution: mf.ResolutionName,
    data_root: Path,
    command: str,
) -> mf.Manifest:
    """The manifest with every category file relative to the run directory.

    From a defaults file the paths are the defaults' own (`ExtData/...`). From a manifest the run directory
    is the manifest's directory, the layout make_mock_data writes; a file outside it is a usage error.
    """
    if from_defaults is not None:
        try:
            return mf.default_manifest(
                resolution=resolution,
                out_dir=Path(),
                command=command,
                defaults_file=from_defaults,
                generated_at=datetime(1970, 1, 1, tzinfo=UTC),
            )
        except (OSError, pydantic.ValidationError) as exc:
            raise UsageError(f"manifest defaults {from_defaults}: {exc}") from exc
    assert manifest_path is not None  # argparse: one of the two is given
    try:
        manifest = mf.Manifest.from_yaml(manifest_path)
    except (OSError, pydantic.ValidationError) as exc:
        raise UsageError(f"manifest {manifest_path}: {exc}") from exc
    run_dir = manifest_path.parent
    categories: dict[str, mf.Category] = {}
    for name, category in manifest.categories.items():
        absolute = cy.rooted(category.file, data_root)
        try:
            relative = absolute.relative_to(run_dir)
        except ValueError:
            raise UsageError(
                f"category {name}: {absolute} is not under the manifest's directory {run_dir} "
                "(the run-directory layout writes paths relative to it)"
            ) from None
        categories[name] = category.model_copy(update={"file": relative})
    return manifest.model_copy(update={"categories": categories})


def write_science_config(
    path: Path,
    rung: ld.Rung,
    manifest: mf.Manifest,
    defaults: gd.GenDefaults,
    *,
    species_name: str,
    emission_name: str,
    source_files: bool,
    diagnostics: bool | None,
) -> None:
    """The rung's science config: the reduced config, or the rung's base config patched."""
    extemis = (
        cy.extemis_block(manifest, defaults, source_files=source_files)
        if rung.runs(EXTEMIS)
        else cy.extemis_off()
    )
    if rung.catchem_base_config is not None:
        patched = cy.patched_science_config(
            repo_path(rung.catchem_base_config),
            extemis,
            {process: rung.runs(process) for process in rung.pathways},
        )
        path.write_text(yaml.safe_dump(patched, sort_keys=False))
        return
    cy.science_config(
        manifest,
        defaults,
        name=rung.prototype,
        species_file=f"./{species_name}",
        emission_file=f"./{emission_name}" if rung.runs(EXTEMIS) else None,
        seasalt=rung.runs("seasalt"),
        extemis=extemis,
        diagnostics=diagnostics,
    ).to_yaml(path)


def generate(
    *,
    rung_name: str,
    ladder_file: Path,
    manifest_path: Path | None,
    from_defaults: Path | None,
    resolution: mf.ResolutionName,
    out: Path,
    data_root: Path,
    defaults_file: Path | None,
    command: str,
    source_files: bool = False,
    cece_omit: Sequence[str] = (),
    diagnostics: bool | None = None,
) -> list[Path]:
    """The rung's configuration set under `out`; returns the files written (exactly `ld.set_files`)."""
    settings = get_settings()
    rung, driver = load_rung(ladder_file, rung_name)
    has_chm = "CHM" in rung.components
    has_cece = "CECE" in rung.components
    if cece_omit and not has_cece:
        raise UsageError(
            f"--cece-omit needs CECE in components {rung.components} (there is no cece.yaml to leave it out of)"
        )
    if diagnostics is not None and (
        not has_chm or rung.catchem_base_config is not None
    ):
        raise UsageError(
            "--no-catchem-diagnostics switches the reduced science config's output: it needs CHM in components "
            f"{rung.components} and a rung without a base config (a base config keeps its own)"
        )
    check_pathways(rung, written_processes(rung), source_files=source_files)
    if manifest_path is not None:
        manifest_path = manifest_path.resolve()
    manifest = run_dir_manifest(
        manifest_path=manifest_path,
        from_defaults=from_defaults,
        resolution=resolution,
        data_root=data_root,
        command=command,
    )
    if defaults_file is None:
        defaults_file = repo_path(rung.category_defaults)
    defaults = gd.GenDefaults.from_yaml(defaults_file)
    if diagnostics is None:
        diagnostics = rung.catchem_diagnostics
    omit = omitted_pairs(manifest, rung, cece_omit) if has_cece else frozenset()
    species_file = repo_path(settings.catchem_species_file)

    out = out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for name in ld.set_files(rung, driver):
        path = out / name
        if name == settings.cece_config_filename:
            cz.cece_config(
                manifest,
                None,
                defaults.cece_amio,
                omit,
                time_interpolation={
                    category: c.time_interpolation
                    for category, c in defaults.categories.items()
                },
                nz=None if rung.cece is None else rung.cece.nz,
            ).to_yaml(path)
        elif name == settings.field_dictionary_fragment_filename:
            dc.emission_fragment(
                manifest, without=outside_selection(manifest, rung)
            ).to_yaml(path)
        elif name == settings.catchem_config_filename:
            write_science_config(
                path,
                rung,
                manifest,
                defaults,
                species_name=species_file.name,
                emission_name=settings.catchem_emission_filename,
                source_files=source_files,
                diagnostics=diagnostics,
            )
        elif name == settings.catchem_emission_filename:
            emission_map = cy.emission_map(manifest, defaults)
            cy.check_emission_targets(emission_map, cy.species_names(species_file))
            emission_map.to_yaml(path)
        elif name == settings.catchem_mapping_filename:
            base = cy.load_field_mapping(repo_path(settings.catchem_field_mapping))
            # The file-path run advertises no emission import, so CATChem's readers feed every category; a
            # rung without extemis has no emission entry at all.
            (
                cy.merged_mapping(base, manifest, advertise=not source_files)
                if rung.runs(EXTEMIS)
                else cy.without_emission_entries(base)
            ).to_yaml(path)
        else:
            path.write_text(dc.render_wm_driver(driver))
        written.append(path)

    header = provenance(
        defaults_file,
        from_defaults if from_defaults is not None else manifest_path or Path(),
        from_defaults is not None,
    )
    for path in written:
        path.write_text(header + path.read_text())
    if has_cece:
        require_valid_cece(out / settings.cece_config_filename)
    for path in written:
        logger.info("wrote %s", path)
    return written


def check_options(args: argparse.Namespace) -> None:
    """The options of the removed absolute layout, answered by name."""
    if args.layout != LAYOUT:
        raise UsageError(
            f"--layout {args.layout}: the absolute layout was removed; every set is written in the {LAYOUT} "
            "layout and staged with tools/stage_wm_run.py, whose options --pets and --regdecomp took the "
            "generator's"
        )
    if args.pets is not None or args.regdecomp is not None:
        raise UsageError(
            "--pets and --regdecomp are options of tools/stage_wm_run.py now: a set has no PET layout, one set "
            "serves every PET count"
        )


def build_parser() -> argparse.ArgumentParser:
    settings = get_settings()
    parser = argparse.ArgumentParser(
        prog="gen_configs", description=__doc__.split("\n\n")[0]
    )
    parser.add_argument(
        "--rung",
        required=True,
        help=f"the rung to write, a key of `rungs:` in the ladder file ({settings.ladder_file})",
    )
    parser.add_argument(
        "--ladder",
        type=Path,
        default=None,
        help=f"the ladder file (default: {settings.ladder_file}, or $PROTOS_LADDER)",
    )
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument(
        "--manifest",
        type=Path,
        help="the mock-data manifest (data/<res>/manifest.yaml); its directory is the run directory the "
        "set's paths are relative to",
    )
    source.add_argument(
        "--from-defaults",
        type=Path,
        metavar="MANIFEST_DEFAULTS",
        help="build the manifest from a checked-in parameter set instead (no mock data)",
    )
    parser.add_argument(
        "--layout",
        default=LAYOUT,
        help=f"{LAYOUT}, the only layout (the option stays to answer a command line of the removed one)",
    )
    parser.add_argument(
        "--resolution",
        choices=get_args(mf.ResolutionName),
        default="C96",
        help="resolution of a manifest built with --from-defaults (default C96; the set does not depend on it)",
    )
    parser.add_argument(
        "--out",
        required=True,
        type=Path,
        help="output directory (git-ignored, e.g. build/gen/C48)",
    )
    parser.add_argument("--pets", type=int, default=None, help=argparse.SUPPRESS)
    parser.add_argument(
        "--regdecomp", nargs=2, type=int, default=None, help=argparse.SUPPRESS
    )
    parser.add_argument(
        "--data-root",
        type=Path,
        default=None,
        help="directory the manifest's relative paths are relative to (default: the current directory)",
    )
    parser.add_argument(
        "--defaults",
        type=Path,
        default=None,
        help="category defaults file, instead of the rung's category_defaults",
    )
    parser.add_argument(
        "--catchem-source-files",
        action="store_true",
        help="the file-path comparison run: extemis source: file, the manifest's inventory paths as "
        "source_file, and no emission import advertised",
    )
    parser.add_argument(
        "--cece-omit",
        action="append",
        default=[],
        metavar="CATEGORY/VARIABLE",
        help="leave this emission import unconnected: CECE neither reads nor exports it (repeatable; "
        "the unconnected-import failure case)",
    )
    parser.add_argument(
        "--no-catchem-diagnostics",
        action="store_true",
        help="write diagnostics.output.enabled: false whatever the rung says (the run without NetCDF output)",
    )
    parser.add_argument(
        "--log-level",
        default=None,
        choices=get_args(LogLevel),
        help=f"log level (default: $PROTOS_LOG_LEVEL or {settings.log_level})",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args_list = list(sys.argv[1:] if argv is None else argv)
    args = build_parser().parse_args(args_list)
    log.configure(args.log_level)
    settings = get_settings()
    command = " ".join(["gen_configs", *args_list])
    try:
        check_options(args)
        written = generate(
            rung_name=args.rung,
            ladder_file=repo_path(args.ladder or settings.ladder_file),
            manifest_path=args.manifest,
            from_defaults=args.from_defaults,
            resolution=args.resolution,
            out=args.out,
            data_root=(args.data_root or Path.cwd()).resolve(),
            defaults_file=None if args.defaults is None else repo_path(args.defaults),
            source_files=args.catchem_source_files,
            cece_omit=args.cece_omit,
            diagnostics=False if args.no_catchem_diagnostics else None,
            command=command,
        )
    except (UsageError, cy.ConfigError, pydantic.ValidationError) as exc:
        logger.error("%s", exc)
        return 2
    except (OSError, GenerationError) as exc:
        logger.error("%s", exc)
        logger.debug("traceback", exc_info=True)
        return 1
    logger.info("generated %d files under %s", len(written), args.out)
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
