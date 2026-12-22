"""The configuration sets of the ladder: each rung's files, pathways and driver template; the checked-in set (issues #16, #21)."""

import logging
import re
from pathlib import Path

import pytest
import yaml

from tools import catchem_yaml as cy
from tools import gen_configs as gc
from tools import gen_defaults as gd
from tools import ladder as ld
from tools import log
from tools import manifest as mf

REPO_ROOT = Path(__file__).resolve().parents[2]
MANIFEST_DEFAULTS = REPO_ROOT / "tools/defaults/manifest_realistic.yaml"
GEN_DEFAULTS = REPO_ROOT / "tools/defaults/gen_configs_realistic.yaml"
BASE_CONFIG = REPO_ROOT / "extern/CATChem/tests/Configs/Default/CATChem_new_config.yml"
PRODUCTION_MAP = REPO_ROOT / "extern/CATChem/tests/Configs/Default/CATChem_emission.yml"
# tests/parm/ufs.configure.atmaero.IN of ufs-community/ufs-weather-model at 5651397 (develop, 2026-10-22)
WM_TEMPLATE = Path(__file__).parent / "fixtures" / "ufs.configure.atmaero.IN"
ANALYTIC_MANIFEST_DEFAULTS = REPO_ROOT / "tools/defaults/manifest.yaml"
LADDER = REPO_ROOT / "tools/defaults/ladder.yaml"
SET_NAMES = (
    "cece.yaml",
    "CATChem_new_config.yml",
    "CATChem_emission.yml",
    "CATChem_field_mapping.yml",
    "fd_extemis.yaml",
    "ufs.configure.atmaero_cece.IN",
)
CCPP_CECE_NAMES = (
    "cece.yaml",
    "CATChem_new_config.yml",
    "CATChem_emission.yml",
    "fd_extemis.yaml",
    "ufs.configure.atm_cece_first.IN",
)
# The exact files of every rung's set, and the manifest defaults its data come from (issue #21).
RUNG_FILES = {
    "met_catchem": (
        "CATChem_new_config.yml",
        "CATChem_field_mapping.yml",
        "ufs.configure.atmaero.IN",
    ),
    "cece_met": ("cece.yaml", "fd_extemis.yaml", "ufs.configure.atm_cece.IN"),
    "cece_met_catchem": SET_NAMES,
    "cece_met_catchem_realistic": SET_NAMES,
    "catchem_cece_control": SET_NAMES,
    "met_catchem_removal": (
        "CATChem_new_config.yml",
        "CATChem_field_mapping.yml",
        "ufs.configure.atmaero.IN",
    ),
    # MET is the CCPP host: the science config, no field mapping, the weather model's ATM-only template
    "met_catchem_ccpp": ("CATChem_new_config.yml", "ufs.configure.atm.IN"),
    # CECE first, every export hosted by MET, no CATChem
    "cece_met_all": ("cece.yaml", "fd_extemis.yaml", "ufs.configure.atm_cece_first.IN"),
    # CATChem through CCPP fed by CECE: the cap's set without the field mapping, on the CECE-first template
    "cece_met_catchem_ccpp": CCPP_CECE_NAMES,
    "catchem_ccpp_cece_control": CCPP_CECE_NAMES,
}
RUNG_MANIFEST_DEFAULTS = {
    "met_catchem": ANALYTIC_MANIFEST_DEFAULTS,
    "cece_met": ANALYTIC_MANIFEST_DEFAULTS,
    "cece_met_catchem": ANALYTIC_MANIFEST_DEFAULTS,
    "cece_met_catchem_realistic": MANIFEST_DEFAULTS,
    "catchem_cece_control": MANIFEST_DEFAULTS,
    # the realistic data set has the optics tables the production config's settling reads
    "met_catchem_removal": MANIFEST_DEFAULTS,
    "met_catchem_ccpp": MANIFEST_DEFAULTS,
    "cece_met_all": MANIFEST_DEFAULTS,
    "cece_met_catchem_ccpp": ANALYTIC_MANIFEST_DEFAULTS,
    "catchem_ccpp_cece_control": MANIFEST_DEFAULTS,
}
EIGHT = (
    "extemis",
    "seasalt",
    "dust",
    "drydep",
    "wetdep",
    "settling",
    "so4chem",
    "carbchem",
)
FOUR = {p: p in ("seasalt", "wetdep", "settling", "drydep") for p in EIGHT}
# The CATChem processes each rung's science config switches, and how: nuopc and ccpp are on, off is off.
RUNG_PATHWAYS = {
    "met_catchem": {"seasalt": True, "extemis": False},
    "cece_met": {},
    "cece_met_catchem": {"seasalt": True, "extemis": True},
    "cece_met_catchem_realistic": {"seasalt": True, "extemis": True},
    "catchem_cece_control": dict.fromkeys(EIGHT, True),
    # the same four processes through the cap and through CCPP: the two science configs are the same file
    "met_catchem_removal": FOUR,
    "met_catchem_ccpp": FOUR,
    "cece_met_all": {},
    "cece_met_catchem_ccpp": {"seasalt": True, "extemis": True},
    "catchem_ccpp_cece_control": dict.fromkeys(EIGHT, True),
}


