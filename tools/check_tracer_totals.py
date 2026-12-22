"""Compare the tracer totals of two runs, tracer by tracer and record by record (issue #30).

    uv run python -m tools.check_tracer_totals --expected <run dir of the reference> --actual <run dir> --rtol 1e-3

MET writes `met_tracer_totals.yaml` in the run directory of every run in which CATChem runs, through its
NUOPC cap or through CCPP: the global mass of each tracer, kg, after every step (`tools.inventories.Totals`,
category `tracers`, one total per record). --expected and --actual name the file or its run directory. The
two files must total the same tracers at the same times. For each tracer the largest relative difference
|actual - expected| / |expected| over the records is logged; where the expected total is zero the difference
is absolute, against --atol. The exit status is 0 when every record is within its tolerance, 1 when one is
not (each such tracer is named, with the stamp and both totals), 2 for a usage error: an unreadable file, a
missing category, different tracers or times, records that are not one total each, or expected totals that
are all zero (two runs in which nothing happened would otherwise compare equal).
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from typing import get_args

import pydantic

from tools import log
from tools.inventories import CategoryTotals, Totals
from tools.settings import LogLevel, get_settings

logger = log.get_logger("check_tracer_totals")
CATEGORY = "tracers"  # proto_met.F90 TRACER_CATEGORY


class UsageError(Exception):
    """A problem with the inputs rather than a difference between the runs (exit status 2)."""


class TracerComparison(pydantic.BaseModel):
    """One tracer: its record furthest from the reference."""

    model_config = pydantic.ConfigDict(extra="forbid")

    tracer: str = pydantic.Field(description="The tracer's name.")
    records: int = pydantic.Field(description="Number of records compared.")
    nonzero: bool = pydantic.Field(
        description="Whether any expected total of the tracer is non-zero."
    )
    relative: float = pydantic.Field(
        description="Largest relative difference over the records whose expected total is non-zero (0 without one)."
    )
    relative_time: datetime | None = pydantic.Field(
        description="Stamp of that record; None when every expected total is zero."
    )
    relative_expected: float = pydantic.Field(
        description="Expected total of that record, kg."
    )
    relative_actual: float = pydantic.Field(
        description="Actual total of that record, kg."
    )
    absolute: float = pydantic.Field(
        description="Largest absolute difference, kg, over the records whose expected total is zero (0 without one)."
    )
    absolute_time: datetime | None = pydantic.Field(
        description="Stamp of that record; None when no expected total is zero."
    )

    def failures(self, rtol: float, atol: float) -> list[str]:
        """What puts the tracer outside the tolerances, one line each."""
        lines = []
        if self.relative > rtol and self.relative_time is not None:
            lines.append(
                f"{self.tracer} differs by {self.relative:.3e} at {self.relative_time.isoformat()} (expected "
                f"{self.relative_expected:.9e}, actual {self.relative_actual:.9e}), above --rtol {rtol:.3e}"
            )
        if self.absolute > atol and self.absolute_time is not None:
            lines.append(
                f"{self.tracer} differs by {self.absolute:.3e} kg at {self.absolute_time.isoformat()} where the "
                f"expected total is zero, above --atol {atol:.3e}"
            )
        return lines


def totals_file(path: Path) -> Path:
    """The totals file a path names: the file itself, or MET's file in a run directory."""
    return path / get_settings().met_tracer_totals_filename if path.is_dir() else path


def _series(path: Path) -> tuple[list[datetime], dict[str, list[float]]]:
    """The stamps and, per tracer, one total per stamp."""
    doc = Totals.from_yaml(path)
    if CATEGORY not in doc.categories:
        raise UsageError(
            f"{path} has no category {CATEGORY} (it has {', '.join(doc.categories) or 'none'})"
        )
    category: CategoryTotals = doc.categories[CATEGORY]
    if category.times is None:
        raise UsageError(f"{path}: category {CATEGORY} has no times")
    series: dict[str, list[float]] = {}
    for name, variable in category.variables.items():
        if len(variable.records) != len(category.times):
            raise UsageError(
                f"{path}: {name} has {len(variable.records)} records for {len(category.times)} times"
            )
        for record in variable.records:
            if len(record) != 1:
                raise UsageError(
                    f"{path}: {name} has {len(record)} levels in a record; one total per record expected"
                )
        series[name] = [record[0] for record in variable.records]
    return list(category.times), series


