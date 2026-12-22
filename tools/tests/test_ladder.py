"""The ladder: the driver table, the rungs and their rules (tools/ladder.py, tools/defaults/ladder.yaml)."""

import inspect
from pathlib import Path

import pydantic
import pytest
import yaml

from tools import ladder as ld
from tools.settings import get_settings

REPO_ROOT = Path(__file__).resolve().parents[2]
LADDER = REPO_ROOT / "tools/defaults/ladder.yaml"
SIX = [
    "cece.yaml",
    "CATChem_new_config.yml",
    "CATChem_emission.yml",
    "CATChem_field_mapping.yml",
    "fd_extemis.yaml",
    "ufs.configure.atmaero_cece.IN",
]
CCPP_CECE = [
    "cece.yaml",
    "CATChem_new_config.yml",
    "CATChem_emission.yml",
    "fd_extemis.yaml",
    "ufs.configure.atm_cece_first.IN",
]
# The exact files of every rung's configuration set (issue #21).
SET_FILES = {
    "met_catchem": [
        "CATChem_new_config.yml",
        "CATChem_field_mapping.yml",
        "ufs.configure.atmaero.IN",
    ],
    "cece_met": ["cece.yaml", "fd_extemis.yaml", "ufs.configure.atm_cece.IN"],
    "cece_met_catchem": SIX,
    "cece_met_catchem_realistic": SIX,
    "catchem_cece_control": SIX,
    # the same four processes twice (issue #30): through the cap, and through CCPP with MET as the host
    "met_catchem_removal": [
        "CATChem_new_config.yml",
        "CATChem_field_mapping.yml",
        "ufs.configure.atmaero.IN",
    ],
    "met_catchem_ccpp": ["CATChem_new_config.yml", "ufs.configure.atm.IN"],
    # CECE before the atmosphere, every export hosted by MET (issue #30, step 4)
    "cece_met_all": ["cece.yaml", "fd_extemis.yaml", "ufs.configure.atm_cece_first.IN"],
    # CATChem through CCPP fed by CECE, no CHM (issue #30, step 7): no field mapping, the emission map stays
    "cece_met_catchem_ccpp": CCPP_CECE,
    "catchem_ccpp_cece_control": CCPP_CECE,
}
CCPP_ORDER = (
    "extemis",
    "seasalt",
    "dust",
    "wetdep",
    "settling",
    "drydep",
    "so4chem",
    "carbchem",
)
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
FOUR = ("seasalt", "wetdep", "settling", "drydep")


def doc() -> dict[str, object]:
    loaded = yaml.safe_load(LADDER.read_text())
    assert isinstance(loaded, dict)
    return loaded


def rung_doc(**changes: object) -> dict[str, object]:
    base: dict[str, object] = {
        "components": ["ATM", "CHM", "CECE"],
        "prototype": "p",
        "category_defaults": "tools/defaults/gen_configs.yaml",
        "pathways": {"seasalt": "nuopc", "extemis": "nuopc"},
    }
    return base | changes


def driver_doc(**changes: object) -> dict[str, object]:
    base: dict[str, object] = {
        "components": ["ATM", "CHM"],
        "template": "t.IN",
        "run_sequence": ["ATM phase1", "ATM -> CHM", "CHM", "CHM -> ATM", "ATM phase2"],
    }
    return base | changes


def test_every_field_of_every_model_has_a_description() -> None:
    models = [
        cls
        for _, cls in inspect.getmembers(ld, inspect.isclass)
        if issubclass(cls, pydantic.BaseModel) and cls is not pydantic.BaseModel
    ]
    assert len(models) >= 5
    for model in models:
        assert model.model_config.get("extra") == "forbid", model.__name__
        for name, field in model.model_fields.items():
            assert field.description, f"{model.__name__}.{name} has no description"


def test_the_checked_in_ladder_is_these_rungs() -> None:
    assert get_settings().ladder_file == Path("tools/defaults/ladder.yaml")
    ladder = ld.Ladder.from_yaml(LADDER)
    assert list(ladder.rungs) == list(SET_FILES)
    assert [d.components for d in ladder.drivers] == [
        ["ATM", "CHM"],
        ["ATM", "CECE"],
        ["ATM", "CHM", "CECE"],
        ["ATM"],
        ["ATM", "CECE"],
    ]
    assert [d.name for d in ladder.drivers] == [
        None,
        None,
        None,
        None,
        "atm_cece_first",
    ]
    # every path a rung names exists in the repository
    for name, rung in ladder.rungs.items():
        assert (REPO_ROOT / rung.category_defaults).is_file(), name
        if rung.catchem_base_config is not None:
            assert (REPO_ROOT / rung.catchem_base_config).is_file(), name
        if rung.checked_in is not None:
            assert (REPO_ROOT / rung.checked_in).is_dir(), name
            # cmake/wm_config_set.cmake finds a rung's hard copy by this convention.
            assert rung.checked_in == Path("configs/wm") / name
    assert [n for n, r in ladder.rungs.items() if r.checked_in] == [
        "catchem_cece_control",
        "catchem_ccpp_cece_control",
    ]


