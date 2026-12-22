"""The driver template of a component list and the field dictionary the generator and the staging emit."""

import inspect
from pathlib import Path

import pydantic
import pytest
import yaml

from tools import driver_config as dc
from tools import ladder as ld
from tools import manifest as mf
from tools.settings import get_settings

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURE = Path(__file__).parent / "fixtures" / "ufs.configure.atmaero.IN"


@pytest.fixture
def manifest() -> mf.Manifest:
    return mf.default_manifest(
        resolution="C48", out_dir=Path("data/C48"), command="test"
    )


def drivers() -> dict[str, ld.DriverSpec]:
    ladder = ld.Ladder.from_yaml(REPO_ROOT / get_settings().ladder_file)
    return {d.template: d for d in ladder.drivers}


def test_every_field_of_every_model_has_a_description() -> None:
    models = [
        cls
        for _, cls in inspect.getmembers(dc, inspect.isclass)
        if issubclass(cls, pydantic.BaseModel) and cls is not pydantic.BaseModel
    ]
    assert len(models) >= 4
    for model in models:
        assert model.model_config.get("extra") == "forbid", model.__name__
        for name, field in model.model_fields.items():
            assert field.description, f"{model.__name__}.{name} has no description"


def test_the_atm_chm_template_is_the_weather_models_file() -> None:
    # tests/parm/ufs.configure.atmaero.IN of the ufs-weather-model, pinned as a fixture
    assert (
        dc.render_wm_driver(drivers()["ufs.configure.atmaero.IN"])
        == FIXTURE.read_text()
    )


def test_the_atm_template_is_the_weather_models_file() -> None:
    # tests/parm/ufs.configure.atm.IN of the ufs-weather-model, pinned as a fixture: the file the fork's
    # catchem_ccpp_control test runs (no time loop, `Diagnostic = 0` among ATM's attributes)
    assert (
        dc.render_wm_driver(drivers()["ufs.configure.atm.IN"])
        == FIXTURE.with_name("ufs.configure.atm.IN").read_text()
    )


def test_a_template_has_a_block_per_component_and_the_drivers_sequence() -> None:
    text = dc.render_wm_driver(drivers()["ufs.configure.atm_cece.IN"])
    assert "EARTH_component_list: ATM CECE\n" in text
    # a component's placeholders are its label in lower case, as in the weather model's file
    assert (
        "# CECE #\n"
        "CECE_model:                     @[cece_model]\n"
        "CECE_petlist_bounds:            @[cece_petlist_bounds]\n"
        "CECE_omp_num_threads:           @[cece_omp_num_threads]\n"
        "CECE_attributes::\n"
        "  Verbosity = 0\n"
        "::\n"
    ) in text
    assert "CHM" not in text
    assert text.endswith(
        "runSeq::\n  @@[coupling_interval_sec]\n    ATM phase1\n    CECE\n    ATM phase2\n  @\n::\n"
    )
    three = dc.render_wm_driver(drivers()["ufs.configure.atmaero_cece.IN"])
    assert three.index("# ATM #") < three.index("# CHM #") < three.index("# CECE #")
    # the weather model's sequence: the connector that feeds MET's hosted imports is the driver's to add
    assert "CECE -> ATM" not in three


def test_the_cece_first_template_carries_its_own_connector() -> None:
    # CECE before the atmosphere, so a host's phase1 reads this step's emissions (issue #30, step 4); the
    # connector line is the sequence's, where the other CECE templates leave it to the driver
    text = dc.render_wm_driver(drivers()["ufs.configure.atm_cece_first.IN"])
    assert "EARTH_component_list: ATM CECE\n" in text
    assert text.endswith(
        "runSeq::\n  @@[coupling_interval_sec]\n    CECE\n    CECE -> ATM\n    ATM phase1\n    ATM phase2\n  @\n::\n"
    )
    # the two ATM CECE templates differ in their sequence alone
    plain = dc.render_wm_driver(drivers()["ufs.configure.atm_cece.IN"])
    assert text.partition("runSeq::")[0] == plain.partition("runSeq::")[0]


def test_the_fragment_is_the_emission_entries(
    manifest: mf.Manifest, tmp_path: Path
) -> None:
    fragment = dc.emission_fragment(manifest)
    assert [e.standard_name for e in fragment.entries][:2] == [
        "extemis_anthro_NO",
        "extemis_anthro_SO2",
    ]
    assert len(fragment.entries) == 20
    assert {e.standard_name: e.canonical_units for e in fragment.entries}[
        "extemis_dust_clayfrac"
    ] == "1"
    path = tmp_path / "fd_extemis.yaml"
    fragment.to_yaml(path)
    doc = yaml.safe_load(path.read_text())
    assert list(doc) == ["field_dictionary"]
    assert doc["field_dictionary"]["entries"][0] == {
        "standard_name": "extemis_anthro_NO",
        "canonical_units": "kg m-2 s-1",
    }


def test_the_fragment_leaves_out_what_a_selection_does() -> None:
    manifest = mf.default_manifest(
        resolution="C48", out_dir=Path("data/C48"), command="test"
    )
    everything = {
        (name, variable)
        for name, category in manifest.categories.items()
        for variable in category.variables
    }
    fragment = dc.emission_fragment(
        manifest, without=frozenset(everything - {("anthro", "NO")})
    )
    assert [e.standard_name for e in fragment.entries] == ["extemis_anthro_NO"]


def test_the_base_dictionary_carries_the_default_emission_entries(
    manifest: mf.Manifest, tmp_path: Path
) -> None:
    """fd_protos.yaml has the default manifest's entries, so a run without a fragment still knows them."""
    base = dc.load_field_dictionary(REPO_ROOT / get_settings().base_field_dictionary)
    names = [e.standard_name for e in base.field_dictionary.entries]
    assert len([n for n in names if not n.startswith("extemis_")]) == 47
    assert [e.standard_name for e in dc.emission_fragment(manifest).entries] == [
        n for n in names if n.startswith("extemis_")
    ]
    alias = [e for e in base.field_dictionary.entries if e.alias]
    assert alias[0].standard_name == "ice_fraction_in_atm"
    path = tmp_path / "fd.yaml"
    base.to_yaml(path)
    doc = yaml.safe_load(path.read_text())
    assert doc["field_dictionary"]["version_number"] == 0.1
    assert "alias" not in doc["field_dictionary"]["entries"][0]
    assert dc.load_field_dictionary(path) == base


def test_a_hosted_import_is_one_row_of_the_met_table() -> None:
    row = dc.HostedImportRow(
        standard_name="extemis_anthro_SO2",
        category="anthro",
        variable="SO2",
        file=Path("/root/data/C48/inventories/anthro.nc"),
    )
    assert (
        row.render()
        == "extemis_anthro_SO2 anthro SO2 /root/data/C48/inventories/anthro.nc"
    )


def test_hosted_import_fields_must_be_single_tokens() -> None:
    with pytest.raises(pydantic.ValidationError, match="whitespace"):
        dc.HostedImportRow(
            standard_name="a b", category="anthro", variable="SO2", file=Path("/f.nc")
        )