@pytest.fixture(autouse=True)
def _configured_logger() -> None:
    log.configure("INFO")


def generate(out: Path, *extra: str, rung: str = "catchem_cece_control") -> int:
    """The rung's set from its checked-in manifest defaults: no mock data."""
    source = ["--from-defaults", str(RUNG_MANIFEST_DEFAULTS[rung])]
    return gc.main(["--rung", rung, *source, "--out", str(out), *extra])


@pytest.fixture
def wm_set(tmp_path: Path) -> Path:
    out = tmp_path / "set"
    assert generate(out) == 0
    return out


@pytest.mark.parametrize("rung", list(RUNG_FILES))
def test_each_rung_is_exactly_its_files(rung: str, tmp_path: Path) -> None:
    # no driver config of the prototype's, no generation record, and nothing of a component the rung lacks
    out = tmp_path / "set"
    assert generate(out, rung=rung) == 0
    assert sorted(p.name for p in out.iterdir()) == sorted(RUNG_FILES[rung])


def test_the_tables_here_are_the_ladders() -> None:
    ladder = ld.Ladder.from_yaml(LADDER)
    assert list(ladder.rungs) == list(RUNG_FILES)
    for name, rung in ladder.rungs.items():
        assert {p: rung.runs(p) for p in rung.pathways} == RUNG_PATHWAYS[name], name


@pytest.mark.parametrize("rung", list(RUNG_FILES))
def test_the_activate_flags_are_the_pathways(rung: str, tmp_path: Path) -> None:
    out = tmp_path / "set"
    assert generate(out, rung=rung) == 0
    science = out / "CATChem_new_config.yml"
    if not RUNG_PATHWAYS[rung]:
        # a rung without CHM switches no process and writes no science config
        assert not science.exists()
        return
    processes = yaml.safe_load(science.read_text())["processes"]
    assert {
        name: block["activate"] for name, block in processes.items()
    } == RUNG_PATHWAYS[rung]


def test_the_cap_and_the_ccpp_rung_run_the_same_science(tmp_path: Path) -> None:
    # the totals of the two runs are compared, so nothing but the provenance header may differ
    assert generate(tmp_path / "cap", rung="met_catchem_removal") == 0
    assert generate(tmp_path / "ccpp", rung="met_catchem_ccpp") == 0
    cap = (tmp_path / "cap" / "CATChem_new_config.yml").read_text()
    assert cap == (tmp_path / "ccpp" / "CATChem_new_config.yml").read_text()
    doc = yaml.safe_load(cap)
    assert doc["processes"]["extemis"]["activate"] is False
    # no emission map is written with the external emissions off, so the config names none: CATChem opens
    # the file its config names whether or not a process reads it
    assert "emission_filename" not in doc["simulation"]
    assert doc["simulation"]["species_filename"] == "./CATChem_species.yml"
    assert generate(tmp_path / "control") == 0
    control = yaml.safe_load(
        (tmp_path / "control" / "CATChem_new_config.yml").read_text()
    )
    assert control["simulation"]["emission_filename"] == "./CATChem_emission.yml"
    assert (
        (tmp_path / "ccpp" / "ufs.configure.atm.IN")
        .read_text()
        .endswith("runSeq::\n  ATM\n::\n")
    )


