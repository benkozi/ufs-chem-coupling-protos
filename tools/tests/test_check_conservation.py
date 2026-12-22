"""The conservation checker: matching by time stamp, the error metric, exit codes and usage errors."""

import logging
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import yaml

from tools import check_conservation as cc
from tools import log
from tools.inventories import CategoryTotals, Totals, VariableTotals

START = datetime(2021, 3, 22, 6, tzinfo=UTC)


@pytest.fixture(autouse=True)
def _configured_logger() -> None:
    """pytest attaches caplog to the non-propagating project logger only if it is configured before at_level."""
    log.configure("INFO")


def stamps(count: int, step: timedelta) -> list[datetime]:
    return [START + k * step for k in range(count)]


def write_totals(
    path: Path,
    times: list[datetime] | None,
    records: list[list[float]],
    category: str = "anthro",
    variable: str = "NO",
) -> Path:
    Totals(
        categories={
            category: CategoryTotals(
                file=Path("data/C48/inventories/anthro.nc"),
                times=times,
                variables={
                    variable: VariableTotals(units="kg m-2 s-1", records=records)
                },
            )
        }
    ).to_yaml(path)
    return path


@pytest.fixture
def files(tmp_path: Path) -> tuple[Path, Path]:
    """Hourly inventory totals (25 records) and MET totals every 720 s (120 records), identical at the hours."""
    hourly = stamps(25, timedelta(hours=1))
    expected = write_totals(
        tmp_path / "totals.yaml", hourly, [[1000.0 + 10.0 * k] for k in range(25)]
    )
    steps = stamps(120, timedelta(seconds=720))
    # 2 per step = 10 per hour: exact in floating point, so the hourly stamps agree bit for bit
    actual = write_totals(
        tmp_path / "met_import_totals.yaml",
        steps,
        [[1000.0 + 2.0 * k] for k in range(120)],
    )
    return expected, actual


def args(expected: Path, actual: Path, *extra: str) -> list[str]:
    return [
        "--expected",
        str(expected),
        "--actual",
        str(actual),
        "--category",
        "anthro",
        "--variable",
        "NO",
        *extra,
    ]


def test_identical_records_pass_with_zero_error(
    files: tuple[Path, Path], caplog: pytest.LogCaptureFixture
) -> None:
    expected, actual = files
    with caplog.at_level(logging.INFO, logger="protos"):
        assert cc.main(args(expected, actual, "--rtol", "1e-12")) == 0
    assert "24 matched records, max relative error 0.000e+00" in caplog.text
    assert "within rtol 1.0e-12" in caplog.text


def test_a_perturbation_above_the_tolerance_fails_and_names_the_stamp(
    files: tuple[Path, Path], caplog: pytest.LogCaptureFixture
) -> None:
    expected, actual = files
    comparisons = cc.compare(expected, actual, "anthro", "NO", min_matches=24)
    assert len(comparisons) == 24
    # perturb the record at 14:00 (step 40) by 1e-3 relative
    perturbed = Totals.from_yaml(actual)
    records = perturbed.categories["anthro"].variables["NO"].records
    records[40] = [records[40][0] * (1 + 1e-3)]
    perturbed.to_yaml(actual)
    with caplog.at_level(logging.INFO, logger="protos"):
        assert cc.main(args(expected, actual, "--rtol", "1e-6")) == 1
    assert "exceeds rtol 1.0e-06" in caplog.text
    assert "at 2021-03-22T14:00:00+00:00 level 1" in caplog.text
    # the same perturbation is within a looser tolerance
    assert cc.main(args(expected, actual, "--rtol", "1e-2")) == 0


def test_run_dir_names_the_met_file(files: tuple[Path, Path], tmp_path: Path) -> None:
    expected, actual = files
    argv = [
        "--expected",
        str(expected),
        "--run-dir",
        str(tmp_path),
        "--category",
        "anthro",
        "--variable",
        "NO",
    ]
    assert cc.main(argv) == 0
    assert actual.name == "met_import_totals.yaml"


