"""Staging a run directory for a rung's configuration set (tools/stage_wm_run.py)."""

import logging
import shutil
from pathlib import Path

import pydantic
import pytest
import yaml

from tools import driver_config as dc
from tools import gen_configs as gc
from tools import ladder as ld
from tools import log
from tools import manifest as mf
from tools import stage_wm_run as sw
from tools.settings import get_settings

REPO_ROOT = Path(__file__).resolve().parents[2]
CONFIG_SET = REPO_ROOT / "configs/wm/catchem_cece_control"
LADDER = ld.Ladder.from_yaml(REPO_ROOT / "tools/defaults/ladder.yaml")
MARKER = ".wm_run_staged"
SET_YAML = (
    "cece.yaml",
    "CATChem_new_config.yml",
    "CATChem_emission.yml",
    "CATChem_field_mapping.yml",
    "fd_extemis.yaml",
)


@pytest.fixture(autouse=True)
def _configured_logger() -> None:
    log.configure("INFO")


@pytest.fixture
def inputs(tmp_path: Path) -> dict[str, Path]:
    """A manifest and an ExtData directory, as the fixtures of a real run leave them."""
    data = tmp_path / "data"
    manifest = mf.default_manifest(resolution="C48", out_dir=data, command="test")
    manifest.to_yaml(data / "manifest.yaml")
    # the optics tables the production science config's settling reads
    write_optics_tables(data)
    return {
        "manifest": data / "manifest.yaml",
        "extdata": data / "ExtData",
        "out": tmp_path / "run",
    }


def request(inputs: dict[str, Path], **changes: object) -> sw.StageRequest:
    rung = LADDER.rung("catchem_cece_control")
    return sw.StageRequest.model_validate(
        {
            "rung": rung,
            "driver": LADDER.driver_for(rung),
            "config_set": CONFIG_SET,
            "out": inputs["out"],
            "manifest": inputs["manifest"],
            "extdata": inputs["extdata"],
            "pets": 6,
            "prototype": "wm_catchem_cece_control",
            "data_root": REPO_ROOT,
        }
        | changes
    )


def argv(inputs: dict[str, Path], *extra: str) -> list[str]:
    return [
        "--rung",
        "catchem_cece_control",
        "--set",
        str(CONFIG_SET),
        "--out",
        str(inputs["out"]),
        "--manifest",
        str(inputs["manifest"]),
        "--extdata",
        str(inputs["extdata"]),
        *extra,
    ]


def test_the_set_is_staged_unmodified(inputs: dict[str, Path]) -> None:
    sw.stage(request(inputs))
    out = inputs["out"]
    for name in SET_YAML:
        assert (out / name).read_bytes() == (CONFIG_SET / name).read_bytes()
    species = get_settings().catchem_species_file
    assert (out / species.name).read_bytes() == (REPO_ROOT / species).read_bytes()
    assert (out / "ExtData").is_symlink()
    assert (out / "ExtData").resolve() == inputs["extdata"].resolve()
    # ExtData is the only link: CECE reads the daily files under it by their date-token pattern
    assert [p.name for p in out.iterdir() if p.is_symlink()] == ["ExtData"]
    assert not (out / "streams").exists()
    assert sw.differences(request(inputs)) == []


def test_the_configure_file_is_the_filled_template_then_the_prototype_keys(
    inputs: dict[str, Path],
) -> None:
    sw.stage(request(inputs))
    text = (inputs["out"] / "ufs.configure").read_text()
    template = (CONFIG_SET / "ufs.configure.atmaero_cece.IN").read_text()
    head, delimiter, tail = text.partition(sw.DELIMITER)
    assert delimiter
    assert "@[" not in head
    # the head is the template, line for line, with only its placeholders replaced
    template_lines = template.splitlines()
    head_lines = head.splitlines()
    assert len(head_lines) == len(template_lines)
    changed = [
        (old, new)
        for old, new in zip(template_lines, head_lines, strict=True)
        if old != new
    ]
    assert all("@[" in old for old, _ in changed)
    assert "ATM_model:                      proto_met" in head_lines
    assert "CHM_model:                      catchem" in head_lines
    assert "CECE_model:                     cece" in head_lines
    assert "CECE_petlist_bounds:            0 5" in head_lines
    assert "ATM_omp_num_threads:            1" in head_lines
    assert "logKindFlag:            ESMF_LOGKIND_MULTI" in head_lines
    assert "globalResourceControl:  false" in head_lines
    step = mf.Manifest.from_yaml(inputs["manifest"]).clock.step_seconds
    assert f"  @{step}" in head_lines
    # the pushed run sequence, with no line added
    start = head_lines.index(f"  @{step}")
    assert [line.strip() for line in head_lines[start + 1 : start + 8]] == [
        "ATM phase1",
        "CECE",
        "ATM -> CHM",
        "CECE -> CHM",
        "CHM",
        "CHM -> ATM",
        "ATM phase2",
    ]
    keys = dict(
        line.split(": ", 1)
        for line in tail.splitlines()
        if ": " in line and line[0] != "#"
    )
    assert keys == {
        "prototype": "wm_catchem_cece_control",
        "manifest": str(inputs["manifest"].resolve()),
        "data_root": str(REPO_ROOT),
        "field_dictionary": "fd.yaml",
        "grid_source": "mosaic",
    }
    # the path keys are left to the driver's run-directory defaults
    assert "catchem_config_file" not in text
    assert "cece_config_file" not in text
    assert "met_hosted_imports" not in text


