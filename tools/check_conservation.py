"""Compare MET's hosted-import totals with the inventory totals they were regridded from.

    uv run python -m tools.check_conservation --expected data/C48/inventories/totals.yaml \
        --run-dir build/protos/cece_met/run_C48_np6 --category anthro --variable NO --rtol 1e-4

Both files are `tools.inventories.Totals` (the task-2 generator writes the first, MET the second, as
`met_import_totals.yaml` in its run directory: --run-dir names the directory, --actual the file itself).
Records are matched by time stamp: MET records every coupling step, stamped with the provider's export time
(CECE evaluates its streams at the step start), and the inventory records sit on the hourly axis, so every
fifth step of a 720 s run coincides with a record and CECE's linear interpolation equals it there. For each
common stamp and level the relative error |actual - expected| / |expected| is logged (an expected total of
zero is compared absolutely against --atol); the worst record is logged, and the exit status is 0 when every
record is within its tolerance, 1 when one exceeds it (the message names the stamp and the tolerance), 2 for
a usage error (unknown category or variable, no `times` in a file, fewer common stamps than --min-matches, a
level-count mismatch, a --level beyond either file).

--level K compares level K alone (1-based), so a one-level inventory can be checked against an nz-deep
surface export whose flux sits in level 1 (task 6: CECE's exports are all nz deep); --zero-above then also
requires every actual level above K to be exactly zero (exit status 1 otherwise, naming the stamp and level).

--all checks every variable of every stream of a set at every record of MET's totals (issue #30, step 4):

    uv run python -m tools.check_conservation --expected data/C48_realistic/inventories/totals.yaml \
        --run-dir build/run_all --all --streams build/gen/cece_met_all_C48/cece.yaml \
        --rules tools/defaults/conservation_realistic.yaml --rtol 4e-5

The expected total at a step that is not an inventory record is the records' totals blended as CECE blends the
fields (`RecordAxis`): the stream's tintalgo and taxmode come from --streams, what its stamps mean from --rules,
which also gives a stream its own tolerance with the reason and names the variables whose files hold fill
cells (their area sum is not a number, so they are not compared). A one-level inventory is compared with level
1 of a deeper export, whose levels above must be exactly zero. A total that is not a number fails, in both
modes. One line is logged per field, then the count of fields, streams and records.
"""

from __future__ import annotations

import argparse
import calendar
import itertools
import math
import sys
from collections.abc import Sequence
from datetime import datetime, timedelta
from enum import StrEnum, unique
from pathlib import Path
from typing import Literal, get_args

import pydantic
import yaml
from pydantic import model_validator

from tools import cece_yaml as cz
from tools import log
from tools.inventories import CategoryTotals, Totals
from tools.settings import LogLevel, get_settings

logger = log.get_logger("check_conservation")


class UsageError(Exception):
    """A problem with the inputs rather than with conservation (exit status 2)."""


@unique
class TimeLabel(StrEnum):
    """What a record's stamp says about the time the record is valid at."""

    CENTER = "center"
    START = "start"


