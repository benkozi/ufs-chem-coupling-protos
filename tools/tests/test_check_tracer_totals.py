"""The comparison of two runs' tracer totals (tools/check_tracer_totals.py, issue #30)."""

import logging
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from tools import check_tracer_totals as ct
from tools import log
from tools.inventories import CategoryTotals, Totals, VariableTotals
from tools.settings import get_settings

START = datetime(2021, 3, 22, 6, 12, tzinfo=UTC)


@pytest.fixture(autouse=True)
def _configured_logger() -> None:
    log.configure("INFO")


def write_totals(
    path: Path,
    tracers: dict[str, list[float]],
    *,
    category: str = "tracers",
    start: datetime = START,
) -> Path:
    """A totals file as MET writes it: one category, one level, a record per step."""
    count = len(next(iter(tracers.values())))
    stamps = [start + timedelta(seconds=720 * i) for i in range(count)]
    variables = {
        name: VariableTotals(units="kg", records=[[v] for v in values])
        for name, values in tracers.items()
    }
    totals = Totals(
        categories={
            category: CategoryTotals(
                file=Path("inst_tracer_mass_frac"), times=stamps, variables=variables
            )
        }
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    totals.to_yaml(path)
    return path


BASE = {
    "seas1": [1.0e6, 2.0e6, 3.0e6],
    "seas2": [4.0e6, 5.0e6, 6.0e6],
    "so2": [0.0, 0.0, 0.0],
}


@pytest.fixture
def expected(tmp_path: Path) -> Path:
    return write_totals(tmp_path / "cap" / "met_tracer_totals.yaml", BASE)


def changed(tmp_path: Path, **tracers: list[float]) -> Path:
    return write_totals(tmp_path / "ccpp" / "met_tracer_totals.yaml", BASE | tracers)


def run(expected: Path, actual: Path, *extra: str) -> int:
    return ct.main(["--expected", str(expected), "--actual", str(actual), *extra])


def test_identical_totals_pass(
    expected: Path, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO, logger=log.ROOT_NAME):
        assert run(expected, changed(tmp_path), "--rtol", "1e-12") == 0
    assert "seas1: 3 records, largest relative difference 0.000e+00" in caplog.text
    # a tracer that is zero in both runs is compared, and said to be zero
    assert "so2: 3 records, zero in both" in caplog.text
    assert (
        "2 of 3 tracers are non-zero; largest relative difference 0.000e+00"
        in caplog.text
    )


def test_a_difference_above_the_tolerance_fails_and_names_the_tracer_and_stamp(
    expected: Path, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    actual = changed(tmp_path, seas2=[4.0e6, 5.05e6, 6.0e6])
    with caplog.at_level(logging.INFO, logger=log.ROOT_NAME):
        assert run(expected, actual, "--rtol", "1e-3") == 1
    assert (
        "seas2 differs by 1.000e-02 at 2021-03-22T06:24:00+00:00 (expected 5.000000000e+06, actual "
        "5.050000000e+06), above --rtol 1.000e-03" in caplog.text
    )
    # the other tracers are still reported
    assert "seas1: 3 records, largest relative difference 0.000e+00" in caplog.text
    assert run(expected, actual, "--rtol", "2e-2") == 0


def test_the_default_tolerance_is_the_settings(expected: Path, tmp_path: Path) -> None:
    rtol = get_settings().tracer_totals_rtol
    assert (
        run(expected, changed(tmp_path, seas1=[1.0e6 * (1 + rtol / 2), 2.0e6, 3.0e6]))
        == 0
    )
    assert (
        run(expected, changed(tmp_path, seas1=[1.0e6 * (1 + rtol * 2), 2.0e6, 3.0e6]))
        == 1
    )


def test_a_zero_expected_total_is_compared_absolutely(
    expected: Path, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    actual = changed(tmp_path, so2=[0.0, 2.0e-3, 0.0])
    with caplog.at_level(logging.ERROR, logger=log.ROOT_NAME):
        assert run(expected, actual, "--rtol", "1e-3") == 1
    assert (
        "so2 differs by 2.000e-03 kg at 2021-03-22T06:24:00+00:00 where the expected total is zero, above "
        "--atol 0.000e+00" in caplog.text
    )
    assert run(expected, actual, "--rtol", "1e-3", "--atol", "1e-2") == 0


def test_run_directories_name_the_file(expected: Path, tmp_path: Path) -> None:
    actual = changed(tmp_path)
    assert get_settings().met_tracer_totals_filename == "met_tracer_totals.yaml"
    assert run(expected.parent, actual.parent, "--rtol", "1e-6") == 0


def test_different_tracers_are_a_usage_error(
    expected: Path, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    actual = write_totals(
        tmp_path / "other.yaml", {"seas1": BASE["seas1"], "dust1": BASE["so2"]}
    )
    with caplog.at_level(logging.ERROR, logger=log.ROOT_NAME):
        assert run(expected, actual) == 2
    assert (
        "the two files total different tracers: only expected: seas2, so2; only actual: dust1"
        in caplog.text
    )


def test_different_stamps_are_a_usage_error(
    expected: Path, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    shifted = write_totals(
        tmp_path / "shifted.yaml", BASE, start=START + timedelta(seconds=720)
    )
    with caplog.at_level(logging.ERROR, logger=log.ROOT_NAME):
        assert run(expected, shifted) == 2
    assert "the two files' records are not at the same times" in caplog.text
    shorter = write_totals(
        tmp_path / "shorter.yaml", {k: v[:2] for k, v in BASE.items()}
    )
    assert run(expected, shorter) == 2


def test_all_zero_totals_are_a_usage_error(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    # two runs in which no process did anything would otherwise compare equal
    zero = write_totals(
        tmp_path / "zero.yaml", {"seas1": [0.0, 0.0], "so2": [0.0, 0.0]}
    )
    with caplog.at_level(logging.ERROR, logger=log.ROOT_NAME):
        assert run(zero, zero) == 2
    assert "every expected total is zero: nothing was compared" in caplog.text


def test_a_missing_category_or_file_is_a_usage_error(
    expected: Path, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    other = write_totals(tmp_path / "other.yaml", BASE, category="anthro")
    with caplog.at_level(logging.ERROR, logger=log.ROOT_NAME):
        assert run(expected, other) == 2
        assert run(expected, tmp_path / "none.yaml") == 2
        assert run(expected, expected, "--rtol", "-1") == 2
    assert "other.yaml has no category tracers (it has anthro)" in caplog.text
    assert "none.yaml" in caplog.text
    assert "--rtol and --atol must not be negative" in caplog.text


def test_a_file_without_times_or_with_ragged_records_is_a_usage_error(
    expected: Path, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    doc = Totals.from_yaml(expected)
    category = doc.categories["tracers"]
    untimed = tmp_path / "untimed.yaml"
    Totals(categories={"tracers": category.model_copy(update={"times": None})}).to_yaml(
        untimed
    )
    ragged = tmp_path / "ragged.yaml"
    variables = dict(category.variables)
    variables["seas1"] = VariableTotals(units="kg", records=[[1.0e6], [2.0e6]])
    Totals(
        categories={"tracers": category.model_copy(update={"variables": variables})}
    ).to_yaml(ragged)
    deep = tmp_path / "deep.yaml"
    variables["seas1"] = VariableTotals(units="kg", records=[[1.0, 2.0]] * 3)
    Totals(
        categories={"tracers": category.model_copy(update={"variables": variables})}
    ).to_yaml(deep)
    with caplog.at_level(logging.ERROR, logger=log.ROOT_NAME):
        assert run(expected, untimed) == 2
        assert run(expected, ragged) == 2
        assert run(expected, deep) == 2
    assert "untimed.yaml: category tracers has no times" in caplog.text
    assert "ragged.yaml: seas1 has 2 records for 3 times" in caplog.text
    assert (
        "deep.yaml: seas1 has 2 levels in a record; one total per record expected"
        in caplog.text
    )