def test_the_dictionary_is_the_base_with_the_fragment_appended(
    inputs: dict[str, Path],
) -> None:
    sw.stage(request(inputs))
    staged = dc.load_field_dictionary(inputs["out"] / "fd.yaml")
    base = dc.load_field_dictionary(REPO_ROOT / get_settings().base_field_dictionary)
    fragment = yaml.safe_load((CONFIG_SET / "fd_extemis.yaml").read_text())
    fragment_names = [
        e["standard_name"] for e in fragment["field_dictionary"]["entries"]
    ]
    names = [e.standard_name for e in staged.field_dictionary.entries]
    assert names[-len(fragment_names) :] == fragment_names
    assert len(names) == len(set(names))
    kept = [
        e.standard_name
        for e in base.field_dictionary.entries
        if e.standard_name not in fragment_names
    ]
    assert names[: len(kept)] == kept
    assert "inst_tracer_mass_frac" in names


def test_staging_again_replaces_a_staged_directory_only(
    inputs: dict[str, Path],
) -> None:
    sw.stage(request(inputs))
    (inputs["out"] / "PET0.ESMF_LogFile").write_text("a run's output\n")
    sw.stage(request(inputs))
    assert not (inputs["out"] / "PET0.ESMF_LogFile").exists()
    other = inputs["out"].parent / "not_a_run"
    other.mkdir()
    (other / "precious.txt").write_text("keep\n")
    with pytest.raises(sw.StageError, match="was not staged by this tool"):
        sw.stage(request(inputs, out=other))
    assert (other / "precious.txt").exists()
    empty = inputs["out"].parent / "empty"
    empty.mkdir()
    sw.stage(request(inputs, out=empty))
    assert (empty / "ufs.configure").exists()


def test_a_changed_file_is_reported_by_name(inputs: dict[str, Path]) -> None:
    sw.stage(request(inputs))
    out = inputs["out"]
    with (out / "cece.yaml").open("a") as stream:
        stream.write("# edited after staging\n")
    (out / "CATChem_emission.yml").unlink()
    text = (out / "ufs.configure").read_text()
    (out / "ufs.configure").write_text(
        text.replace("ATM phase2", "ATM phase2\n    CECE -> ATM")
    )
    (out / "ExtData").unlink()
    found = sw.differences(request(inputs))
    assert "cece.yaml differs from the set's copy" in found
    assert "CATChem_emission.yml is missing from the run directory" in found
    assert (
        "ufs.configure does not start with the filled ufs.configure.atmaero_cece.IN"
        in found
    )
    assert any(d.startswith("ExtData is not a link to") for d in found)
    assert not any("streams" in d for d in found)
    (out / "ufs.configure").unlink()
    assert "ufs.configure is missing from the run directory" in sw.differences(
        request(inputs)
    )


def test_an_unknown_placeholder_is_refused(
    inputs: dict[str, Path], tmp_path: Path
) -> None:
    changed = tmp_path / "set"
    shutil.copytree(CONFIG_SET, changed)
    template = changed / "ufs.configure.atmaero_cece.IN"
    template.write_text(template.read_text() + "OCN_model: @[ocn_model]\n")
    with pytest.raises(sw.StageError, match=r"unknown placeholder\(s\) @\[ocn_model\]"):
        sw.stage(request(inputs, config_set=changed))


def test_missing_inputs_are_refused_by_name(inputs: dict[str, Path]) -> None:
    with pytest.raises(sw.StageError, match=r"ExtData directory .* does not exist"):
        sw.stage(request(inputs, extdata=inputs["extdata"] / "nope"))
    with pytest.raises(pydantic.ValidationError, match="streams"):
        request(inputs, streams=inputs["extdata"])
    # without --extdata the link goes to the manifest's own directory
    assert request(inputs, extdata=None).links == {
        "ExtData": inputs["manifest"].resolve().parent / "ExtData"
    }
    with pytest.raises(sw.StageError, match=r"cece\.yaml is not in the set"):
        sw.stage(request(inputs, config_set=inputs["extdata"]))


def test_cli_stages_and_verifies(
    inputs: dict[str, Path], caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO, logger=log.ROOT_NAME):
        assert sw.main(argv(inputs)) == 0
        assert sw.main(argv(inputs, "--verify")) == 0
    assert "staged" in caplog.text
    assert "is the set, unmodified" in caplog.text
    text = (inputs["out"] / "ufs.configure").read_text()
    # defaults: 6 PETs, the rung's prototype, the working directory as the data root
    assert "CHM_petlist_bounds:             0 5" in text
    assert "prototype: wm_catchem_cece_control" in text
    assert f"data_root: {Path.cwd().resolve()}" in text


def test_cli_reports_a_modified_run_directory(
    inputs: dict[str, Path], caplog: pytest.LogCaptureFixture
) -> None:
    assert sw.main(argv(inputs, "--pets", "12", "--prototype", "p")) == 0
    assert (
        "ATM_petlist_bounds:             0 11"
        in (inputs["out"] / "ufs.configure").read_text()
    )
    (inputs["out"] / "cece.yaml").write_text("changed\n")
    with caplog.at_level(logging.ERROR, logger=log.ROOT_NAME):
        assert (
            sw.main(argv(inputs, "--pets", "12", "--prototype", "p", "--verify")) == 1
        )
    assert "cece.yaml differs from the set's copy" in caplog.text