def test_missing_times_is_a_usage_error(
    tmp_path: Path, files: tuple[Path, Path]
) -> None:
    expected, actual = files
    legacy = write_totals(tmp_path / "legacy.yaml", None, [[1.0]] * 25)
    assert cc.main(args(legacy, actual)) == 2
    assert cc.main(args(expected, legacy)) == 2


def test_too_few_common_stamps_is_a_usage_error(
    tmp_path: Path, files: tuple[Path, Path]
) -> None:
    expected, _ = files
    shifted = write_totals(
        tmp_path / "shifted.yaml", stamps(10, timedelta(minutes=7)), [[1000.0]] * 10
    )
    assert cc.main(args(expected, shifted)) == 2
    assert (
        cc.main(args(expected, shifted, "--min-matches", "1")) == 0
    )  # the start stamp is common


def test_unknown_category_or_variable_is_a_usage_error(
    files: tuple[Path, Path],
) -> None:
    expected, actual = files
    base = ["--expected", str(expected), "--actual", str(actual)]
    assert cc.main([*base, "--category", "fire", "--variable", "NO"]) == 2
    assert cc.main([*base, "--category", "anthro", "--variable", "SO2"]) == 2


def test_level_count_mismatch_is_a_usage_error(
    tmp_path: Path, files: tuple[Path, Path]
) -> None:
    expected, _ = files
    two_levels = write_totals(
        tmp_path / "two.yaml", stamps(25, timedelta(hours=1)), [[1.0, 2.0]] * 25
    )
    assert cc.main(args(expected, two_levels)) == 2


def test_record_and_stamp_counts_must_agree(
    tmp_path: Path, files: tuple[Path, Path]
) -> None:
    expected, _ = files
    short = write_totals(
        tmp_path / "short.yaml", stamps(25, timedelta(hours=1)), [[1.0]] * 24
    )
    assert cc.main(args(expected, short)) == 2


def test_unreadable_file_is_a_usage_error(
    tmp_path: Path, files: tuple[Path, Path]
) -> None:
    expected, _ = files
    assert cc.main(args(expected, tmp_path / "missing.yaml")) == 2
    bad = tmp_path / "bad.yaml"
    bad.write_text("categories: 3\n")
    assert cc.main(args(expected, bad)) == 2