@pytest.mark.parametrize("name", list(SET_FILES))
def test_each_rung_has_exactly_its_files(name: str) -> None:
    ladder = ld.Ladder.from_yaml(LADDER)
    rung = ladder.rung(name)
    assert ld.set_files(rung, ladder.driver_for(rung)) == SET_FILES[name]


def test_the_pathways_of_every_rung() -> None:
    ladder = ld.Ladder.from_yaml(LADDER)
    pathways = {
        name: {p: str(v) for p, v in rung.pathways.items()}
        for name, rung in ladder.rungs.items()
    }
    three = {"seasalt": "nuopc", "extemis": "nuopc"}
    assert pathways == {
        "met_catchem": {"seasalt": "nuopc", "extemis": "off"},
        "cece_met": {},
        "cece_met_catchem": three,
        "cece_met_catchem_realistic": three,
        "catchem_cece_control": dict.fromkeys(EIGHT, "nuopc"),
        "met_catchem_removal": {
            p: "nuopc" if p in FOUR else "off"
            for p in ld.Ladder.from_yaml(LADDER).rung("met_catchem_removal").pathways
        },
        "met_catchem_ccpp": {
            p: "ccpp" if p in FOUR else "off"
            for p in ld.Ladder.from_yaml(LADDER).rung("met_catchem_ccpp").pathways
        },
        "cece_met_all": {},
        "cece_met_catchem_ccpp": {"extemis": "ccpp", "seasalt": "ccpp"},
        "catchem_ccpp_cece_control": dict.fromkeys(CCPP_ORDER, "ccpp"),
    }
    # the two comparison rungs name the production config's eight processes and run the same four
    for name in ("met_catchem_removal", "met_catchem_ccpp"):
        rung = ladder.rung(name)
        assert sorted(rung.pathways) == sorted(EIGHT), name
        assert [p for p in rung.pathways if rung.runs(p)] == list(FOUR), name
    assert ladder.rung("met_catchem_removal").process_pathway is ld.Pathway.NUOPC
    assert ladder.rung("met_catchem_removal").ccpp_processes == []
    # the suite's scheme order is the order of the rung's ccpp processes: the fork's (bbakernoaa/fv3atm)
    assert ladder.rung("met_catchem_ccpp").ccpp_processes == list(FOUR)
    assert ladder.rung("met_catchem_ccpp").process_pathway is ld.Pathway.CCPP
    assert ladder.rung("cece_met").process_pathway is ld.Pathway.OFF
    met_catchem = ladder.rung("met_catchem")
    assert met_catchem.runs("seasalt")
    assert not met_catchem.runs("extemis")
    # a process the rung does not name is off
    assert not ladder.rung("cece_met").runs("seasalt")
    assert ladder.rung("cece_met").hosted_among([]) == [("anthro", "NO")]
    assert ladder.rung("cece_met_catchem_realistic").hosted_among([]) == [
        ("anthro1", "SO2"),
        ("dust", "sep"),
    ]


def test_an_unknown_rung_is_named_with_the_ones_there_are() -> None:
    ladder = ld.Ladder.from_yaml(LADDER)
    with pytest.raises(
        ld.LadderError, match=r"no rung 'atm_only'.*met_catchem, cece_met"
    ):
        ladder.rung("atm_only")


def test_a_component_list_without_a_driver_is_refused_by_name() -> None:
    changed = doc()
    rungs = changed["rungs"]
    assert isinstance(rungs, dict)
    rungs["chm_cece"] = rung_doc(components=["CHM", "CECE"])
    with pytest.raises(
        pydantic.ValidationError,
        match="rung chm_cece: no driver template for the component list CHM CECE",
    ):
        ld.Ladder.model_validate(changed)