def test_no_file_names_a_place_on_this_machine(wm_set: Path, tmp_path: Path) -> None:
    for name in SET_NAMES:
        text = (wm_set / name).read_text()
        assert str(tmp_path) not in text, name
        assert str(REPO_ROOT) not in text, name
        # a value that starts with a slash is an absolute path
        assert not re.search(r"(?m)[:=-]\s+[\"']?/\w", text), name
        assert not re.search(r"20\d\d-\d\d-\d\dT\d\d:\d\d:\d\d\.\d+", text), name


def test_every_file_says_where_it_came_from(wm_set: Path) -> None:
    for name in SET_NAMES:
        head = (wm_set / name).read_text().splitlines()[:4]
        assert head[0].startswith("# Generated by tools/gen_configs.py"), name
        assert any("tools/defaults/gen_configs_realistic.yaml" in line for line in head)
        assert any("tools/defaults/manifest_realistic.yaml" in line for line in head)


def test_two_runs_are_byte_identical(wm_set: Path, tmp_path: Path) -> None:
    again = tmp_path / "again"
    assert generate(again) == 0
    for name in SET_NAMES:
        assert (again / name).read_bytes() == (wm_set / name).read_bytes(), name


def test_cece_paths_are_the_run_directorys(wm_set: Path) -> None:
    cece = yaml.safe_load((wm_set / "cece.yaml").read_text())
    streams = {s["name"]: s for s in cece["cece_data"]["streams"]}
    assert len(streams) == 18
    assert len(cece["nuopc"]["export_fields"]) == 33
    # a single-file stream is the inventory under the ExtData link of the run directory
    assert streams["so2_aviation_lto"]["file"] == (
        "ExtData/PIESA/sfc/HTAP/v2.2/htap-v2.2.emis_so2.aviation_lto.x3600_y1800_t12.2010.nc4"
    )
    # a daily series is the date-token pattern under the same link; CECE expands it (ufs-community/CECE#205)
    ceds = "ExtData/CEDS/v2019/%y4/CEDS.2019.emis.%y4%m2%d2.nc"
    assert {streams[n]["file"] for n in ("anthro1", "anthro2", "ship")} == {ceds}
    assert streams["fire"]["file"] == (
        "ExtData/QFED/%y4/%m2/qfed2.emis_so2.006.%y4%m2%d2.nc4"
    )
    assert streams["bio"]["file"] == (
        "ExtData/MEGAN_OFFLINE_BVOC/v2019-10/%y4/MEGAN.OFFLINE.BIOVOC.%y4.emis.%y4%m2%d2.nc"
    )
    assert not any(s["file"].startswith("streams/") for s in streams.values())
    # Ursa's ExtData has no file for the day before the run: the first record is held, not refused
    dated = ("anthro1", "anthro2", "ship", "fire", "bio")
    assert {streams[n]["taxmode"] for n in dated} == {"extend"}
    assert {streams[n]["cadence"] for n in dated} == {"daily"}
    assert all(not Path(s["file"]).is_absolute() for s in streams.values())
    assert streams["anthro1"]["tintalgo"] == "nearest"
    assert streams["fire"]["tintalgo"] == "linear"
    assert cece["driver"]["start_time"] == "2021-03-22T06:00:00"
    assert gc.validate_cece_file(wm_set / "cece.yaml") == []