def test_zero_expected_uses_the_absolute_tolerance(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    hourly = stamps(25, timedelta(hours=1))
    expected = write_totals(tmp_path / "zero.yaml", hourly, [[0.0]] * 25)
    actual = write_totals(tmp_path / "near_zero.yaml", hourly, [[1e-9]] * 25)
    with caplog.at_level(logging.INFO, logger="protos"):
        assert cc.main(args(expected, actual, "--rtol", "1e-6", "--atol", "1e-6")) == 0
    assert "absolute error (expected total is zero) 1.000e-09" in caplog.text
    assert "within atol 1.0e-06" in caplog.text
    with caplog.at_level(logging.INFO, logger="protos"):
        assert cc.main(args(expected, actual, "--rtol", "1e-6", "--atol", "1e-12")) == 1
    assert "exceeds atol 1.0e-12" in caplog.text


def test_worst_picks_the_record_furthest_over_its_tolerance() -> None:
    one_hour = timedelta(hours=1)
    comparisons = [
        cc.Comparison(
            time=START,
            expected=[1.0, 1.0],
            actual=[1.0, 1.1],
            errors=[0.0, 0.1],
            zero_expected=[False, False],
        ),
        cc.Comparison(
            time=START + one_hour,
            expected=[1.0],
            actual=[1.5],
            errors=[0.5],
            zero_expected=[False],
        ),
        cc.Comparison(
            time=START + 2 * one_hour,
            expected=[0.0],
            actual=[1e-3],
            errors=[1e-3],
            zero_expected=[True],
        ),
    ]
    # a loose atol: the 50 % relative error leads
    assert cc.worst(comparisons, rtol=1e-6, atol=1.0) == (
        0.5,
        START + one_hour,
        0,
        True,
    )
    # a tight atol: the zero-expected record exceeds its tolerance by the larger factor
    assert cc.worst(comparisons, rtol=1.0, atol=1e-9) == (
        1e-3,
        START + 2 * one_hour,
        0,
        True,
    )
    # nothing exceeded: the largest ratio still names the worst record
    assert cc.worst(comparisons[:1], rtol=1.0, atol=1.0) == (0.1, START, 1, False)


@pytest.fixture
def deep_files(tmp_path: Path) -> tuple[Path, Path]:
    """A one-level inventory against an nz-deep surface export: the flux in level 1, zero above."""
    hourly = stamps(25, timedelta(hours=1))
    expected = write_totals(
        tmp_path / "totals.yaml", hourly, [[1000.0 + 10.0 * k] for k in range(25)]
    )
    steps = stamps(120, timedelta(seconds=720))
    actual = write_totals(
        tmp_path / "met_import_totals.yaml",
        steps,
        [[1000.0 + 2.0 * k, 0.0, 0.0] for k in range(120)],
    )
    return expected, actual


def test_level_selects_one_level_of_a_deeper_export(
    deep_files: tuple[Path, Path], caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO, logger="protos"):
        assert cc.main(args(*deep_files, "--level", "1", "--rtol", "1e-15")) == 0
    assert "24 matched records" in caplog.text
    assert "level 1 within" in caplog.text


def test_without_level_a_deeper_export_is_still_a_usage_error(
    deep_files: tuple[Path, Path],
) -> None:
    assert cc.main(args(*deep_files)) == 2


def test_zero_above_passes_when_the_levels_above_are_zero(
    deep_files: tuple[Path, Path],
) -> None:
    assert cc.main(args(*deep_files, "--level", "1", "--zero-above")) == 0


def test_zero_above_fails_on_a_non_zero_level_and_names_it(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    hourly = stamps(25, timedelta(hours=1))
    expected = write_totals(tmp_path / "totals.yaml", hourly, [[1.0]] * 25)
    actual = write_totals(
        tmp_path / "met.yaml", hourly, [[1.0, 0.0, 0.0]] * 24 + [[1.0, 0.0, 5.0e-30]]
    )
    with caplog.at_level(logging.INFO, logger="protos"):
        assert cc.main(args(expected, actual, "--level", "1", "--zero-above")) == 1
    assert "level 3" in caplog.text
    assert "is not zero" in caplog.text


def test_level_beyond_either_file_is_a_usage_error(
    deep_files: tuple[Path, Path],
) -> None:
    assert cc.main(args(*deep_files, "--level", "2")) == 2
    assert cc.main(args(*deep_files, "--level", "4")) == 2


def test_zero_above_needs_level(deep_files: tuple[Path, Path]) -> None:
    with pytest.raises(SystemExit) as exc:
        cc.main(args(*deep_files, "--zero-above"))
    assert exc.value.code == 2


def test_level_must_be_positive(deep_files: tuple[Path, Path]) -> None:
    with pytest.raises(SystemExit) as exc:
        cc.main(args(*deep_files, "--level", "0"))
    assert exc.value.code == 2


# --- the expected total at a stamp between records (--all) --------------------------------------------------


def utc(year: int, month: int, day: int, hour: int = 0, minute: int = 0) -> datetime:
    return datetime(year, month, day, hour, minute, tzinfo=UTC)


def axis(
    stamps_: list[datetime],
    label: str = "center",
    tintalgo: str = "linear",
    taxmode: str = "extend",
) -> cc.RecordAxis:
    return cc.RecordAxis.model_validate(
        {
            "stamps": stamps_,
            "time_label": label,
            "tintalgo": tintalgo,
            "taxmode": taxmode,
        }
    )


DAYS = [utc(2021, 3, 22), utc(2021, 3, 23), utc(2021, 3, 24)]


def test_linear_blends_the_two_bracketing_centres() -> None:
    centred = axis(DAYS)
    assert centred.weights(utc(2021, 3, 22)) == (0, 0, 0.0)
    assert centred.weights(utc(2021, 3, 22, 6)) == (0, 1, 0.25)
    assert centred.weights(utc(2021, 3, 23, 18)) == (1, 2, 0.75)
    records = [[10.0, 1.0], [20.0, 3.0], [40.0, 3.0]]
    assert centred.expected(records, utc(2021, 3, 22, 6)) == [12.5, 1.5]


def test_a_start_label_moves_the_centre_to_the_middle_of_the_interval() -> None:
    # midnight stamps that open their day: the record is valid at noon, and held before the first noon
    opening = axis(DAYS, label="start")
    assert opening.weights(utc(2021, 3, 22, 6)) == (0, 0, 0.0)
    assert opening.weights(utc(2021, 3, 22, 18)) == (0, 1, 0.25)
    # nearest holds the record whose interval has the time: the whole day, and the later one at its start
    held = axis(DAYS, label="start", tintalgo="nearest")
    assert held.weights(utc(2021, 3, 22, 23, 48)) == (0, 0, 0.0)
    assert held.weights(utc(2021, 3, 23)) == (1, 1, 0.0)


def test_nearest_takes_the_nearer_centre_and_the_later_one_on_a_tie() -> None:
    nearest = axis(DAYS, tintalgo="nearest")
    assert nearest.weights(utc(2021, 3, 22, 11, 48)) == (0, 0, 0.0)
    assert nearest.weights(utc(2021, 3, 22, 12)) == (1, 1, 0.0)


def test_a_month_start_label_centres_on_the_calendar_month() -> None:
    months = [utc(2022, m, 1) for m in range(1, 13)]
    opening = axis(months, label="start", taxmode="cycle")
    # March's centre is the 16th at 12:00, April's the 16th at 00:00: 30.5 days apart; the run's year is the file's
    i0, i1, w = opening.weights(utc(2021, 3, 22, 12))
    assert (i0, i1) == (2, 3)
    assert w == pytest.approx(6.0 / 30.5)


def test_cycle_reads_the_files_year_and_wraps_at_its_ends() -> None:
    mid = [utc(2010, m, 15) for m in range(1, 13)]
    cycled = axis(mid, taxmode="cycle")
    i0, i1, w = cycled.weights(utc(2021, 3, 22))
    assert (i0, i1) == (2, 3)
    assert w == pytest.approx(7.0 / 31.0)
    # past the last record the bracket is December and the next January
    i0, i1, w = cycled.weights(utc(2021, 12, 31))
    assert (i0, i1) == (11, 0)
    assert w == pytest.approx(16.0 / 31.0)
    # and before the first one, the previous December
    i0, i1, w = cycled.weights(utc(2021, 1, 5))
    assert (i0, i1) == (11, 0)
    assert w == pytest.approx(21.0 / 31.0)
    # nearest in the gap: the nearer end
    held = axis(mid, tintalgo="nearest", taxmode="cycle")
    assert held.weights(utc(2021, 12, 20)) == (11, 11, 0.0)
    assert held.weights(utc(2021, 1, 5)) == (0, 0, 0.0)
    # a leap day has no counterpart in the file's year
    assert cycled.weights(utc(2024, 2, 29)) == cycled.weights(utc(2021, 2, 28))


def test_extend_holds_the_end_records_and_limit_refuses() -> None:
    extended = axis(DAYS)
    assert extended.weights(utc(2021, 3, 20)) == (0, 0, 0.0)
    assert extended.weights(utc(2021, 3, 25)) == (2, 2, 0.0)
    # nearest outside every interval: the end record, by its centre
    held = axis(DAYS, tintalgo="nearest")
    assert held.weights(utc(2021, 3, 20)) == (0, 0, 0.0)
    assert held.weights(utc(2021, 3, 26)) == (2, 2, 0.0)
    limited = axis(DAYS, taxmode="limit")
    assert limited.weights(utc(2021, 3, 23, 12)) == (1, 2, 0.5)
    with pytest.raises(
        cc.UsageError, match=r"2021-03-25T00:00:00.* is outside the records"
    ):
        limited.weights(utc(2021, 3, 25))


def test_a_single_record_is_held() -> None:
    static = axis([utc(2021, 3, 22, 6)], taxmode="extend")
    assert static.weights(utc(2021, 3, 23)) == (0, 0, 0.0)
    assert static.expected([[7.0]], utc(2021, 3, 23)) == [7.0]


# --- every export of a set (--all) --------------------------------------------------------------------------

MONTHS = [utc(2010, m, 15) for m in range(1, 13)]
STEPS = [utc(2021, 3, 22, 6) + k * timedelta(seconds=720) for k in range(120)]


def stream(name: str, variables: list[str], **changes: str) -> dict[str, object]:
    described: dict[str, object] = {
        "name": name,
        "file": f"ExtData/{name}.nc",
        "cadence": "monthly",
        "tintalgo": "linear",
        "taxmode": "cycle",
        "mapalgo": "consd",
        "variables": [
            {"file": v, "model": f"{name}_{v}", "levels": 1} for v in variables
        ],
    }
    return described | changes


def monthly(k: int) -> float:
    return 100.0 + 10.0 * k


def blended(when: datetime, scale: float = 1.0) -> float:
    """The total of the monthly records at `when`: between March 15 and April 15 of the files' year."""
    weight = (when.replace(year=2010) - MONTHS[2]) / (MONTHS[3] - MONTHS[2])
    return scale * ((1.0 - weight) * monthly(2) + weight * monthly(3))


@pytest.fixture
def set_files(tmp_path: Path) -> dict[str, Path]:
    """Two streams: a monthly climatology blended in time (nz deep in MET) and a held three-level daily one."""
    expected = Totals(
        categories={
            "avi": CategoryTotals(
                file=Path("avi.nc"),
                times=MONTHS,
                variables={
                    "so2": VariableTotals(
                        units="kg m-2 s-1", records=[[monthly(k)] for k in range(12)]
                    ),
                    "bc": VariableTotals(
                        units="kg m-2 s-1",
                        records=[[2.0 * monthly(k)] for k in range(12)],
                    ),
                },
            ),
            "gmi": CategoryTotals(
                file=Path("gmi.nc"),
                times=DAYS,
                variables={
                    "oh": VariableTotals(
                        units="1",
                        records=[[1.0, 0.0, 3.0], [2.0, 0.0, 4.0], [3.0, 0.0, 5.0]],
                    )
                },
            ),
            # a point table: no stream reads it and MET hosts nothing of it
            "volcano": CategoryTotals(
                file=Path("volcano.dat"),
                times=DAYS,
                variables={"so2": VariableTotals(units="kg", records=[[1.0]] * 3)},
            ),
        }
    )
    actual = Totals(
        categories={
            "avi": CategoryTotals(
                file=Path("run"),
                times=STEPS,
                variables={
                    "so2": VariableTotals(
                        units="kg m-2 s-1",
                        records=[[blended(t), 0.0, 0.0] for t in STEPS],
                    ),
                    "bc": VariableTotals(
                        units="kg m-2 s-1",
                        records=[[blended(t, 2.0), 0.0, 0.0] for t in STEPS],
                    ),
                },
            ),
            "gmi": CategoryTotals(
                file=Path("run"),
                times=STEPS,
                variables={
                    "oh": VariableTotals(
                        units="1",
                        records=[
                            [1.0, 0.0, 3.0]
                            if t < utc(2021, 3, 22, 12)
                            else [2.0, 0.0, 4.0]
                            for t in STEPS
                        ],
                    )
                },
            ),
        }
    )
    paths = {
        "expected": tmp_path / "totals.yaml",
        "actual": tmp_path / "met_import_totals.yaml",
        "streams": tmp_path / "cece.yaml",
        "rules": tmp_path / "rules.yaml",
    }
    expected.to_yaml(paths["expected"])
    actual.to_yaml(paths["actual"])
    paths["streams"].write_text(
        yaml.safe_dump(
            {
                "cece_data": {
                    "streams": [
                        stream("avi", ["so2", "bc"]),
                        stream(
                            "gmi",
                            ["oh"],
                            cadence="daily",
                            tintalgo="nearest",
                            taxmode="extend",
                        ),
                    ]
                }
            }
        )
    )
    return paths


def all_args(paths: dict[str, Path], *extra: str) -> list[str]:
    return [
        "--expected",
        str(paths["expected"]),
        "--actual",
        str(paths["actual"]),
        "--all",
        "--streams",
        str(paths["streams"]),
        *extra,
    ]


def rewrite(
    path: Path, category: str, variable: str, step: int, level: int, value: float
) -> None:
    totals = Totals.from_yaml(path)
    totals.categories[category].variables[variable].records[step][level] = value
    totals.to_yaml(path)


def test_all_checks_every_export_at_every_step(
    set_files: dict[str, Path], caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO, logger=log.ROOT_NAME):
        assert cc.main(all_args(set_files, "--rtol", "1e-12")) == 0
    assert "check_conservation: avi/so2 120 records, level 1 of 3" in caplog.text
    assert "check_conservation: gmi/oh 120 records, levels 1 to 3" in caplog.text
    assert (
        "check_conservation: 3 fields of 2 streams, 360 records, all within tolerance"
        in caplog.text
    )


def test_all_names_the_field_that_is_not_conserved(
    set_files: dict[str, Path], caplog: pytest.LogCaptureFixture
) -> None:
    rewrite(set_files["actual"], "avi", "bc", 40, 0, blended(STEPS[40], 2.0) * 1.001)
    with caplog.at_level(logging.INFO, logger=log.ROOT_NAME):
        assert cc.main(all_args(set_files, "--rtol", "1e-6")) == 1
    assert (
        "avi/bc 120 records, level 1 of 3, max relative error 1.000e-03" in caplog.text
    )
    assert "at 2021-03-22T14:00:00+00:00 level 1 exceeds rtol 1.0e-06" in caplog.text
    assert (
        "check_conservation: 3 fields of 2 streams, 360 records, 1 not conserved: avi/bc"
        in caplog.text
    )
    # the stream's own tolerance, with its reason, lets it pass
    set_files["rules"].write_text(
        yaml.safe_dump(
            {"streams": {"avi": {"rtol": 2e-3, "reason": "nearest-neighbour mapping"}}}
        )
    )
    with caplog.at_level(logging.INFO, logger=log.ROOT_NAME):
        assert (
            cc.main(
                all_args(
                    set_files, "--rtol", "1e-6", "--rules", str(set_files["rules"])
                )
            )
            == 0
        )
    assert "within rtol 2.0e-03 (nearest-neighbour mapping)" in caplog.text


def test_all_requires_zero_above_a_surface_flux(
    set_files: dict[str, Path], caplog: pytest.LogCaptureFixture
) -> None:
    rewrite(set_files["actual"], "avi", "so2", 7, 2, 1e-30)
    with caplog.at_level(logging.INFO, logger=log.ROOT_NAME):
        assert cc.main(all_args(set_files)) == 1
    assert "avi/so2: level 3 is not zero at 2021-03-22T07:24:00+00:00" in caplog.text


def test_all_reads_the_time_label_from_the_rules(
    set_files: dict[str, Path], caplog: pytest.LogCaptureFixture
) -> None:
    # midnight stamps that open their day: the record is held for its day, not from noon to noon
    set_files["rules"].write_text(
        yaml.safe_dump({"streams": {"gmi": {"time_label": "start"}}})
    )
    with caplog.at_level(logging.INFO, logger=log.ROOT_NAME):
        assert cc.main(all_args(set_files, "--rules", str(set_files["rules"]))) == 1
    assert "1 not conserved: gmi/oh" in caplog.text
    assert "at 2021-03-22T12:00:00+00:00 level 1" in caplog.text


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ("no_stream", "no stream gmi (it has avi)"),
        ("not_hosted", "has no avi/bc: every variable of every stream is checked"),
        ("no_expected", "no category 'avi'"),
        ("levels", "gmi/oh: 3 expected levels but 2 actual levels"),
        ("rules", "rules.yaml"),
        ("reason", "a tolerance needs its reason"),
        ("unknown_stream", "rules name the streams nope, which"),
        ("no_streams", "cece.yaml: no cece_data.streams"),
        ("no_times", "category avi carries no `times`"),
    ],
)
def test_all_usage_errors(
    set_files: dict[str, Path],
    caplog: pytest.LogCaptureFixture,
    change: str,
    message: str,
) -> None:
    extra: list[str] = []
    if change == "no_stream":
        set_files["streams"].write_text(
            yaml.safe_dump({"cece_data": {"streams": [stream("avi", ["so2", "bc"])]}})
        )
    elif change == "not_hosted":
        totals = Totals.from_yaml(set_files["actual"])
        del totals.categories["avi"].variables["bc"]
        totals.to_yaml(set_files["actual"])
    elif change == "no_expected":
        totals = Totals.from_yaml(set_files["expected"])
        del totals.categories["avi"]
        totals.to_yaml(set_files["expected"])
    elif change == "no_streams":
        set_files["streams"].write_text(yaml.safe_dump({"driver": {}}))
    elif change == "no_times":
        totals = Totals.from_yaml(set_files["expected"])
        avi = totals.categories["avi"]
        totals.categories["avi"] = avi.model_copy(update={"times": None})
        totals.to_yaml(set_files["expected"])
    elif change == "levels":
        totals = Totals.from_yaml(set_files["actual"])
        oh = totals.categories["gmi"].variables["oh"]
        oh.records[:] = [record[:2] for record in oh.records]
        totals.to_yaml(set_files["actual"])
    else:
        bad_rules: dict[str, dict[str, object]] = {
            "rules": {"stream": {}},
            "reason": {"streams": {"avi": {"rtol": 1e-3}}},
            "unknown_stream": {"streams": {"nope": {"time_label": "start"}}},
        }
        rules = bad_rules[change]
        set_files["rules"].write_text(yaml.safe_dump(rules))
        extra = ["--rules", str(set_files["rules"])]
    with caplog.at_level(logging.ERROR, logger=log.ROOT_NAME):
        assert cc.main(all_args(set_files, *extra)) == 2
    assert message in caplog.text