def test_the_driver_table_names_each_list_and_template_once() -> None:
    changed = doc()
    drivers = changed["drivers"]
    assert isinstance(drivers, list)
    with pytest.raises(pydantic.ValidationError, match="ATM CHM more than once"):
        ld.Ladder.model_validate(changed | {"drivers": [*drivers, drivers[0]]})
    twin = dict(drivers[1], template=drivers[0]["template"])
    with pytest.raises(pydantic.ValidationError, match="a template more than once"):
        ld.Ladder.model_validate(changed | {"drivers": [drivers[0], twin, drivers[2]]})


def test_a_rung_may_name_its_driver() -> None:
    # two rows for ATM CECE: the unnamed one is the list's, the named one is taken by `driver:`
    ladder = ld.Ladder.from_yaml(LADDER)
    first = ladder.driver_for(ladder.rung("cece_met_all"))
    assert first.name == "atm_cece_first"
    assert first.template == "ufs.configure.atm_cece_first.IN"
    assert first.run_sequence == ["CECE", "CECE -> ATM", "ATM phase1", "ATM phase2"]
    plain = ladder.driver_for(ladder.rung("cece_met"))
    assert plain.name is None
    assert plain.run_sequence == ["ATM phase1", "CECE", "ATM phase2"]


def test_a_named_driver_is_found_by_its_name_alone() -> None:
    changed = doc()
    drivers = changed["drivers"]
    rungs = changed["rungs"]
    assert isinstance(drivers, list)
    assert isinstance(rungs, dict)
    named = drivers[-1]
    assert named["name"] == "atm_cece_first"
    twice = changed | {"drivers": [*drivers, dict(named, template="other.IN")]}
    with pytest.raises(
        pydantic.ValidationError, match="drivers name atm_cece_first more than once"
    ):
        ld.Ladder.model_validate(twice)
    unknown = rung_doc(components=["ATM", "CECE"], pathways={}, driver="atm_first")
    with pytest.raises(
        pydantic.ValidationError,
        match=r"rung r: no driver named atm_first \(drivers names atm_cece_first\)",
    ):
        ld.Ladder.model_validate(changed | {"rungs": rungs | {"r": unknown}})
    other_list = rung_doc(driver="atm_cece_first")
    with pytest.raises(
        pydantic.ValidationError,
        match="rung r: driver atm_cece_first is for the components ATM CECE, the rung has ATM CHM CECE",
    ):
        ld.Ladder.model_validate(changed | {"rungs": rungs | {"r": other_list}})
    # a list whose only rows are named has no row for a rung that names none
    only_named = [
        d for d in drivers if d is named or d["components"] != ["ATM", "CECE"]
    ]
    with pytest.raises(
        pydantic.ValidationError,
        match="rung cece_met: no driver template for the component list ATM CECE",
    ):
        ld.Ladder.model_validate(changed | {"drivers": only_named})


def test_all_hosts_every_export() -> None:
    ladder = ld.Ladder.from_yaml(LADDER)
    exported = [("anthro1", "SO2"), ("dust", "sep")]
    everything = ladder.rung("cece_met_all")
    assert everything.hosted_imports == "all"
    assert everything.hosted_among(exported) == exported
    # a list is the list, whatever is exported (staging and the generator check it against the exports)
    assert ladder.rung("cece_met").hosted_among(exported) == [("anthro", "NO")]
    assert ladder.rung("met_catchem").hosted_among(exported) == []
    with pytest.raises(pydantic.ValidationError, match="hosted_imports"):
        ld.Rung.model_validate(
            rung_doc(components=["ATM", "CECE"], pathways={}, hosted_imports="some")
        )
    with pytest.raises(pydantic.ValidationError, match="hosted_imports need CECE"):
        ld.Rung.model_validate(
            rung_doc(
                components=["ATM", "CHM"],
                pathways={"seasalt": "nuopc"},
                hosted_imports="all",
            )
        )