def test_the_science_config_is_production_with_extemis_replaced(wm_set: Path) -> None:
    base = yaml.safe_load(BASE_CONFIG.read_text())
    ours = yaml.safe_load((wm_set / "CATChem_new_config.yml").read_text())
    assert list(ours) == list(base)
    for key in base:
        if key != "processes":
            assert ours[key] == base[key], key
    assert list(ours["processes"]) == list(base["processes"])
    for name, block in base["processes"].items():
        if name != "extemis":
            assert ours["processes"][name] == block, name
    # the production file's own names for its two companions, relative to the run directory
    assert ours["simulation"]["species_filename"] == "./CATChem_species.yml"
    assert ours["simulation"]["emission_filename"] == "./CATChem_emission.yml"
    ext = ours["processes"]["extemis"]
    assert ext["activate"] is True
    assert ext["source"] == "nuopc_import"
    assert ext["volcano"] == {"activate": False, "gridded": False}
    assert ext["point"] == {"activate": False, "gridded": False}
    gridded = {
        k: v for k, v in ext.items() if isinstance(v, dict) and v.get("gridded", True)
    }
    assert len(gridded) == 18
    assert all("source_file" not in block for block in gridded.values())


# Keys of a production extemis category that the import path does not need to repeat: the file path's own
# (CECE reads, regrids and interpolates the inventory), the category's diagnostics, and the point table's stack
# variables (the point and volcano categories are written off).
FILE_PATH_ONLY_KEYS = frozenset(
    {
        "source_file",
        "format",
        "regrid_method",
        "time_interpolation",
        "lat_name",
        "lon_name",
        "diagnostics",
        "diag_list",
        "stack_diameter",
        "stack_height",
        "stack_temperature",
        "stack_velocity",
    }
)
# catchem_emis_mod's default for a key absent from a category: a production value equal to it needs no copy.
READER_DEFAULTS = {"topfraction": -1.0}


def test_every_import_path_setting_of_production_is_kept(wm_set: Path) -> None:
    # a production key the generator drops changes the science silently: diurnal_bb and use_oc_fbb on fire,
    # dropped before, moved the biomass-burning emissions to a flat rate and BC and OC with them
    production = yaml.safe_load(BASE_CONFIG.read_text())["processes"]["extemis"]
    ours = yaml.safe_load((wm_set / "CATChem_new_config.yml").read_text())["processes"][
        "extemis"
    ]
    dropped = []
    for name, block in production.items():
        if not isinstance(block, dict) or ours[name] == {
            "activate": False,
            "gridded": False,
        }:
            continue
        for key, value in block.items():
            if (
                key in FILE_PATH_ONLY_KEYS
                or ours[name].get(key, READER_DEFAULTS.get(key)) == value
            ):
                continue
            dropped.append((name, key, value, ours[name].get(key)))
    assert dropped == []


def test_fire_keeps_its_diurnal_cycle_and_organic_carbon_factor(wm_set: Path) -> None:
    fire = yaml.safe_load((wm_set / "CATChem_new_config.yml").read_text())["processes"][
        "extemis"
    ]["fire"]
    assert fire["diurnal_bb"] is True
    assert fire["use_oc_fbb"] is True
    # every other category leaves both off, as production does, by omitting them (the reader's default)
    others = yaml.safe_load((wm_set / "CATChem_new_config.yml").read_text())[
        "processes"
    ]["extemis"]
    for name, block in others.items():
        if name != "fire" and isinstance(block, dict):
            assert "diurnal_bb" not in block, name
            assert "use_oc_fbb" not in block, name


def test_the_emission_map_is_the_production_map(wm_set: Path) -> None:
    production = yaml.safe_load(PRODUCTION_MAP.read_text())
    ours = yaml.safe_load((wm_set / "CATChem_emission.yml").read_text())
    assert "volcano" not in ours
    assert set(ours) == set(production) - {"volcano"}
    for category, variables in ours.items():
        assert set(variables) == set(production[category]), category
        for variable, entry in variables.items():
            theirs = production[category][variable]
            for key in ("long_name", "scale", "map"):
                assert entry[key] == theirs[key], (category, variable, key)


def test_mapping_and_dictionary_fragment(wm_set: Path) -> None:
    mapping = yaml.safe_load((wm_set / "CATChem_field_mapping.yml").read_text())
    emission = [
        e for e in mapping["import_fields"] if e["catchem_var"].startswith("extemis/")
    ]
    assert len(emission) == 33
    fragment = yaml.safe_load((wm_set / "fd_extemis.yaml").read_text())
    entries = fragment["field_dictionary"]["entries"]
    assert list(fragment["field_dictionary"]) == ["entries"]
    assert len(entries) == 33
    assert {e["standard_name"] for e in entries} == {
        e["standard_name"] for e in emission
    }
    assert all(e["canonical_units"] for e in entries)