def test_repository_relative_settings_do_not_depend_on_the_working_directory(
    inputs: dict[str, Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # the species file and the base dictionary are settings relative to the repository root
    assert not get_settings().catchem_species_file.is_absolute()
    assert not get_settings().base_field_dictionary.is_absolute()
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    sw.stage(request(inputs))
    assert sw.differences(request(inputs)) == []
    assert (inputs["out"] / "CATChem_species.yml").is_file()


def test_the_pet_count_is_a_multiple_of_the_tile_count(
    inputs: dict[str, Path], caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.ERROR, logger=log.ROOT_NAME):
        assert sw.main(argv(inputs, "--pets", "4")) == 2
    assert "PET count 4 must be a multiple of 6" in caplog.text
    assert not inputs["out"].exists()


def test_cli_usage_and_input_errors(
    inputs: dict[str, Path], caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.ERROR, logger=log.ROOT_NAME):
        assert sw.main(argv(inputs, "--pets", "0")) == 2
        missing = dict(inputs, manifest=inputs["manifest"].with_name("nope.yaml"))
        assert sw.main(argv(missing)) == 1
        gone = dict(inputs, extdata=inputs["extdata"] / "nope")
        assert sw.main(argv(gone)) == 1
    assert "does not exist" in caplog.text


# --- issue #21: every rung is staged ---------------------------------------------------------------------------


@pytest.fixture
def analytic(tmp_path: Path) -> dict[str, Path]:
    """The analytic C48 manifest as make_mock_data leaves it (its inventories directory beside it), and a data root."""
    manifest = mf.default_manifest(
        resolution="C48", out_dir=Path("data/C48"), command="test"
    )
    path = tmp_path / "data" / "C48" / "manifest.yaml"
    manifest.to_yaml(path)
    (path.parent / "inventories").mkdir()
    return {"manifest": path, "root": tmp_path, "out": tmp_path / "run"}


def generated(analytic: dict[str, Path], rung: str) -> Path:
    out = analytic["root"] / "gen" / rung
    args = ["--rung", rung, "--manifest", str(analytic["manifest"])]
    args += ["--data-root", str(analytic["root"]), "--out", str(out)]
    assert gc.main(args) == 0
    return out


def rung_argv(analytic: dict[str, Path], rung: str, *extra: str) -> list[str]:
    return [
        "--rung",
        rung,
        "--set",
        str(generated(analytic, rung)),
        "--out",
        str(analytic["out"]),
        "--manifest",
        str(analytic["manifest"]),
        "--data-root",
        str(analytic["root"]),
        *extra,
    ]


def optics_tables(analytic: dict[str, Path]) -> list[Path]:
    """Empty stand-ins for the optics tables of the production science config, where make_mock_data writes them."""
    return write_optics_tables(analytic["manifest"].parent)


def write_optics_tables(data: Path) -> list[Path]:
    base = LADDER.rung("met_catchem_ccpp").catchem_base_config
    assert base is not None
    config = yaml.safe_load((REPO_ROOT / base).read_text())
    directory = data / config["mie"]["directory"]
    directory.mkdir(parents=True)
    tables = [directory / name for name in config["mie"]["files"].values()]
    for table in tables:
        table.touch()
    return [table.resolve() for table in tables]


def prototype_keys(run: Path) -> dict[str, str]:
    tail = (run / "ufs.configure").read_text().partition(sw.DELIMITER)[2]
    return dict(
        line.split(": ", 1)
        for line in tail.splitlines()
        if ": " in line and not line.startswith(" ")
    )


def hosted_table(run: Path) -> list[str]:
    tail = (run / "ufs.configure").read_text().partition(sw.DELIMITER)[2]
    if "met_hosted_imports::" not in tail:
        return []
    table = tail.partition("met_hosted_imports::\n")[2].partition("::\n")[0]
    return [line.strip() for line in table.splitlines()]


def test_the_ccpp_rung_is_staged_with_its_suite_and_no_cap_files(
    analytic: dict[str, Path],
) -> None:
    optics = optics_tables(analytic)
    assert sw.main(rung_argv(analytic, "met_catchem_ccpp")) == 0
    run = analytic["out"]
    # the science config and the species file CATChem's context reads; no field mapping (the cap's table).
    # ExtData is linked for the optics tables the production config's settling reads.
    assert sorted(p.name for p in run.iterdir()) == sorted(
        [
            MARKER,
            "CATChem_new_config.yml",
            "CATChem_species.yml",
            "ExtData",
            "fd.yaml",
            "ufs.configure",
        ]
    )
    assert (run / "ExtData").resolve() == optics[0].parents[1].resolve()
    assert (run / "ExtData/monochromatic" / optics[0].name).is_file()
    keys = prototype_keys(run)
    assert keys["prototype"] == "met_catchem_ccpp"
    # suites are compiled in: the run names the rung's
    assert keys["ccpp_suite"] == "met_catchem_ccpp"
    head = (run / "ufs.configure").read_text().partition(sw.DELIMITER)[0]
    # the weather model's ATM-only file: one component, one line, no time loop
    assert "EARTH_component_list: ATM\n" in head
    assert "runSeq::\n  ATM\n::\n" in head
    assert "@" not in head
    assert sw.main(rung_argv(analytic, "met_catchem_ccpp", "--verify")) == 0
    # the reference rung beside it runs the cap and names no suite
    analytic["out"] = analytic["root"] / "run_removal"
    assert sw.main(rung_argv(analytic, "met_catchem_removal")) == 0
    assert "ccpp_suite" not in prototype_keys(analytic["out"])
    assert (analytic["out"] / "CATChem_field_mapping.yml").is_file()


def test_settlings_optics_tables_must_exist(
    analytic: dict[str, Path], caplog: pytest.LogCaptureFixture
) -> None:
    # CATChem stops at initialization without them; staging says which table and why it is read
    optics = optics_tables(analytic)
    optics[0].unlink()
    with caplog.at_level(logging.ERROR, logger=log.ROOT_NAME):
        assert sw.main(rung_argv(analytic, "met_catchem_ccpp")) == 1
    assert f"optics table {optics[0]} does not exist" in caplog.text
    assert (
        "processes.settling reads the tables of the science config's mie section"
        in caplog.text
    )
    assert not analytic["out"].exists()


def test_a_set_whose_settling_reads_no_table_gets_no_link(tmp_path: Path) -> None:
    config = tmp_path / "c.yml"
    mie = {"directory": "./ExtData/monochromatic/", "files": {"SS": "a.nc"}}

    def write(settling: dict[str, object]) -> list[Path]:
        config.write_text(
            yaml.safe_dump({"mie": mie, "processes": {"settling": settling}})
        )
        return sw.catchem_mie_files(config)

    on = {"activate": True, "scheme": "gocart"}
    assert write({**on, "gocart": {"simple_scheme": True}}) == [
        Path("ExtData/monochromatic/a.nc")
    ]
    # off, or computing the swelling itself: nothing is read
    assert write({**on, "gocart": {"simple_scheme": False}}) == []
    assert write({"activate": False, "gocart": {"simple_scheme": True}}) == []
    config.write_text("- not a mapping\n")
    assert sw.catchem_mie_files(config) == []


def test_the_met_catchem_rung_is_staged_without_cece(analytic: dict[str, Path]) -> None:
    assert sw.main(rung_argv(analytic, "met_catchem")) == 0
    run = analytic["out"]
    # no cece.yaml, no fragment, no emission map, no link: the rung reads no file
    assert sorted(p.name for p in run.iterdir()) == sorted(
        [
            MARKER,
            "CATChem_field_mapping.yml",
            "CATChem_new_config.yml",
            "CATChem_species.yml",
            "fd.yaml",
            "ufs.configure",
        ]
    )
    assert prototype_keys(run) == {
        "prototype": "met_catchem",
        "manifest": str(analytic["manifest"].resolve()),
        "data_root": str(analytic["root"].resolve()),
        "field_dictionary": "fd.yaml",
        "grid_source": "mosaic",
    }
    assert hosted_table(run) == []
    # without a fragment the dictionary is the base dictionary
    base = dc.load_field_dictionary(REPO_ROOT / get_settings().base_field_dictionary)
    assert dc.load_field_dictionary(run / "fd.yaml") == base
    head = (run / "ufs.configure").read_text().partition(sw.DELIMITER)[0]
    assert "EARTH_component_list: ATM CHM\n" in head
    assert "CECE" not in head
    assert sw.main(rung_argv(analytic, "met_catchem", "--verify")) == 0


def test_the_cece_met_rung_is_staged_without_catchem(analytic: dict[str, Path]) -> None:
    assert sw.main(rung_argv(analytic, "cece_met")) == 0
    run = analytic["out"]
    assert sorted(p.name for p in run.iterdir()) == sorted(
        [
            MARKER,
            "cece.yaml",
            "fd.yaml",
            "fd_extemis.yaml",
            "inventories",
            "ufs.configure",
        ]
    )
    # the data directory the set's paths start with, from the manifest's directory
    assert (run / "inventories").is_symlink()
    assert (run / "inventories").resolve() == (
        analytic["manifest"].resolve().parent / "inventories"
    )
    keys = prototype_keys(run)
    assert keys["prototype"] == "cece_met"
    # MET builds its export list from CATChem's field mapping in every run: the set has none, so the block
    # names the submodule's
    mapping = REPO_ROOT / get_settings().catchem_field_mapping
    assert keys["catchem_field_mapping_file"] == str(mapping)
    assert mapping.is_file()
    # the hosted import the conservation check reads, with the inventory it is regridded from
    inventory = analytic["root"].resolve() / "data/C48/inventories/anthro.nc"
    assert hosted_table(run) == [f"extemis_anthro_NO anthro NO {inventory}"]
    # the template has the weather model's sequence; the driver adds `CECE -> ATM`
    assert "CECE -> ATM" not in (run / "ufs.configure").read_text()
    assert sw.main(rung_argv(analytic, "cece_met", "--verify")) == 0


def test_the_three_component_rung_is_staged_with_its_hosted_import(
    analytic: dict[str, Path],
) -> None:
    assert sw.main(rung_argv(analytic, "cece_met_catchem")) == 0
    run = analytic["out"]
    assert sorted(p.name for p in run.iterdir()) == sorted(
        [
            MARKER,
            "CATChem_emission.yml",
            "CATChem_field_mapping.yml",
            "CATChem_new_config.yml",
            "CATChem_species.yml",
            "cece.yaml",
            "fd.yaml",
            "fd_extemis.yaml",
            "inventories",
            "ufs.configure",
        ]
    )
    assert "catchem_field_mapping_file" not in prototype_keys(run)
    assert [row.split()[:3] for row in hosted_table(run)] == [
        ["extemis_anthro_SO2", "anthro", "SO2"]
    ]
    assert sw.main(rung_argv(analytic, "cece_met_catchem", "--verify")) == 0


def test_the_decomposition_and_the_grid_source_are_staging_options(
    analytic: dict[str, Path], caplog: pytest.LogCaptureFixture
) -> None:
    analytic_grid = sw.GridSource.ANALYTIC.value
    extra = ["--pets", "24", "--regdecomp", "2", "2", "--grid-source", analytic_grid]
    assert sw.main(rung_argv(analytic, "cece_met", *extra)) == 0
    keys = prototype_keys(analytic["out"])
    assert keys["regdecomp_per_tile"] == "2 2"
    assert keys["grid_source"] == analytic_grid == "analytic"
    text = (analytic["out"] / "ufs.configure").read_text()
    assert "CECE_petlist_bounds:            0 23" in text
    # one set serves every PET count
    assert sw.main(rung_argv(analytic, "cece_met", *extra, "--verify")) == 0
    with caplog.at_level(logging.ERROR, logger=log.ROOT_NAME):
        bad = ["--pets", "24", "--regdecomp", "1", "2"]
        assert sw.main(rung_argv(analytic, "cece_met", *bad)) == 2
    assert "regdecomp 1 x 2 must equal the PET count per tile 4" in caplog.text


def test_hours_shortens_the_run_to_part_of_the_manifests_clock(
    analytic: dict[str, Path], caplog: pytest.LogCaptureFixture
) -> None:
    # a CI-length run on a day's data: the driver reads run_hours:, the manifest and the set are unchanged
    assert sw.main(rung_argv(analytic, "met_catchem")) == 0
    assert "run_hours" not in prototype_keys(analytic["out"])
    assert sw.main(rung_argv(analytic, "met_catchem", "--hours", "2")) == 0
    assert prototype_keys(analytic["out"])["run_hours"] == "2"
    # the whole clock is allowed, more is not: the data ends there
    assert sw.main(rung_argv(analytic, "met_catchem", "--hours", "24")) == 0
    with caplog.at_level(logging.ERROR, logger=log.ROOT_NAME):
        assert sw.main(rung_argv(analytic, "met_catchem", "--hours", "25")) == 1
        assert (
            "--hours 25 is longer than the manifest's clock (24 hours)" in caplog.text
        )
        assert sw.main(rung_argv(analytic, "met_catchem", "--hours", "0")) == 2
        assert "greater than or equal to 1" in caplog.text


def test_ccpp_block_size_splits_the_hosts_run_phase(
    analytic: dict[str, Path], caplog: pytest.LogCaptureFixture
) -> None:
    optics_tables(analytic)
    # the host's default is the fork's: each group once over all of a PET's columns, so no key is written
    assert sw.main(rung_argv(analytic, "met_catchem_ccpp")) == 0
    assert "ccpp_block_size" not in prototype_keys(analytic["out"])
    args = rung_argv(analytic, "met_catchem_ccpp", "--ccpp-block-size", "500")
    assert sw.main(args) == 0
    assert prototype_keys(analytic["out"])["ccpp_block_size"] == "500"
    # the staged directory is still the set: the key is the driver's, after the delimiter
    assert sw.main([*args, "--verify"]) == 0
    with caplog.at_level(logging.ERROR, logger=log.ROOT_NAME):
        args = rung_argv(analytic, "met_catchem_ccpp", "--ccpp-block-size", "0")
        assert sw.main(args) == 2
        assert "greater than or equal to 1" in caplog.text
        # a rung whose processes the cap runs has no host to block
        args = rung_argv(analytic, "met_catchem", "--ccpp-block-size", "500")
        assert sw.main(args) == 2
    assert "--ccpp-block-size needs a rung with a ccpp_suite" in caplog.text


def test_the_run_hours_fault_asks_for_more_than_the_clock(
    analytic: dict[str, Path], caplog: pytest.LogCaptureFixture
) -> None:
    # the driver's own check: staging refuses --hours 25, the fault writes it anyway
    assert sw.main(rung_argv(analytic, "met_catchem", "--fault", "run_hours")) == 0
    assert prototype_keys(analytic["out"])["run_hours"] == "25"
    with caplog.at_level(logging.ERROR, logger=log.ROOT_NAME):
        args = rung_argv(
            analytic, "met_catchem", "--fault", "run_hours", "--hours", "2"
        )
        assert sw.main(args) == 2
    assert (
        "fault run_hours sets the run length; it does not take --hours" in caplog.text
    )


def test_the_unknown_suite_fault_names_a_suite_that_is_not_compiled_in(
    analytic: dict[str, Path], caplog: pytest.LogCaptureFixture
) -> None:
    optics_tables(analytic)
    assert (
        sw.main(rung_argv(analytic, "met_catchem_ccpp", "--fault", "unknown_suite"))
        == 0
    )
    assert prototype_keys(analytic["out"])["ccpp_suite"] == "met_catchem_ccpp_unknown"
    # the rest of the run directory is the rung's
    assert (analytic["out"] / "CATChem_new_config.yml").is_file()
    with caplog.at_level(logging.ERROR, logger=log.ROOT_NAME):
        args = rung_argv(analytic, "met_catchem_removal", "--fault", "unknown_suite")
        assert sw.main(args) == 2
    assert "fault unknown_suite needs a rung with a ccpp_suite" in caplog.text


def test_the_two_faults_change_the_driver_configuration_only(
    analytic: dict[str, Path], caplog: pytest.LogCaptureFixture
) -> None:
    assert sw.main(rung_argv(analytic, "cece_met", "--fault", "component_order")) == 0
    text = (analytic["out"] / "ufs.configure").read_text()
    assert "EARTH_component_list: CECE ATM\n" in text
    assert "    ATM phase1\n    CECE\n    ATM phase2\n" in text
    assert sw.main(rung_argv(analytic, "cece_met", "--fault", "phase_order")) == 0
    text = (analytic["out"] / "ufs.configure").read_text()
    assert "EARTH_component_list: ATM CECE\n" in text
    assert "    ATM phase2\n    CECE\n    ATM phase1\n" in text
    # such a directory is not the set: it is not verified, and verifying it anyway names the difference
    with caplog.at_level(logging.ERROR, logger=log.ROOT_NAME):
        args = rung_argv(analytic, "cece_met", "--fault", "phase_order", "--verify")
        assert sw.main(args) == 2
        assert "--verify does not take --fault" in caplog.text
        assert sw.main(rung_argv(analytic, "cece_met", "--verify")) == 1
        assert "does not start with the filled ufs.configure.atm_cece.IN" in caplog.text
        # a fault needs the component it misplaces
        args = rung_argv(analytic, "met_catchem", "--fault", "component_order")
        assert sw.main(args) == 2
        assert "fault component_order needs CECE" in caplog.text


def rung_request(
    analytic: dict[str, Path], name: str, **changes: object
) -> sw.StageRequest:
    spec = LADDER.rung(name)
    return sw.StageRequest.model_validate(
        {
            "rung": spec,
            "driver": LADDER.driver_for(spec),
            "config_set": generated(analytic, name),
            "out": analytic["out"],
            "manifest": analytic["manifest"],
            "pets": 6,
            "prototype": spec.prototype,
            "data_root": analytic["root"],
        }
        | changes
    )


def test_a_hosted_import_is_a_manifest_variable_the_set_exports(
    analytic: dict[str, Path],
) -> None:
    spec = LADDER.rung("cece_met")
    unknown = spec.model_copy(update={"hosted_imports": ["ship/NO"]})
    with pytest.raises(
        sw.StageError, match="ship/NO is not a variable of the manifest"
    ):
        sw.stage(rung_request(analytic, "cece_met", rung=unknown))
    # a variable of the manifest that this set's cece.yaml leaves out
    absent = spec.model_copy(update={"hosted_imports": ["anthro/SO2"]})
    with pytest.raises(
        sw.StageError,
        match=r"anthro/SO2: extemis_anthro_SO2 is not an export of the set's cece\.yaml",
    ):
        sw.stage(rung_request(analytic, "cece_met", rung=absent))
    assert not analytic["out"].exists()


def test_only_relative_data_paths_are_linked(analytic: dict[str, Path]) -> None:
    changed = analytic["root"] / "changed"
    shutil.copytree(generated(analytic, "cece_met"), changed)
    cece = changed / "cece.yaml"
    cece.write_text(cece.read_text().replace("inventories/anthro.nc", "/abs/anthro.nc"))
    assert rung_request(analytic, "cece_met", config_set=changed).links == {}
    cece.write_text(cece.read_text().replace("/abs/anthro.nc", "anthro.nc"))
    assert rung_request(analytic, "cece_met", config_set=changed).links == {}
    cece.write_text("driver: 1\n")
    with pytest.raises(sw.StageError, match="is not a CECE configuration"):
        sw.stage(rung_request(analytic, "cece_met", config_set=changed))


def test_a_missing_data_directory_is_refused_by_name(analytic: dict[str, Path]) -> None:
    (analytic["manifest"].parent / "inventories").rmdir()
    with pytest.raises(sw.StageError, match=r"inventories directory .* does not exist"):
        sw.stage(rung_request(analytic, "cece_met"))


def test_an_unreadable_manifest_or_ladder_is_reported(
    analytic: dict[str, Path], caplog: pytest.LogCaptureFixture
) -> None:
    args = rung_argv(analytic, "met_catchem")
    with caplog.at_level(logging.ERROR, logger=log.ROOT_NAME):
        assert sw.main(["--rung", "atm_only", *args[2:]]) == 2
        assert "no rung 'atm_only'" in caplog.text
        assert sw.main([*args, "--ladder", str(analytic["root"] / "none.yaml")]) == 2
        assert "none.yaml" in caplog.text
        analytic["manifest"].write_text("clock: {}\n")
        assert sw.main(args) == 1
        assert f"manifest {analytic['manifest']}" in caplog.text


def test_the_realistic_rung_links_extdata_and_needs_its_daily_files(
    realistic_data: Path, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    inputs = {"manifest": realistic_data, "root": tmp_path, "out": tmp_path / "run"}
    rung = "cece_met_catchem_realistic"
    assert sw.main(rung_argv(inputs, rung)) == 0
    run = inputs["out"]
    assert [p.name for p in run.iterdir() if p.is_symlink()] == ["ExtData"]
    assert (run / "ExtData").resolve() == (realistic_data.parent / "ExtData").resolve()
    rows = hosted_table(run)
    assert [row.split()[:3] for row in rows] == [
        ["extemis_anthro1_SO2", "anthro1", "SO2"],
        ["extemis_dust_sep", "dust", "sep"],
    ]
    # a daily series is hosted by its date-token pattern, one token
    assert rows[0].endswith("CEDS/v2019/%y4/CEDS.2019.emis.%y4%m2%d2.nc")
    assert sw.main(rung_argv(inputs, rung, "--verify")) == 0
    # CECE expands the pattern at run time: a day the run needs must be there before it starts
    (
        tmp_path
        / "data/C48_realistic/ExtData/QFED/2021/03/qfed2.emis_so2.006.20210324.nc4"
    ).unlink()
    with caplog.at_level(logging.ERROR, logger=log.ROOT_NAME):
        assert sw.main(rung_argv(inputs, rung)) == 1
    assert "20210324" in caplog.text
    assert "daily file" in caplog.text


def test_the_all_exports_rung_hosts_every_export_with_cece_first(
    realistic_data: Path, tmp_path: Path
) -> None:
    inputs = {"manifest": realistic_data, "root": tmp_path, "out": tmp_path / "run"}
    rung = "cece_met_all"
    assert sw.main(rung_argv(inputs, rung)) == 0
    run = inputs["out"]
    text = (run / "ufs.configure").read_text()
    # the named driver's sequence, with its own connector line
    assert "    CECE\n    CECE -> ATM\n    ATM phase1\n    ATM phase2\n" in text
    assert "EARTH_component_list: ATM CECE\n" in text
    # every export of the set's cece.yaml is hosted, in the manifest's order
    rows = hosted_table(run)
    assert len(rows) == 33
    assert rows[0].split()[:3] == [
        "extemis_so2_aviation_lto_so2_aviation",
        "so2_aviation_lto",
        "so2_aviation",
    ]
    assert rows[-1].split()[:3] == ["extemis_dust_uthres", "dust", "uthres"]
    assert len({row.split()[0] for row in rows}) == 33
    # MET treats the coupler as UFSATM does
    assert prototype_keys(run)["met_fv3_like"] == "true"
    assert sw.main(rung_argv(inputs, rung, "--verify")) == 0
    # the other rungs do not ask for it
    assert sw.main(rung_argv(inputs, "cece_met_catchem_realistic")) == 0
    assert "met_fv3_like" not in prototype_keys(run)


def test_the_late_provider_fault_runs_cece_after_phase1(
    realistic_data: Path, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    # the time check's failure case: CECE's exports reach ATM after phase1 has looked at them
    inputs = {"manifest": realistic_data, "root": tmp_path, "out": tmp_path / "run"}
    assert sw.main(rung_argv(inputs, "cece_met_all", "--fault", "late_provider")) == 0
    text = (inputs["out"] / "ufs.configure").read_text()
    assert "    ATM phase1\n    CECE\n    CECE -> ATM\n    ATM phase2\n" in text
    with caplog.at_level(logging.ERROR, logger=log.ROOT_NAME):
        args = rung_argv(
            inputs, "cece_met_catchem_realistic", "--fault", "late_provider"
        )
        assert sw.main(args) == 2
    assert (
        "fault late_provider needs a run sequence that starts with CECE" in caplog.text
    )


def test_the_ccpp_emission_rung_is_staged_with_its_suite_and_every_export_hosted(
    analytic: dict[str, Path],
) -> None:
    # issue 30, step 7: CECE first, MET the CCPP host and the host of all 20 exports of the analytic set
    assert sw.main(rung_argv(analytic, "cece_met_catchem_ccpp")) == 0
    run = analytic["out"]
    text = (run / "ufs.configure").read_text()
    assert "EARTH_component_list: ATM CECE\n" in text
    assert "    CECE\n    CECE -> ATM\n    ATM phase1\n    ATM phase2\n" in text
    keys = prototype_keys(run)
    assert keys["prototype"] == "cece_met_catchem_ccpp"
    assert keys["ccpp_suite"] == "cece_met_catchem_ccpp"
    rows = hosted_table(run)
    assert len(rows) == 20
    assert rows[0].split()[:3] == ["extemis_anthro_NO", "anthro", "NO"]
    # the set's files and the species file CATChem's context reads; no field mapping (the cap's table)
    for name in ("cece.yaml", "CATChem_new_config.yml", "CATChem_emission.yml"):
        assert (run / name).is_file(), name
    assert (run / "CATChem_species.yml").is_file()
    assert not (run / "CATChem_field_mapping.yml").exists()
    assert sw.main(rung_argv(analytic, "cece_met_catchem_ccpp", "--verify")) == 0


def test_the_unhosted_import_fault_leaves_one_field_out_of_the_list(
    analytic: dict[str, Path], caplog: pytest.LogCaptureFixture
) -> None:
    # the emission list's failure case: a field the emission configuration applies that MET does not host,
    # so the list the scheme is given lacks it
    args = rung_argv(analytic, "cece_met_catchem_ccpp", "--fault", "unhosted_import")
    assert sw.main(args) == 0
    rows = hosted_table(analytic["out"])
    assert len(rows) == 19
    assert "extemis_anthro_NO" not in {row.split()[0] for row in rows}
    assert rows[0].split()[:3] == ["extemis_anthro_SO2", "anthro", "SO2"]
    # only a rung whose emissions go through CCPP has a list
    with caplog.at_level(logging.ERROR, logger=log.ROOT_NAME):
        assert (
            sw.main(
                rung_argv(analytic, "cece_met_catchem", "--fault", "unhosted_import")
            )
            == 2
        )
    assert (
        "fault unhosted_import needs a rung with extemis on the ccpp pathway"
        in caplog.text
    )


def file_fed_ladder(root: Path) -> Path:
    """The ladder with met_catchem running extemis: without CECE that is CATChem's own readers (the file path)."""
    doc = yaml.safe_load((REPO_ROOT / "tools/defaults/ladder.yaml").read_text())
    doc["rungs"]["met_catchem"]["pathways"]["extemis"] = "nuopc"
    path = root / "ladder.yaml"
    path.write_text(yaml.safe_dump(doc, sort_keys=False))
    return path


def test_a_file_fed_catchem_set_gets_its_inventories_linked(
    analytic: dict[str, Path],
) -> None:
    """Without CECE the data paths are the science config's: CATChem opens them relative to the run directory."""
    ladder = file_fed_ladder(analytic["root"])
    config_set = analytic["root"] / "gen" / "file_fed"
    args = ["--rung", "met_catchem", "--ladder", str(ladder), "--catchem-source-files"]
    args += ["--manifest", str(analytic["manifest"]), "--out", str(config_set)]
    assert gc.main([*args, "--data-root", str(analytic["root"])]) == 0
    science = yaml.safe_load((config_set / "CATChem_new_config.yml").read_text())
    assert (
        science["processes"]["extemis"]["anthro"]["source_file"]
        == "inventories/anthro.nc"
    )
    stage = ["--rung", "met_catchem", "--ladder", str(ladder), "--set", str(config_set)]
    stage += ["--out", str(analytic["out"]), "--manifest", str(analytic["manifest"])]
    stage += ["--data-root", str(analytic["root"])]
    assert sw.main(stage) == 0
    run = analytic["out"]
    assert [p.name for p in run.iterdir() if p.is_symlink()] == ["inventories"]
    assert (run / "inventories").resolve() == (
        analytic["manifest"].parent / "inventories"
    ).resolve()
    assert sw.main([*stage, "--verify"]) == 0
    # the directory the science config reads from must be there, as for a cece.yaml
    (analytic["manifest"].parent / "inventories").rmdir()
    assert sw.main(stage) == 1


def test_the_extdata_override_is_where_the_daily_files_are_looked_for(
    realistic_data: Path, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """--extdata is the directory the run reads through its link: the daily files and MET's hosted files are its."""
    inputs = {"manifest": realistic_data, "root": tmp_path, "out": tmp_path / "run"}
    rung = "cece_met_catchem_realistic"
    original = realistic_data.parent / "ExtData"
    override = tmp_path / "elsewhere" / "ExtData"
    shutil.copytree(original, override)
    day = "QFED/2021/03/qfed2.emis_so2.006.20210324.nc4"
    extra = ("--extdata", str(override))
    # complete override, incomplete original: the run reads the override
    (original / day).unlink()
    assert sw.main(rung_argv(inputs, rung, *extra)) == 0
    run = inputs["out"]
    assert (run / "ExtData").resolve() == override.resolve()
    rows = hosted_table(run)
    assert all(str(override.resolve()) in row for row in rows)
    assert sw.main(rung_argv(inputs, rung, *extra, "--verify")) == 0
    # incomplete override, complete original: refused, by the override's path
    shutil.copy(override / day, original / day)
    (override / day).unlink()
    with caplog.at_level(logging.ERROR, logger=log.ROOT_NAME):
        assert sw.main(rung_argv(inputs, rung, *extra)) == 1
    assert f"daily file {(override / day).resolve()}" in caplog.text
    # without the option the manifest's own directory is read, as before
    assert sw.main(rung_argv(inputs, rung)) == 0
    assert all(str(original.resolve()) in row for row in hosted_table(inputs["out"]))


def test_the_extdata_override_leaves_files_outside_extdata_alone(
    analytic: dict[str, Path],
) -> None:
    # the analytic inventories are not under ExtData: MET's hosted file is the manifest's own
    request = rung_request(analytic, "cece_met", extdata=analytic["root"] / "elsewhere")
    inventory = (analytic["manifest"].parent / "inventories" / "anthro.nc").resolve()
    assert sw.staged_path(request, Path("data/C48/inventories/anthro.nc")) == inventory
    assert [row.file for row in sw.hosted_rows(request)] == [inventory]


def test_a_changed_or_missing_dictionary_is_reported(inputs: dict[str, Path]) -> None:
    """fd.yaml is written by staging (the base dictionary and the set's fragment), so --verify compares it too."""
    sw.stage(request(inputs))
    dictionary = inputs["out"] / "fd.yaml"
    assert sw.differences(request(inputs)) == []
    with dictionary.open("a") as stream:
        stream.write("# edited after staging\n")
    assert sw.differences(request(inputs)) == [
        "fd.yaml differs from the base dictionary with the set's fd_extemis.yaml"
    ]
    dictionary.unlink()
    assert sw.differences(request(inputs)) == [
        "fd.yaml is missing from the run directory"
    ]
    assert sw.main(argv(inputs, "--verify")) == 1


def test_a_set_without_a_fragment_is_verified_against_the_base_dictionary(
    analytic: dict[str, Path],
) -> None:
    assert sw.main(rung_argv(analytic, "met_catchem")) == 0
    dictionary = analytic["out"] / "fd.yaml"
    dictionary.write_text(dictionary.read_text() + "# edited\n")
    assert sw.differences(rung_request(analytic, "met_catchem")) == [
        "fd.yaml differs from the base dictionary"
    ]


def test_only_the_daily_files_the_set_reads_are_required(
    realistic_data: Path, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A set that reads one static inventory does not need the daily series of the manifest's other categories."""
    doc = yaml.safe_load((REPO_ROOT / "tools/defaults/ladder.yaml").read_text())
    doc["rungs"]["cece_met"] |= {
        "category_defaults": "tools/defaults/gen_configs_realistic.yaml",
        "cece": {"only": ["dust/sep"], "nz": 1},
        "hosted_imports": ["dust/sep"],
    }
    ladder = tmp_path / "ladder.yaml"
    ladder.write_text(yaml.safe_dump(doc, sort_keys=False))
    config_set = tmp_path / "gen" / "dust_only"
    common = ["--rung", "cece_met", "--ladder", str(ladder)]
    common += ["--manifest", str(realistic_data), "--data-root", str(tmp_path)]
    assert gc.main([*common, "--out", str(config_set)]) == 0
    streams = yaml.safe_load((config_set / "cece.yaml").read_text())["cece_data"][
        "streams"
    ]
    assert [s["file"] for s in streams] == [
        "ExtData/dust/FENGSHA_2022_NESDIS_inputs_10km_v3.2.nc"
    ]
    extdata = realistic_data.parent / "ExtData"
    shutil.rmtree(extdata / "QFED")
    shutil.rmtree(extdata / "CEDS")
    stage = [*common, "--set", str(config_set), "--out", str(tmp_path / "run")]
    assert sw.main(stage) == 0
    assert sw.main([*stage, "--verify"]) == 0
    # the realistic rung reads them, and still needs every day
    inputs = {"manifest": realistic_data, "root": tmp_path, "out": tmp_path / "run2"}
    with caplog.at_level(logging.ERROR, logger=log.ROOT_NAME):
        assert sw.main(rung_argv(inputs, "cece_met_catchem_realistic")) == 1
    assert "daily file" in caplog.text