def test_the_ccpp_rungs_fed_by_cece() -> None:
    # issue 30, step 7: `ATM CECE` on the CECE-first driver, every export hosted (the emission scheme reads the
    # host's list, which MET fills from its hosted imports), the emissions first in the suite
    ladder = ld.Ladder.from_yaml(LADDER)
    for name in ("cece_met_catchem_ccpp", "catchem_ccpp_cece_control"):
        rung = ladder.rung(name)
        assert rung.components == ["ATM", "CECE"], name
        assert rung.driver == "atm_cece_first", name
        assert rung.hosted_imports == "all", name
        assert rung.ccpp_suite == name, name
        assert rung.ccpp_processes[0] == "extemis", name
        assert rung.process_pathway is ld.Pathway.CCPP, name
    assert ladder.rung("catchem_ccpp_cece_control").ccpp_processes == list(CCPP_ORDER)
    # the counterparts under the cap: the same inventories and, for the control set, the same base config
    for ccpp, cap in (
        ("cece_met_catchem_ccpp", "cece_met_catchem"),
        ("catchem_ccpp_cece_control", "catchem_cece_control"),
    ):
        assert ladder.rung(ccpp).category_defaults == ladder.rung(cap).category_defaults
        assert (
            ladder.rung(ccpp).catchem_base_config
            == ladder.rung(cap).catchem_base_config
        )
        assert {p for p in ladder.rung(ccpp).pathways if ladder.rung(ccpp).runs(p)} == {
            p for p in ladder.rung(cap).pathways if ladder.rung(cap).runs(p)
        }


def test_emissions_through_ccpp_need_every_export_hosted() -> None:
    # the scheme stops by name at a configured field the host's list lacks, and the list is the hosted imports
    ccpp = {
        "components": ["ATM", "CECE"],
        "pathways": {"extemis": "ccpp", "seasalt": "ccpp"},
        "ccpp_suite": "s",
    }
    assert ld.Rung.model_validate(rung_doc(**ccpp, hosted_imports="all")).runs(
        "extemis"
    )
    for hosted in ([], ["anthro/SO2"]):
        with pytest.raises(
            pydantic.ValidationError,
            match="extemis on the ccpp pathway needs hosted_imports: all",
        ):
            ld.Rung.model_validate(rung_doc(**ccpp, hosted_imports=hosted))
    with pytest.raises(pydantic.ValidationError, match="needs CECE in components"):
        ld.Rung.model_validate(
            rung_doc(
                components=["ATM"],
                pathways={"extemis": "ccpp", "seasalt": "ccpp"},
                ccpp_suite="s",
            )
        )


def test_fv3_like_is_mets_switch() -> None:
    # MET treats its coupler fields as UFSATM does; only cece_met_all asks for it without a suite
    ladder = ld.Ladder.from_yaml(LADDER)
    assert [name for name, rung in ladder.rungs.items() if rung.fv3_like] == [
        "cece_met_all"
    ]
    with pytest.raises(pydantic.ValidationError, match="fv3_like needs ATM"):
        ld.Rung.model_validate(
            rung_doc(components=["CHM", "CECE"], pathways={}, fv3_like=True)
        )


def test_a_ccpp_rung_has_met_as_its_host_and_no_chm() -> None:
    rung = ld.Rung.model_validate(
        rung_doc(
            components=["ATM"],
            pathways={"seasalt": "ccpp", "extemis": "off"},
            ccpp_suite="s",
        )
    )
    assert rung.runs("seasalt")
    assert not rung.runs("extemis")
    assert rung.ccpp_processes == ["seasalt"]
    assert rung.process_pathway is ld.Pathway.CCPP
    # the science config can be the production file without CHM, when the processes run through CCPP
    ld.Rung.model_validate(
        rung_doc(
            components=["ATM"],
            pathways={"seasalt": "ccpp"},
            catchem_base_config="c.yml",
            ccpp_suite="s",
        )
    )
    # CECE beside the host is fine (the second prototype)
    ld.Rung.model_validate(
        rung_doc(
            components=["ATM", "CECE"], pathways={"seasalt": "ccpp"}, ccpp_suite="s"
        )
    )


def test_ccpp_beside_the_cap_is_refused_naming_the_hybrid_issue() -> None:
    # one host per run: the cap (CHM) or MET through CCPP
    for pathways in ({"seasalt": "ccpp"}, {"seasalt": "ccpp", "extemis": "nuopc"}):
        with pytest.raises(
            pydantic.ValidationError,
            match=r"process seasalt: the ccpp pathway runs in ATM without CHM .*\(.*#32\)",
        ):
            ld.Rung.model_validate(rung_doc(pathways=pathways, ccpp_suite="s"))


def test_a_ccpp_rung_names_its_suite() -> None:
    # suites are build inputs under capgen, so a rung names the one it runs; a rung without ccpp has none
    ccpp = {"components": ["ATM"], "pathways": {"seasalt": "ccpp"}}
    assert ld.Rung.model_validate(rung_doc(**ccpp, ccpp_suite="s")).ccpp_suite == "s"
    with pytest.raises(
        pydantic.ValidationError,
        match="ccpp_suite is required with a process on the ccpp pathway",
    ):
        ld.Rung.model_validate(rung_doc(**ccpp, ccpp_suite=None))
    with pytest.raises(
        pydantic.ValidationError,
        match="ccpp_suite s needs a process on the ccpp pathway",
    ):
        ld.Rung.model_validate(rung_doc(ccpp_suite="s"))
    assert (
        ld.Ladder.from_yaml(LADDER).rung("met_catchem_ccpp").ccpp_suite
        == "met_catchem_ccpp"
    )
    assert ld.Ladder.from_yaml(LADDER).rung("met_catchem_removal").ccpp_suite is None