class RecordAxis(pydantic.BaseModel):
    """A stream's record times as CECE reads them: when each record is valid and what a time between two gets.

    This is CECE's stream policy for a file without time bounds (extern/CECE/src/driver/cece_time_indexing.cpp,
    `decode_axis` and `find_bracket_impl`), restated here so that an expected total exists at every coupling
    step and not only where a step coincides with a record.
    """

    model_config = pydantic.ConfigDict(extra="forbid", frozen=True)

    stamps: list[datetime] = pydantic.Field(
        description="The records' time stamps as the files carry them, ascending (UTC).",
        min_length=1,
    )
    time_label: TimeLabel = pydantic.Field(
        description="center: a record is valid at its stamp, and its interval reaches halfway to its neighbours. "
        "start: the stamp opens the interval (the calendar month when every stamp is a month's first midnight, "
        "else up to the next stamp) and the record is valid at the interval's middle."
    )
    tintalgo: Literal["linear", "nearest"] = pydantic.Field(
        description="linear blends the two records whose valid times bracket the time; nearest holds the record "
        "whose interval has it."
    )
    taxmode: Literal["cycle", "extend", "limit"] = pydantic.Field(
        description="Outside the records: cycle reads the time in the files' year and wraps from the last record "
        "to the first, extend holds the end record, limit refuses."
    )

    @property
    def monthly_starts(self) -> bool:
        """Every stamp is the first midnight of a month (and there is more than one)."""
        return len(self.stamps) > 1 and all(
            (s.day, s.hour, s.minute, s.second) == (1, 0, 0, 0) for s in self.stamps
        )

    def intervals(self) -> list[tuple[datetime, datetime]]:
        """Each record's interval [lower, upper); the end ones mirror the spacing inside the axis."""
        stamps = self.stamps
        if self.time_label is TimeLabel.START:
            if self.monthly_starts:
                return [
                    (s, (s + timedelta(days=calendar.monthrange(s.year, s.month)[1])))
                    for s in stamps
                ]
            upper = [*stamps[1:], stamps[-1] + (stamps[-1] - stamps[-2])]
            return list(zip(stamps, upper, strict=True))
        mids = [a + (b - a) / 2 for a, b in itertools.pairwise(stamps)]
        edges = [
            stamps[0] - (mids[0] - stamps[0]),
            *mids,
            stamps[-1] + (stamps[-1] - mids[-1]),
        ]
        return list(itertools.pairwise(edges))

    def centres(self) -> list[datetime]:
        """The time each record is valid at."""
        if self.time_label is TimeLabel.START:
            return [lower + (upper - lower) / 2 for lower, upper in self.intervals()]
        return list(self.stamps)

    def weights(self, when: datetime) -> tuple[int, int, float]:
        """The two records `when` reads and the weight of the second (the same record twice when one is held)."""
        count = len(self.stamps)
        if count == 1:
            return (0, 0, 0.0)
        centres, intervals = self.centres(), self.intervals()
        first, last = centres[0], centres[-1]
        linear = self.tintalgo == "linear"
        target = when
        if self.taxmode == "cycle":
            # the time in the files' year (a leap day has no counterpart there), then the wrap across its ends
            year = min(max(when.year, self.stamps[0].year), self.stamps[-1].year)
            day = min(when.day, calendar.monthrange(year, when.month)[1])
            target = when.replace(year=year, day=day)
            if target < first or target > last:
                period = first.replace(year=first.year + 1) - first
                if target < first:
                    target += period
                weight = (target - last) / (first + period - last)
                if linear:
                    return (count - 1, 0, weight)
                held = 0 if weight >= 0.5 else count - 1
                return (held, held, 0.0)
        covered = not linear and intervals[0][0] <= target < intervals[-1][1]
        if covered:
            held = max(k for k, (lower, _) in enumerate(intervals) if lower <= target)
            return (held, held, 0.0)
        if target < first or target > last:
            if self.taxmode == "limit":
                raise UsageError(
                    f"{when.isoformat()} is outside the records ({first.isoformat()} to {last.isoformat()}) "
                    "of a stream with taxmode limit"
                )
            target = min(max(target, first), last)
        lower_index = min(
            max(k for k, centre in enumerate(centres) if centre <= target), count - 2
        )
        span = centres[lower_index + 1] - centres[lower_index]
        weight = (target - centres[lower_index]) / span
        if not linear:
            weight = 1.0 if weight >= 0.5 else 0.0
        if weight == 0.0:
            return (lower_index, lower_index, 0.0)
        if weight == 1.0:
            return (lower_index + 1, lower_index + 1, 0.0)
        return (lower_index, lower_index + 1, weight)

    def expected(
        self, records: Sequence[Sequence[float]], when: datetime
    ) -> list[float]:
        """The expected total per level at `when`: the records' totals blended as their fields are."""
        first, second, weight = self.weights(when)
        if weight == 0.0:
            return list(records[first])
        return [
            (1.0 - weight) * a + weight * b
            for a, b in zip(records[first], records[second], strict=True)
        ]