def components_of(text: str) -> set[str]:
    listed = re.search(r"(?m)^EARTH_component_list: (.+)$", text)
    assert listed is not None
    return set(listed.group(1).split())


def without(text: str, labels: set[str]) -> str:
    """A driver template with every line of the given components taken out.

    That is their `# <LABEL> #` block, the run-sequence lines that name them, and their token in
    EARTH_component_list.
    """
    for label in labels:
        text = re.sub(rf"# {label} #\n(?:.+\n)+\n", "", text)
    kept = []
    for line in text.splitlines(keepends=True):
        if line.startswith("EARTH_component_list:"):
            names = [c for c in line.split()[1:] if c not in labels]
            line = f"EARTH_component_list: {' '.join(names)}\n"
        elif line.startswith("    "):
            named = {part.split()[0] for part in line.split("->")}
            if named & labels:
                continue
        kept.append(line)
    return "".join(kept)


def assert_template_rule(template: str) -> None:
    """The rule of issue #21, read both ways: the two files differ by the lines of the components one of them lacks."""
    ours = template.split("\n\n", 1)[1]  # the generator's header goes
    theirs = WM_TEMPLATE.read_text()
    a, b = components_of(ours), components_of(theirs)
    assert without(ours, a - b) == without(theirs, b - a)


@pytest.mark.parametrize(
    ("rung", "components"),
    [
        ("met_catchem", "ATM CHM"),
        ("cece_met", "ATM CECE"),
        ("cece_met_catchem", "ATM CHM CECE"),
        ("cece_met_catchem_realistic", "ATM CHM CECE"),
        ("catchem_cece_control", "ATM CHM CECE"),
    ],
)
def test_each_driver_template_is_the_weather_models_by_components(
    rung: str, components: str, tmp_path: Path
) -> None:
    out = tmp_path / "set"
    assert generate(out, rung=rung) == 0
    text = (out / RUNG_FILES[rung][-1]).read_text()
    assert f"EARTH_component_list: {components}\n" in text
    for label in components.split():
        for key in ("model", "petlist_bounds", "omp_num_threads"):
            assert f"@[{label.lower()}_{key}]" in text
    assert_template_rule(text)


def test_the_atm_chm_template_is_the_weather_models_file(tmp_path: Path) -> None:
    out = tmp_path / "set"
    assert generate(out, rung="met_catchem") == 0
    text = (out / "ufs.configure.atmaero.IN").read_text()
    # nothing to take out of either side: the file itself under the generator's header
    assert text.split("\n\n", 1)[1] == WM_TEMPLATE.read_text()


def test_the_template_rule_catches_a_line_of_its_own() -> None:
    # the rule's failure cases: a prototype-only key, and a connector the weather model's sequence lacks
    template = "# header\n\n" + WM_TEMPLATE.read_text()
    assert_template_rule(template)
    with pytest.raises(AssertionError):
        assert_template_rule(template + "prototype: p\n")
    with pytest.raises(AssertionError):
        assert_template_rule(
            template.replace("    ATM phase2\n", "    CHM -> ATM\n    ATM phase2\n")
        )


def test_the_driver_template_is_the_weather_models_plus_cece(wm_set: Path) -> None:
    text = (wm_set / "ufs.configure.atmaero_cece.IN").read_text()
    assert (
        "runSeq::\n  @@[coupling_interval_sec]\n    ATM phase1\n    CECE\n    ATM -> CHM\n    CECE -> CHM\n"
        "    CHM\n    CHM -> ATM\n    ATM phase2\n  @\n::\n"
    ) in text
    assert without(text.split("\n\n", 1)[1], {"CECE"}) == WM_TEMPLATE.read_text()