def test_ccpp_needs_its_host() -> None:
    with pytest.raises(
        pydantic.ValidationError,
        match="process seasalt: the ccpp pathway needs ATM in components",
    ):
        ld.Rung.model_validate(
            rung_doc(components=["CECE"], pathways={"seasalt": "ccpp"}, ccpp_suite="s")
        )


def test_a_ccpp_rung_has_the_science_config_and_no_field_mapping() -> None:
    driver = ld.DriverSpec.model_validate(
        {
            "components": ["ATM"],
            "template": "t.IN",
            "run_sequence": ["ATM"],
            "time_loop": False,
        }
    )
    rung = ld.Rung.model_validate(
        rung_doc(
            components=["ATM"],
            pathways={"seasalt": "ccpp", "extemis": "off"},
            ccpp_suite="s",
        )
    )
    assert ld.set_files(rung, driver) == ["CATChem_new_config.yml", "t.IN"]
    # with the emissions on, the emission map too (the CCPP emission scheme reads it), and CECE's two files:
    # the scheme's fields are CECE's exports
    emitting = ld.Rung.model_validate(
        rung_doc(
            components=["ATM", "CECE"],
            pathways={"seasalt": "ccpp", "extemis": "ccpp"},
            ccpp_suite="s",
            hosted_imports="all",
        )
    )
    assert ld.set_files(emitting, driver) == [
        "cece.yaml",
        "CATChem_new_config.yml",
        "CATChem_emission.yml",
        "fd_extemis.yaml",
        "t.IN",
    ]


def test_a_nuopc_process_needs_chm() -> None:
    with pytest.raises(
        pydantic.ValidationError, match="process seasalt: the nuopc pathway needs CHM"
    ):
        ld.Rung.model_validate(
            rung_doc(components=["ATM", "CECE"], pathways={"seasalt": "nuopc"})
        )
    # off needs nothing
    ld.Rung.model_validate(
        rung_doc(components=["ATM", "CECE"], pathways={"seasalt": "off"})
    )


def test_a_bare_off_is_explained() -> None:
    # YAML 1.1 turns a bare off into false before the model sees it
    assert yaml.safe_load("extemis: off") == {"extemis": False}
    with pytest.raises(
        pydantic.ValidationError,
        match="pathway of extemis is the YAML boolean false: write 'off' in quotes",
    ):
        ld.Rung.model_validate(rung_doc(pathways={"extemis": False}))
    with pytest.raises(pydantic.ValidationError, match="pathways"):
        ld.Rung.model_validate(rung_doc(pathways=["seasalt"]))
    with pytest.raises(pydantic.ValidationError, match="'nuopc', 'ccpp' or 'off'"):
        ld.Rung.model_validate(rung_doc(pathways={"seasalt": "fortran"}))


def test_what_needs_a_component_says_so() -> None:
    no_cece = {"components": ["ATM", "CHM"], "pathways": {"seasalt": "nuopc"}}
    with pytest.raises(pydantic.ValidationError, match="hosted_imports need CECE"):
        ld.Rung.model_validate(rung_doc(**no_cece, hosted_imports=["anthro/NO"]))
    with pytest.raises(pydantic.ValidationError, match="a cece selection needs CECE"):
        ld.Rung.model_validate(rung_doc(**no_cece, cece={"nz": 1}))
    with pytest.raises(
        pydantic.ValidationError,
        match=r"catchem_base_config needs CHM in components .* or a process on the ccpp pathway",
    ):
        ld.Rung.model_validate(
            rung_doc(
                components=["ATM", "CECE"], pathways={}, catchem_base_config="c.yml"
            )
        )
    for doc in (
        rung_doc(components=["ATM", "CECE"], pathways={}, catchem_diagnostics=True),
        rung_doc(catchem_base_config="c.yml", catchem_diagnostics=False),
    ):
        with pytest.raises(pydantic.ValidationError, match="catchem_diagnostics"):
            ld.Rung.model_validate(doc)
    with pytest.raises(pydantic.ValidationError, match="not a <category>/<variable>"):
        ld.Rung.model_validate(rung_doc(hosted_imports=["anthroNO"]))
    with pytest.raises(pydantic.ValidationError, match="not a <category>/<variable>"):
        ld.Rung.model_validate(rung_doc(cece={"only": ["anthro NO"]}))
    assert ld.CeceSelection().only is None
    with pytest.raises(pydantic.ValidationError, match="greater than 0"):
        ld.CeceSelection(nz=0)