@pytest.mark.parametrize(
    "argv",
    [
        ["--all"],
        ["--all", "--streams", "cece.yaml", "--category", "avi"],
        ["--all", "--streams", "cece.yaml", "--level", "1"],
        ["--streams", "cece.yaml", "--category", "avi", "--variable", "so2"],
        ["--category", "avi"],
    ],
)
def test_all_and_the_one_field_options_do_not_mix(argv: list[str]) -> None:
    with pytest.raises(SystemExit) as exit_info:
        cc.main(["--expected", "e.yaml", "--actual", "a.yaml", *argv])
    assert exit_info.value.code == 2


def test_a_total_that_is_not_a_number_fails(
    files: tuple[Path, Path], caplog: pytest.LogCaptureFixture
) -> None:
    # NaN compares false with everything, so it must be looked for
    expected, actual = files
    rewrite(actual, "anthro", "NO", 5, 0, float("nan"))
    with caplog.at_level(logging.ERROR, logger=log.ROOT_NAME):
        assert cc.main(args(expected, actual)) == 1
    assert (
        "max relative error nan at 2021-03-22T07:00:00+00:00 level 1 exceeds rtol"
        in caplog.text
    )


def test_all_fails_a_total_that_is_not_a_number(
    set_files: dict[str, Path], caplog: pytest.LogCaptureFixture
) -> None:
    rewrite(set_files["actual"], "gmi", "oh", 3, 2, float("inf"))
    with caplog.at_level(logging.ERROR, logger=log.ROOT_NAME):
        assert cc.main(all_args(set_files)) == 1
    assert (
        "gmi/oh: the total is not a number at 2021-03-22T06:36:00+00:00 level 3"
        in caplog.text
    )
    assert "1 not conserved: gmi/oh" in caplog.text