def test_a_manifest_gives_the_same_set_as_its_defaults(
    wm_set: Path, tmp_path: Path
) -> None:
    # the layout make_mock_data writes: paths under the manifest's own directory, relative to the data root
    manifest = mf.default_manifest(
        resolution="C96",
        out_dir=Path("data/C96_realistic"),
        command="test",
        defaults_file=MANIFEST_DEFAULTS,
    )
    path = tmp_path / "data" / "C96_realistic" / "manifest.yaml"
    manifest.to_yaml(path)
    out = tmp_path / "from_manifest"
    args = ["--rung", "catchem_cece_control", "--manifest", str(path)]
    args += ["--data-root", str(tmp_path), "--out", str(out)]
    assert gc.main(args) == 0
    for name in SET_NAMES:
        ours = (out / name).read_text().split("\n\n", 1)[1]
        theirs = (wm_set / name).read_text().split("\n\n", 1)[1]
        assert ours == theirs, name


def test_the_analytic_rungs_write_the_reduced_science_config(tmp_path: Path) -> None:
    out = tmp_path / "analytic"
    assert generate(out, rung="cece_met_catchem") == 0
    science = yaml.safe_load((out / "CATChem_new_config.yml").read_text())
    assert science["simulation"]["species_filename"] == "./CATChem_species.yml"
    assert science["simulation"]["emission_filename"] == "./CATChem_emission.yml"
    assert list(science["run_phases"]) == ["proto"]
    assert list(science["processes"]) == ["seasalt", "extemis"]
    cece = yaml.safe_load((out / "cece.yaml").read_text())
    assert cece["cece_data"]["streams"][0]["file"] == "inventories/anthro.nc"
    head = (out / "cece.yaml").read_text().splitlines()[:4]
    assert "# Generator defaults: tools/defaults/gen_configs.yaml" in head
    assert "# Manifest defaults: tools/defaults/manifest.yaml" in head


def ladder_with_base(tmp_path: Path, base: Path) -> Path:
    doc = yaml.safe_load(LADDER.read_text())
    doc["rungs"]["catchem_cece_control"]["catchem_base_config"] = str(base)
    path = tmp_path / "ladder.yaml"
    path.write_text(yaml.safe_dump(doc, sort_keys=False))
    return path