def test_labels_are_the_weather_models() -> None:
    # ufs.configure names the meteorology provider ATM and CATChem CHM; the old labels are refused
    assert ld.COMPONENT_MODELS == {"ATM": "proto_met", "CHM": "catchem", "CECE": "cece"}
    for old in ("MET", "CATCHEM"):
        with pytest.raises(pydantic.ValidationError, match="unknown components"):
            ld.DriverSpec.model_validate(driver_doc(components=["ATM", old]))
    with pytest.raises(pydantic.ValidationError, match="more than once"):
        ld.DriverSpec.model_validate(driver_doc(components=["ATM", "CHM", "CHM"]))


def test_cece_needs_its_grid_host_listed_before_it() -> None:
    # CECE takes its grid from ATM's tracer field (CECE_SetHostGeometry): the host realizes first.
    cece = ["ATM phase1", "CECE", "ATM phase2"]
    with pytest.raises(pydantic.ValidationError, match="ATM before CECE"):
        ld.DriverSpec.model_validate(
            driver_doc(components=["CECE", "ATM"], run_sequence=cece)
        )
    with pytest.raises(pydantic.ValidationError, match="ATM before CECE"):
        ld.DriverSpec.model_validate(
            driver_doc(components=["CECE"], run_sequence=["CECE"])
        )
    ok = ld.DriverSpec.model_validate(
        driver_doc(components=["ATM", "CECE"], run_sequence=cece)
    )
    assert ok.components == ["ATM", "CECE"]
    # a list without ATM and without CECE has neither rule
    ld.DriverSpec.model_validate(driver_doc(components=["CHM"], run_sequence=["CHM"]))


def test_run_sequence_lines_name_listed_components() -> None:
    with pytest.raises(pydantic.ValidationError, match="names a component outside"):
        ld.DriverSpec.model_validate(
            driver_doc(run_sequence=["ATM phase1", "CECE", "ATM phase2"])
        )
    with pytest.raises(pydantic.ValidationError, match="names a component outside"):
        ld.DriverSpec.model_validate(
            driver_doc(run_sequence=["ATM phase1", "CECE -> CHM", "ATM phase2"])
        )


def test_atm_runs_as_two_phases() -> None:
    # the provider has the weather model's run phases; a bare `ATM` line names a phase it does not have
    for sequence in (
        ["ATM", "ATM -> CHM", "CHM", "CHM -> ATM"],
        ["ATM phase1", "ATM -> CHM", "CHM", "CHM -> ATM"],
        ["ATM phase2", "CHM", "ATM phase1"],
    ):
        with pytest.raises(pydantic.ValidationError, match="ATM phase1"):
            ld.DriverSpec.model_validate(driver_doc(run_sequence=sequence))


def test_atm_alone_runs_its_default_phase() -> None:
    # the weather model's ufs.configure.atm.IN: one bare `ATM` line and no time loop (the driver's clock steps)
    alone = ld.DriverSpec.model_validate(
        {
            "components": ["ATM"],
            "template": "t.IN",
            "run_sequence": ["ATM"],
            "time_loop": False,
            "component_attributes": {"ATM": ["Diagnostic = 0"]},
        }
    )
    assert alone.run_sequence == ["ATM"]
    assert not alone.time_loop
    # the other templates keep the loop and have no extra attribute
    assert ld.DriverSpec.model_validate(driver_doc()).time_loop
    assert ld.DriverSpec.model_validate(driver_doc()).component_attributes == {}
    with pytest.raises(
        pydantic.ValidationError, match="ATM alone runs as one `ATM` line"
    ):
        ld.DriverSpec.model_validate(
            {
                "components": ["ATM"],
                "template": "t.IN",
                "run_sequence": ["ATM phase1", "ATM phase2"],
            }
        )
    with pytest.raises(
        pydantic.ValidationError, match="component_attributes names LND"
    ):
        ld.DriverSpec.model_validate(
            driver_doc(component_attributes={"LND": ["x = 1"]})
        )