def test_all_does_not_compare_a_variable_with_fill_cells(
    set_files: dict[str, Path], caplog: pytest.LogCaptureFixture
) -> None:
    # the file is NaN where its category is masked: so is the area sum, and the rules say so
    totals = Totals.from_yaml(set_files["actual"])
    bc = totals.categories["avi"].variables["bc"]
    bc.records[:] = [[float("nan"), 0.0, 0.0] for _ in bc.records]
    totals.to_yaml(set_files["actual"])
    set_files["rules"].write_text(
        yaml.safe_dump({"streams": {"avi": {"fill_cells": ["bc"]}}})
    )
    rules = ["--rules", str(set_files["rules"])]
    with caplog.at_level(logging.INFO, logger=log.ROOT_NAME):
        assert cc.main(all_args(set_files, *rules)) == 0
    assert (
        "avi/bc 120 records, not compared: the file has fill cells, so the total is not a number"
        in caplog.text
    )
    assert (
        "3 fields of 2 streams, 360 records, 1 not compared (fill cells), all within tolerance"
        in caplog.text
    )
    # a total that is a number after all is a rule to take out
    caplog.clear()
    rewrite(set_files["actual"], "avi", "bc", 9, 0, 1.0)
    with caplog.at_level(logging.INFO, logger=log.ROOT_NAME):
        assert cc.main(all_args(set_files, *rules)) == 1
    assert (
        "avi/bc: the rules list it under fill_cells, but its total is a number at 2021-03-22T07:48:00+00:00"
        in caplog.text
    )
    # and a variable the stream does not have is a usage error
    set_files["rules"].write_text(
        yaml.safe_dump({"streams": {"avi": {"fill_cells": ["nope"]}}})
    )
    with caplog.at_level(logging.ERROR, logger=log.ROOT_NAME):
        assert cc.main(all_args(set_files, *rules)) == 2
    assert (
        "the rules list avi/nope under fill_cells, which is not a variable of the stream"
        in caplog.text
    )