def test_a_missing_base_config_is_a_usage_error(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    ladder = ladder_with_base(tmp_path, tmp_path / "none.yml")
    with caplog.at_level(logging.ERROR, logger=log.ROOT_NAME):
        assert generate(tmp_path / "o", "--ladder", str(ladder)) == 2
    assert "none.yml" in caplog.text
    broken = tmp_path / "broken.yml"
    broken.write_text("simulation: {}\n")
    ladder = ladder_with_base(tmp_path, broken)
    with caplog.at_level(logging.ERROR, logger=log.ROOT_NAME):
        assert generate(tmp_path / "o", "--ladder", str(ladder)) == 2
    assert "processes.extemis" in caplog.text
    broken.write_text("- not a mapping\n")
    with caplog.at_level(logging.ERROR, logger=log.ROOT_NAME):
        assert generate(tmp_path / "o", "--ladder", str(ladder)) == 2
    assert not (tmp_path / "o").exists()


def test_a_base_config_takes_its_switches_from_the_pathways(tmp_path: Path) -> None:
    extemis = cy.extemis_off()
    assert cy.base_processes(BASE_CONFIG)[0] == "extemis"
    untouched = cy.patched_science_config(BASE_CONFIG, extemis)
    base = yaml.safe_load(BASE_CONFIG.read_text())["processes"]
    assert untouched["processes"]["dust"] == base["dust"]  # type: ignore[index]
    assert untouched["processes"]["extemis"] == {"activate": False}  # type: ignore[index]
    patched = cy.patched_science_config(
        BASE_CONFIG, extemis, {"dust": False, "seasalt": True, "extemis": False}
    )["processes"]
    assert isinstance(patched, dict)
    # only the switch moves, and the key keeps its place
    assert patched["dust"] == base["dust"] | {"activate": False}
    assert list(patched["dust"]) == list(base["dust"])
    assert patched["seasalt"] == base["seasalt"]
    assert patched["drydep"] == base["drydep"]
    # a process the base file writes as a scalar is left as it is
    scalar = tmp_path / "scalar.yml"
    scalar.write_text("processes:\n  extemis: {activate: true}\n  dust: null\n")
    assert cy.patched_science_config(scalar, extemis, {"dust": True})["processes"] == {
        "extemis": {"activate": False},
        "dust": None,
    }


def test_a_set_cece_rejects_is_a_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(gc, "validate_cece_file", lambda path: [f"{path.name}:1: no"])
    with caplog.at_level(logging.ERROR, logger=log.ROOT_NAME):
        assert generate(tmp_path / "o") == 1
    assert "CECE rejects the emitted configuration" in caplog.text


CHECKED_IN = REPO_ROOT / "configs/wm/catchem_cece_control"


def test_the_checked_in_set_is_what_the_generator_writes(wm_set: Path) -> None:
    # the pytest twin of the CTest wm_configs_catchem_cece_control_in_sync: refresh with the build target
    # update_wm_configs_catchem_cece_control when a defaults file, the base config or the generator changes
    assert sorted(p.name for p in CHECKED_IN.iterdir()) == sorted(SET_NAMES)
    for name in SET_NAMES:
        assert (CHECKED_IN / name).read_bytes() == (wm_set / name).read_bytes(), name


CHECKED_IN_CCPP = REPO_ROOT / "configs/wm/catchem_ccpp_cece_control"


def test_the_checked_in_ccpp_set_is_what_the_generator_writes(tmp_path: Path) -> None:
    # the pytest twin of the CTest wm_configs_catchem_ccpp_cece_control_in_sync (issue 30, step 7)
    out = tmp_path / "set"
    assert generate(out, rung="catchem_ccpp_cece_control") == 0
    assert sorted(p.name for p in CHECKED_IN_CCPP.iterdir()) == sorted(CCPP_CECE_NAMES)
    for name in CCPP_CECE_NAMES:
        assert (CHECKED_IN_CCPP / name).read_bytes() == (out / name).read_bytes(), name


def test_the_ccpp_set_is_the_caps_science_and_inventories(
    wm_set: Path, tmp_path: Path
) -> None:
    # the no-CHM set runs what the cap's set runs: the same cece.yaml, emission map and field dictionary
    # fragment, and a science config that differs in nothing but the provenance header
    out = tmp_path / "ccpp"
    assert generate(out, rung="catchem_ccpp_cece_control") == 0

    def body(path: Path) -> str:
        return "\n".join(
            line for line in path.read_text().splitlines() if not line.startswith("#")
        )

    for name in ("cece.yaml", "CATChem_emission.yml", "fd_extemis.yaml"):
        assert body(out / name) == body(wm_set / name), name
    assert body(out / "CATChem_new_config.yml") == body(
        wm_set / "CATChem_new_config.yml"
    )
    assert not (out / "CATChem_field_mapping.yml").exists()
    # every export is hosted: the emission scheme reads the host's list
    science = yaml.safe_load((out / "CATChem_new_config.yml").read_text())
    assert science["processes"]["extemis"]["source"] == "nuopc_import"


def test_the_checked_in_set_is_valid() -> None:
    assert gc.validate_cece_file(CHECKED_IN / "cece.yaml") == []
    defaults = gd.GenDefaults.from_yaml(GEN_DEFAULTS)
    mapping = yaml.safe_load((CHECKED_IN / "CATChem_field_mapping.yml").read_text())
    names = {e["standard_name"] for e in mapping["import_fields"]}
    cece = yaml.safe_load((CHECKED_IN / "cece.yaml").read_text())
    exports = {e["standard_name"] for e in cece["nuopc"]["export_fields"].values()}
    # everything CECE exports is something CATChem imports, and every active category has its map
    assert exports <= names
    emission = yaml.safe_load((CHECKED_IN / "CATChem_emission.yml").read_text())
    active = {n for n, c in defaults.categories.items() if not c.inactive}
    assert set(emission) == active