class Comparison(pydantic.BaseModel):
    """One matched record: the stamp, both totals per level and the error per level."""

    model_config = pydantic.ConfigDict(extra="forbid")

    time: datetime = pydantic.Field(
        description="Record time stamp common to both files (UTC)."
    )
    expected: list[float] = pydantic.Field(
        description="Inventory total per level, field times area."
    )
    actual: list[float] = pydantic.Field(
        description="MET total per level, field times area."
    )
    errors: list[float] = pydantic.Field(
        description="Per level: relative error when the expected total is non-zero, else the absolute difference."
    )
    zero_expected: list[bool] = pydantic.Field(
        description="Per level: whether the expected total is zero (the error is then absolute, judged by atol)."
    )
    first_level: int = pydantic.Field(
        default=1,
        description="1-based level number of the first compared level (the --level value, or 1 for all levels).",
    )
    nonzero_above: list[int] = pydantic.Field(
        default_factory=list,
        description="1-based actual levels above the compared one whose total is not exactly zero (--level only).",
    )


class StreamRule(pydantic.BaseModel):
    """What the check of one stream needs that neither totals file nor the set's cece.yaml says."""

    model_config = pydantic.ConfigDict(extra="forbid", frozen=True)

    time_label: TimeLabel = pydantic.Field(
        default=TimeLabel.CENTER,
        description="What a stamp of the stream's files means (RecordAxis.time_label). The files carry no time "
        "bounds, so CECE's time_label auto decides it from the stamps: first-of-month and midnight daily stamps "
        "open their interval, any other is its centre.",
    )
    rtol: float | None = pydantic.Field(
        default=None,
        description="The stream's own relative tolerance; null for the command's --rtol.",
        gt=0,
    )
    reason: str | None = pydantic.Field(
        default=None,
        description="Why the stream has its own tolerance, e.g. a mapping that is not conservative.",
    )
    fill_cells: list[str] = pydantic.Field(
        default_factory=list,
        description="Variables whose files hold fill cells (NaN where the category is masked, as in the real "
        "file): the area sum of such a field is not a number, so it is not compared, and the check requires "
        "that it is not one.",
    )

    @model_validator(mode="after")
    def _a_tolerance_has_a_reason(self) -> StreamRule:
        if self.rtol is not None and not self.reason:
            raise ValueError("a tolerance needs its reason")
        return self


class ConservationRules(pydantic.BaseModel):
    """The streams of a set whose check differs from the default (--rules)."""

    model_config = pydantic.ConfigDict(extra="forbid", frozen=True)

    streams: dict[str, StreamRule] = pydantic.Field(
        default_factory=dict,
        description="Per stream (category) name: its time label and its own tolerance.",
    )

    @classmethod
    def from_yaml(cls, path: Path) -> ConservationRules:
        return cls.model_validate(yaml.safe_load(path.read_text()))


class FieldCheck(pydantic.BaseModel):
    """One export checked at every record of the run (--all)."""

    model_config = pydantic.ConfigDict(extra="forbid")

    category: str = pydantic.Field(description="The stream (category) of the export.")
    variable: str = pydantic.Field(description="The variable of the export.")
    records: int = pydantic.Field(
        description="How many records of the run were compared."
    )
    levels: int = pydantic.Field(description="How many levels were compared.")
    actual_levels: int = pydantic.Field(
        description="How many levels MET's totals have."
    )
    error: float = pydantic.Field(
        description="The error furthest over its tolerance: relative, or absolute where the expected total is zero."
    )
    time: datetime = pydantic.Field(description="The stamp of that error.")
    level: int = pydantic.Field(description="The 1-based level of that error.")
    zero_expected: bool = pydantic.Field(
        description="Whether the expected total there is zero (the error is absolute, judged by atol)."
    )
    rtol: float = pydantic.Field(
        description="The relative tolerance the export was judged by."
    )
    reason: str | None = pydantic.Field(
        description="Why that tolerance is the stream's own; None for the command's."
    )
    exceeded: bool = pydantic.Field(
        description="Whether the error is over its tolerance."
    )
    problem: str | None = pydantic.Field(
        default=None,
        description="What fails the export apart from its error: a level above a surface flux that is not "
        "exactly zero, a total that is not a number, or a number where the rules say fill cells; with its stamp.",
    )
    compared: bool = pydantic.Field(
        default=True,
        description="False for a variable the rules list under fill_cells: its total is not a number.",
    )

    @property
    def name(self) -> str:
        return f"{self.category}/{self.variable}"

    @property
    def conserved(self) -> bool:
        return not self.exceeded and self.problem is None