def test_the_realistic_rules_follow_the_realistic_manifest() -> None:
    """tools/defaults/conservation_realistic.yaml says what the manifest's files imply, and nothing else."""
    from tools import manifest as mf
    from tools.settings import get_settings

    repo = Path(__file__).resolve().parents[2]
    rules = cc.ConservationRules.from_yaml(
        repo / "tools/defaults/conservation_realistic.yaml"
    )
    manifest = mf.default_manifest(
        resolution="C48",
        out_dir=Path("data/C48_realistic"),
        command="test",
        defaults_file=get_settings().realistic_defaults_file,
    )
    gridded = {n: c for n, c in manifest.categories.items() if not c.is_point_table}
    assert set(rules.streams) <= set(gridded)
    for name, category in gridded.items():
        rule = rules.streams.get(name, cc.StreamRule())
        # a variable that is missing where its category is masked has no area sum
        assert rule.fill_cells == [
            v for v, spec in category.variables.items() if spec.missing_where_masked
        ], name
        # a mapping that is not conservative has its own tolerance, with the reason
        if category.cece_mapalgo == "nn":
            assert rule.rtol is not None, name
            assert rule.reason is not None, name
            assert "not conservative" in rule.reason, name
        # stamps that open their interval: a daily file's midnight record, a month's first midnight
        layout = category.layout
        assert layout is not None, name
        opens = (category.cadence == "daily" and layout.daily_record_hour == 0.0) or (
            category.cadence == "monthly"
            and layout.time_axis is not None
            and len(layout.time_axis.stamps()) > 1
            and all(
                (s.day, s.hour, s.minute) == (1, 0, 0)
                for s in layout.time_axis.stamps()
            )
        )
        assert (rule.time_label is cc.TimeLabel.START) == opens, name