def compare(expected: Path, actual: Path) -> list[TracerComparison]:
    """One comparison per tracer, in the reference file's order."""
    times, reference = _series(expected)
    other_times, other = _series(actual)
    if set(reference) != set(other):
        raise UsageError(
            "the two files total different tracers: only expected: "
            f"{', '.join(sorted(set(reference) - set(other))) or 'none'}; only actual: "
            f"{', '.join(sorted(set(other) - set(reference))) or 'none'}"
        )
    if times != other_times:
        raise UsageError(
            f"the two files' records are not at the same times ({len(times)} from {times[0].isoformat()} and "
            f"{len(other_times)} from {other_times[0].isoformat()})"
        )
    comparisons = []
    for tracer, values in reference.items():
        relative, relative_at = 0.0, None
        absolute, absolute_at = 0.0, None
        for index, (want, got) in enumerate(zip(values, other[tracer], strict=True)):
            difference = abs(got - want)
            if want != 0.0:
                if relative_at is None or difference / abs(want) > relative:
                    relative, relative_at = difference / abs(want), index
            elif absolute_at is None or difference > absolute:
                absolute, absolute_at = difference, index
        comparisons.append(
            TracerComparison(
                tracer=tracer,
                records=len(values),
                nonzero=relative_at is not None,
                relative=relative,
                relative_time=None if relative_at is None else times[relative_at],
                relative_expected=0.0 if relative_at is None else values[relative_at],
                relative_actual=0.0
                if relative_at is None
                else other[tracer][relative_at],
                absolute=absolute,
                absolute_time=None if absolute_at is None else times[absolute_at],
            )
        )
    if not any(c.nonzero for c in comparisons):
        raise UsageError(
            f"{expected}: every expected total is zero: nothing was compared"
        )
    return comparisons


def build_parser() -> argparse.ArgumentParser:
    settings = get_settings()
    parser = argparse.ArgumentParser(
        prog="check_tracer_totals",
        description="Compare the tracer totals MET wrote in two runs (issue #30).",
    )
    parser.add_argument(
        "--expected",
        type=Path,
        required=True,
        help=f"the reference run's {settings.met_tracer_totals_filename}, or its run directory",
    )
    parser.add_argument(
        "--actual",
        type=Path,
        required=True,
        help=f"the compared run's {settings.met_tracer_totals_filename}, or its run directory",
    )
    parser.add_argument(
        "--rtol",
        type=float,
        default=settings.tracer_totals_rtol,
        help=f"largest relative difference allowed (default {settings.tracer_totals_rtol:g})",
    )
    parser.add_argument(
        "--atol",
        type=float,
        default=settings.tracer_totals_atol,
        help=f"largest difference, kg, allowed where the expected total is zero (default {settings.tracer_totals_atol:g})",
    )
    parser.add_argument(
        "--log-level",
        default=None,
        choices=get_args(LogLevel),
        help=f"log level (default: $PROTOS_LOG_LEVEL or {settings.log_level})",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(list(sys.argv[1:] if argv is None else argv))
    log.configure(args.log_level)
    try:
        if args.rtol < 0 or args.atol < 0:
            raise UsageError("--rtol and --atol must not be negative")
        comparisons = compare(totals_file(args.expected), totals_file(args.actual))
    except (UsageError, OSError, pydantic.ValidationError) as exc:
        logger.error("%s", exc)
        return 2
    failures: list[str] = []
    for c in comparisons:
        if c.nonzero:
            logger.info(
                "%s: %d records, largest relative difference %.3e",
                c.tracer,
                c.records,
                c.relative,
            )
        else:
            logger.info("%s: %d records, zero in both", c.tracer, c.records)
        failures += c.failures(args.rtol, args.atol)
    logger.info(
        "%d of %d tracers are non-zero; largest relative difference %.3e",
        sum(c.nonzero for c in comparisons),
        len(comparisons),
        max(c.relative for c in comparisons),
    )
    for failure in failures:
        logger.error("%s", failure)
    return 1 if failures else 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