def _streams(path: Path) -> dict[str, cz.Stream]:
    """The streams of a set's cece.yaml by name (the rest of the file is not read)."""
    try:
        streams = yaml.safe_load(path.read_text())["cece_data"]["streams"]
    except (KeyError, TypeError) as exc:
        raise UsageError(f"{path}: no cece_data.streams") from exc
    return {
        stream.name: stream
        for stream in pydantic.TypeAdapter(list[cz.Stream]).validate_python(streams)
    }


def check_field(
    axis: RecordAxis,
    expected: Sequence[Sequence[float]],
    actual: dict[datetime, list[float]],
    rtol: float,
    atol: float,
) -> tuple[float, datetime, int, bool, bool, int, str | None]:
    """The worst record of one export: error, stamp, level index, zero expected, exceeded; the compared level
    count; the first non-zero level above a surface flux."""
    worst_ratio = -1.0
    found = (0.0, next(iter(actual)), 0, False, False)
    levels = 0
    above: str | None = None
    for when, a in actual.items():
        e = axis.expected(expected, when)
        # NaN compares false with everything, so it is looked for
        unreal = [k + 1 for k, value in enumerate(a) if not math.isfinite(value)]
        if unreal and above is None:
            above = f"the total is not a number at {when.isoformat()} level {unreal[0]}"
        if len(e) == 1 and len(a) > 1:
            # a surface flux in an nz-deep export: level 1 carries it and the levels above are exactly zero
            nonzero = [k + 1 for k in range(1, len(a)) if a[k] != 0.0]
            if nonzero and above is None:
                above = f"level {nonzero[0]} is not zero at {when.isoformat()}"
            a = a[:1]
        elif len(e) != len(a):
            raise UsageError(f"{len(e)} expected levels but {len(a)} actual levels")
        levels = len(e)
        for k, (ev, av) in enumerate(zip(e, a, strict=True)):
            zero = ev == 0.0
            error = abs(av - ev) if zero else abs(av - ev) / abs(ev)
            ratio = error / (atol if zero else rtol)
            if ratio > worst_ratio:
                worst_ratio = ratio
                found = (error, when, k, zero, ratio > 1.0)
    return (*found, levels, above)


def _fill_cells_check(
    category: str, variable: str, totals: dict[datetime, list[float]], rtol: float
) -> FieldCheck:
    """A variable the rules list under fill_cells: not compared, and failed when its total is a number."""
    number = next(
        (when for when, levels in totals.items() if math.isfinite(levels[0])), None
    )
    return FieldCheck(
        category=category,
        variable=variable,
        records=len(totals),
        levels=0,
        actual_levels=len(next(iter(totals.values()))),
        error=0.0,
        time=next(iter(totals)),
        level=1,
        zero_expected=False,
        rtol=rtol,
        reason=None,
        exceeded=False,
        problem=None
        if number is None
        else f"the rules list it under fill_cells, but its total is a number at {number.isoformat()}",
        compared=False,
    )


def compare_all(
    expected_path: Path,
    actual_path: Path,
    streams_path: Path,
    rules: ConservationRules,
    rtol: float,
    atol: float,
) -> list[FieldCheck]:
    """Every variable of every stream of the set, at every record of MET's totals; raises UsageError when a
    stream or one of its variables is missing from a file."""
    expected, actual = Totals.from_yaml(expected_path), Totals.from_yaml(actual_path)
    streams = _streams(streams_path)
    unknown = sorted(set(rules.streams) - set(streams))
    if unknown:
        raise UsageError(
            f"the rules name the streams {', '.join(unknown)}, which {streams_path} does not have"
        )
    for name in actual.categories:
        if name not in streams:
            raise UsageError(
                f"{streams_path}: no stream {name} (it has {', '.join(streams)})"
            )
    checks: list[FieldCheck] = []
    for name, stream in streams.items():
        rule = rules.streams.get(name, StreamRule())
        e_category = _category(expected, name, expected_path)
        if e_category.times is None:
            raise UsageError(f"{expected_path}: category {name} carries no `times`")
        axis = RecordAxis(
            stamps=list(e_category.times),
            time_label=rule.time_label,
            tintalgo=stream.tintalgo,
            taxmode=stream.taxmode,
        )
        names = [v.file for v in stream.variables]
        for variable in rule.fill_cells:
            if variable not in names:
                raise UsageError(
                    f"the rules list {name}/{variable} under fill_cells, which is not a variable of the stream"
                )
        for variable in names:
            hosted = actual.categories.get(name)
            if hosted is None or variable not in hosted.variables:
                raise UsageError(
                    f"{actual_path} has no {name}/{variable}: every variable of every stream is checked"
                )
            field_rtol = rule.rtol if rule.rtol is not None else rtol
            if variable in rule.fill_cells:
                checks.append(
                    _fill_cells_check(
                        name,
                        variable,
                        _records(hosted, variable, actual_path),
                        field_rtol,
                    )
                )
                continue
            try:
                error, when, level, zero, exceeded, levels, above = check_field(
                    axis,
                    list(_records(e_category, variable, expected_path).values()),
                    _records(hosted, variable, actual_path),
                    field_rtol,
                    atol,
                )
            except UsageError as exc:
                raise UsageError(f"{name}/{variable}: {exc}") from exc
            checks.append(
                FieldCheck(
                    category=name,
                    variable=variable,
                    records=len(hosted.variables[variable].records),
                    levels=levels,
                    actual_levels=len(hosted.variables[variable].records[0]),
                    error=error,
                    time=when,
                    level=level + 1,
                    zero_expected=zero,
                    rtol=field_rtol,
                    reason=rule.reason if rule.rtol is not None else None,
                    exceeded=exceeded,
                    problem=above,
                )
            )
    return checks


def report_all(checks: Sequence[FieldCheck], streams: int, atol: float) -> int:
    """Log one line per export and the summary; the exit status."""
    for check in checks:
        if not check.compared:
            if check.problem is None:
                logger.info(
                    "check_conservation: %s %d records, not compared: the file has fill cells, so the total "
                    "is not a number",
                    check.name,
                    check.records,
                )
            else:
                logger.error("check_conservation: %s: %s", check.name, check.problem)
            continue
        span = (
            f"level 1 of {check.actual_levels}"
            if check.levels == 1 and check.actual_levels > 1
            else f"levels 1 to {check.levels}"
        )
        kind = (
            "absolute error (expected total is zero)"
            if check.zero_expected
            else "relative error"
        )
        tolerance = (
            f"atol {atol:.1e}"
            if check.zero_expected
            else f"rtol {check.rtol:.1e}"
            + (f" ({check.reason})" if check.reason else "")
        )
        line = (
            f"check_conservation: {check.name} {check.records} records, {span}, max {kind} {check.error:.3e} "
            f"at {check.time.isoformat()} level {check.level}"
        )
        if check.exceeded:
            logger.error("%s exceeds %s", line, tolerance)
        else:
            logger.info("%s within %s", line, tolerance)
        if check.problem is not None:
            logger.error("check_conservation: %s: %s", check.name, check.problem)
    failed = [check.name for check in checks if not check.conserved]
    skipped = sum(not check.compared for check in checks)
    summary = (
        f"check_conservation: {len(checks)} fields of {streams} streams, "
        f"{sum(check.records for check in checks)} records"
        + (f", {skipped} not compared (fill cells)" if skipped else "")
    )
    if failed:
        logger.error(
            "%s, %d not conserved: %s", summary, len(failed), ", ".join(failed)
        )
        return 1
    logger.info("%s, all within tolerance", summary)
    return 0


def _category(totals: Totals, name: str, path: Path) -> CategoryTotals:
    try:
        return totals.categories[name]
    except KeyError as exc:
        raise UsageError(
            f"{path}: no category {name!r} (has {sorted(totals.categories)})"
        ) from exc


def _records(
    category: CategoryTotals, variable: str, path: Path
) -> dict[datetime, list[float]]:
    if category.times is None:
        raise UsageError(
            f"{path}: the category carries no `times`; regenerate it with the task-4 tooling"
        )
    try:
        records = category.variables[variable].records
    except KeyError as exc:
        raise UsageError(
            f"{path}: no variable {variable!r} (has {sorted(category.variables)})"
        ) from exc
    if len(records) != len(category.times):
        raise UsageError(
            f"{path}: {len(records)} records but {len(category.times)} time stamps for {variable!r}"
        )
    return dict(zip(category.times, records, strict=True))


def compare(
    expected_path: Path,
    actual_path: Path,
    category: str,
    variable: str,
    min_matches: int,
    level: int | None = None,
) -> list[Comparison]:
    """The matched records in time order; raises UsageError when the files cannot be compared."""
    expected = _records(
        _category(Totals.from_yaml(expected_path), category, expected_path),
        variable,
        expected_path,
    )
    actual = _records(
        _category(Totals.from_yaml(actual_path), category, actual_path),
        variable,
        actual_path,
    )
    common = sorted(set(expected) & set(actual))
    if len(common) < min_matches:
        raise UsageError(
            f"only {len(common)} common time stamps between {expected_path} ({len(expected)} records) and "
            f"{actual_path} ({len(actual)} records); at least {min_matches} required"
        )
    comparisons: list[Comparison] = []
    for when in common:
        e, a = expected[when], actual[when]
        nonzero_above: list[int] = []
        if level is not None:
            if level > len(e) or level > len(a):
                raise UsageError(
                    f"{when.isoformat()}: level {level} requested but {len(e)} expected and {len(a)} actual levels"
                )
            nonzero_above = [k + 1 for k in range(level, len(a)) if a[k] != 0.0]
            e, a = [e[level - 1]], [a[level - 1]]
        if len(e) != len(a):
            raise UsageError(
                f"{when.isoformat()}: {len(e)} expected levels but {len(a)} actual levels"
            )
        errors = [
            abs(av - ev) / abs(ev) if ev != 0.0 else abs(av - ev)
            for ev, av in zip(e, a, strict=True)
        ]
        comparisons.append(
            Comparison(
                time=when,
                expected=e,
                actual=a,
                errors=errors,
                zero_expected=[ev == 0.0 for ev in e],
                first_level=level if level is not None else 1,
                nonzero_above=nonzero_above,
            )
        )
    return comparisons


def worst(
    comparisons: Sequence[Comparison], rtol: float, atol: float
) -> tuple[float, datetime, int, bool]:
    """The record and level that exceeds its tolerance by the largest factor.

    Returns the error, its stamp, its level index and whether that tolerance was exceeded (a relative
    error is judged by rtol, the absolute error of a zero-expected record by atol).
    """
    best = (-1.0, comparisons[0].time, 0, False)
    best_ratio = -1.0
    for c in comparisons:
        for k, (err, zero) in enumerate(zip(c.errors, c.zero_expected, strict=True)):
            ratio = err / (atol if zero else rtol)
            if math.isnan(ratio):
                # NaN compares false with everything: a total that is not a number exceeds any tolerance
                return (err, c.time, k, True)
            if ratio > best_ratio:
                best_ratio = ratio
                best = (err, c.time, k, ratio > 1.0)
    return best


def _positive(text: str) -> int:
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError(f"must be a positive integer, got {value}")
    return value


def build_parser() -> argparse.ArgumentParser:
    settings = get_settings()
    parser = argparse.ArgumentParser(
        prog="check_conservation", description=__doc__.split("\n\n")[0]
    )
    parser.add_argument(
        "--expected", required=True, type=Path, help="the generator's totals.yaml"
    )
    which = parser.add_mutually_exclusive_group(required=True)
    which.add_argument("--actual", type=Path, help="MET's totals file")
    which.add_argument(
        "--run-dir",
        type=Path,
        help=f"the run directory holding MET's {settings.met_totals_filename}",
    )
    parser.add_argument("--category", help="category name in both files, e.g. anthro")
    parser.add_argument("--variable", help="variable name in both files, e.g. NO")
    parser.add_argument(
        "--all",
        action="store_true",
        help="check every variable of every stream of --streams at every record of MET's totals, the expected "
        "total between two inventory records filled as CECE fills the field",
    )
    parser.add_argument(
        "--streams",
        type=Path,
        help="with --all: the set's cece.yaml, for each stream's tintalgo and taxmode",
    )
    parser.add_argument(
        "--rules",
        type=Path,
        help="with --all: the streams whose stamps open their interval or that have their own tolerance "
        f"(default {settings.conservation_rules_file})",
    )
    parser.add_argument(
        "--rtol",
        type=float,
        default=settings.conservation_rtol,
        help=f"largest relative error allowed (default {settings.conservation_rtol:g})",
    )
    parser.add_argument(
        "--atol",
        type=float,
        default=settings.conservation_atol,
        help=f"largest absolute error allowed where the expected total is zero (default {settings.conservation_atol:g})",
    )
    parser.add_argument(
        "--min-matches",
        type=int,
        default=settings.conservation_min_matches,
        help=f"smallest number of common time stamps accepted (default {settings.conservation_min_matches})",
    )
    parser.add_argument(
        "--level",
        type=_positive,
        default=None,
        help="compare this level alone (1-based), e.g. 1 for a surface flux in an nz-deep export",
    )
    parser.add_argument(
        "--zero-above",
        action="store_true",
        help="with --level: every actual level above it must be exactly zero",
    )
    parser.add_argument(
        "--log-level",
        default=None,
        choices=get_args(LogLevel),
        help=f"log level (default: $PROTOS_LOG_LEVEL or {settings.log_level})",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(list(sys.argv[1:] if argv is None else argv))
    if args.zero_above and args.level is None:
        parser.error("--zero-above needs --level")
    one_field = [
        option
        for option, value in (
            ("--category", args.category),
            ("--variable", args.variable),
            ("--level", args.level),
        )
        if value is not None
    ]
    if args.all and (one_field or args.streams is None):
        parser.error(
            f"--all takes --streams and not {', '.join(one_field)}"
            if one_field
            else "--all needs --streams"
        )
    if not args.all and (
        args.category is None or args.variable is None or args.streams or args.rules
    ):
        parser.error(
            "one field is --category and --variable; --streams and --rules go with --all"
        )
    log.configure(args.log_level)
    actual = (
        args.actual
        if args.actual is not None
        else args.run_dir / get_settings().met_totals_filename
    )
    if args.all:
        rules_path = (
            args.rules
            if args.rules is not None
            else get_settings().conservation_rules_file
        )
        try:
            rules = (
                ConservationRules.from_yaml(rules_path)
                if rules_path is not None
                else ConservationRules()
            )
            checks = compare_all(
                args.expected, actual, args.streams, rules, args.rtol, args.atol
            )
        except pydantic.ValidationError as exc:
            logger.error("%s or %s: %s", rules_path, args.streams, exc)
            return 2
        except (UsageError, OSError) as exc:
            logger.error("%s", exc)
            return 2
        return report_all(checks, len({check.category for check in checks}), args.atol)
    try:
        comparisons = compare(
            args.expected,
            actual,
            args.category,
            args.variable,
            args.min_matches,
            args.level,
        )
    except (UsageError, OSError, pydantic.ValidationError) as exc:
        logger.error("%s", exc)
        return 2
    for c in comparisons:
        logger.info(
            "%s %s/%s expected %s actual %s relative error %s",
            c.time.isoformat(),
            args.category,
            args.variable,
            " ".join(f"{v:.9e}" for v in c.expected),
            " ".join(f"{v:.9e}" for v in c.actual),
            " ".join(f"{v:.3e}" for v in c.errors),
        )
    if args.zero_above:
        for c in comparisons:
            if c.nonzero_above:
                logger.error(
                    "check_conservation: %s level %d is not zero above level %d (%s/%s)",
                    c.time.isoformat(),
                    c.nonzero_above[0],
                    c.first_level,
                    args.category,
                    args.variable,
                )
                return 1
    error, when, level, exceeded = worst(comparisons, args.rtol, args.atol)
    worst_record = next(c for c in comparisons if c.time == when)
    zero = worst_record.zero_expected[level]
    kind = "absolute error (expected total is zero)" if zero else "relative error"
    tolerance = f"atol {args.atol:.1e}" if zero else f"rtol {args.rtol:.1e}"
    summary = (
        f"check_conservation: {len(comparisons)} matched records, max {kind} {error:.3e} "
        f"at {when.isoformat()} level {worst_record.first_level + level}"
    )
    if exceeded:
        logger.error("%s exceeds %s", summary, tolerance)
        return 1
    logger.info("%s within %s", summary, tolerance)
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
