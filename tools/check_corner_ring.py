"""Compare the corner rings grid_probe wrote with the supergrid tiles the grid was created from.

    uv run python -m tools.check_corner_ring --fix-dir data/C48/fix --resolution C48 \
        --run-dir build/tests/grid_probe/run_np6 --run-dir build/tests/grid_probe/run_np12

A ring is the closed (nx+1) x (ny+1) block of cell corners one DE hands CECE: the corners the DE owns plus,
with several DEs per tile, the row, column and far corner it receives from its neighbours through the corner
halo (CECE issue 163). grid_probe writes one file per PET in its run directory: a header `tile i0 j0 nx ny`
(the tile and the tile-global index of the block's first cell) and one line `i j lon lat` per corner, i
fastest. Three things are checked for every --run-dir:

- every corner equals the supergrid's value at every second point (corner i, j is supergrid point 2i-1, 2j-1)
  within --atol-deg; longitudes are compared modulo a turn and not at all at a pole;
- two DEs that hold the same corner hold the same bits;
- every corner of every tile is present, and its bits equal those of the first --run-dir (the reference: with
  one DE per tile no corner comes from a halo).

The exit status is 0 when all hold, 1 when one does not (the message says which), 2 for a usage error (no ring
files, a malformed ring, a ring outside its tile, a missing or wrongly sized supergrid file).
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import get_args

import numpy as np
import pydantic
from numpy.typing import NDArray

from tools import fixfiles, log
from tools.settings import LogLevel, get_settings

logger = log.get_logger("check_corner_ring")

Corners = dict[int, tuple[NDArray[np.float64], NDArray[np.float64]]]
Values = dict[tuple[int, int, int], tuple[float, float]]


class UsageError(Exception):
    """A problem with the inputs rather than with the corners (exit status 2)."""


class Ring(pydantic.BaseModel):
    """One DE's corner ring as grid_probe wrote it."""

    model_config = pydantic.ConfigDict(extra="forbid")

    path: Path = pydantic.Field(description="The ring file.")
    tile: int = pydantic.Field(description="Tile the DE lies on, 1-based.", ge=1)
    i0: int = pydantic.Field(
        description="Tile-global i index of the block's first cell, 1-based.", ge=1
    )
    j0: int = pydantic.Field(
        description="Tile-global j index of the block's first cell, 1-based.", ge=1
    )
    nx: int = pydantic.Field(description="Cells of the block along i.", ge=1)
    ny: int = pydantic.Field(description="Cells of the block along j.", ge=1)
    lon: list[float] = pydantic.Field(
        description="Corner longitudes, degrees, (ny+1) rows of (nx+1), i fastest."
    )
    lat: list[float] = pydantic.Field(
        description="Corner latitudes, degrees, in the order of lon."
    )


class RunReport(pydantic.BaseModel):
    """What one run directory's rings show."""

    model_config = pydantic.ConfigDict(extra="forbid")

    name: str = pydantic.Field(description="Name of the run directory.")
    rings: int = pydantic.Field(description="Ring files read (one per PET).")
    corners: int = pydantic.Field(description="Corners over all rings.")
    distinct: int = pydantic.Field(
        description="Distinct corners by tile and index; smaller than corners when DEs share corners."
    )
    expected: int = pydantic.Field(
        description="Corners of the whole grid: tiles times (N+1) squared."
    )
    max_lon_error: float = pydantic.Field(
        description="Largest longitude difference from the supergrid, degrees, modulo a turn, poles excluded."
    )
    max_lat_error: float = pydantic.Field(
        description="Largest latitude difference from the supergrid, degrees."
    )
    shared_mismatches: int = pydantic.Field(
        description="Corners two DEs hold with different bits."
    )
    reference_mismatches: int = pydantic.Field(
        description="Distinct corners whose bits differ from the reference run's, or that the reference lacks."
    )

    @property
    def missing(self) -> int:
        """Corners of the grid no ring holds."""
        return self.expected - self.distinct


def read_ring(path: Path) -> Ring:
    """Parse one ring file; raises UsageError when it is not what grid_probe writes."""
    lines = path.read_text().splitlines()
    if not lines:
        raise UsageError(f"{path}: the ring file is empty")
    try:
        tile, i0, j0, nx, ny = (int(word) for word in lines[0].split())
    except ValueError as exc:
        raise UsageError(
            f"{path}: the header must be `tile i0 j0 nx ny`, got {lines[0]!r}"
        ) from exc
    count = (nx + 1) * (ny + 1)
    if len(lines) - 1 != count:
        raise UsageError(
            f"{path}: a {nx}x{ny} block has {count} corners, the file holds {len(lines) - 1}"
        )
    lon: list[float] = []
    lat: list[float] = []
    for k, line in enumerate(lines[1:]):
        want = (i0 + k % (nx + 1), j0 + k // (nx + 1))
        try:
            i_text, j_text, lon_text, lat_text = line.split()
            got = (int(i_text), int(j_text))
            lon.append(float(lon_text))
            lat.append(float(lat_text))
        except ValueError as exc:
            raise UsageError(
                f"{path}: line {k + 2} is not `i j lon lat`: {line!r}"
            ) from exc
        if got != want:
            raise UsageError(
                f"{path}: line {k + 2} holds corner {got[0]},{got[1]}, expected corner {want[0]},{want[1]}"
            )
    try:
        return Ring(path=path, tile=tile, i0=i0, j0=j0, nx=nx, ny=ny, lon=lon, lat=lat)
    except pydantic.ValidationError as exc:
        raise UsageError(f"{path}: {exc}") from exc


def read_run(run_dir: Path) -> list[Ring]:
    """Every ring of a run directory, in file-name order."""
    pattern = get_settings().corner_ring_glob
    paths = sorted(run_dir.glob(pattern))
    if not paths:
        raise UsageError(f"{run_dir}: no {pattern} file (did grid_probe run there?)")
    return [read_ring(path) for path in paths]


def read_corners(fix_dir: Path, resolution: str) -> Corners:
    """Per tile, the (N+1) x (N+1) corner longitudes and latitudes of the supergrid, indexed [j-1, i-1]."""
    if not (resolution.startswith("C") and resolution[1:].isdigit()):
        raise UsageError(f"resolution must look like C48, got {resolution!r}")
    n = int(resolution[1:])
    expected = (2 * n + 1, 2 * n + 1)
    corners: Corners = {}
    for tile in range(1, get_settings().n_tiles + 1):
        path = fix_dir / f"{resolution}_grid.tile{tile}.nc"
        try:
            with fixfiles._open(path) as ds:
                x = fixfiles._var_by_standard_name(ds, "geographic_longitude", path)
                y = fixfiles._var_by_standard_name(ds, "geographic_latitude", path)
                if tuple(x.shape) != expected or tuple(y.shape) != expected:
                    raise UsageError(
                        f"{path}: supergrid shape is {tuple(x.shape)}, expected {expected}"
                    )
                corners[tile] = (
                    np.asarray(x[::2, ::2], dtype=np.float64),
                    np.asarray(y[::2, ::2], dtype=np.float64),
                )
        except fixfiles.FixFileError as exc:
            raise UsageError(str(exc)) from exc
    return corners


def check_run(
    run_dir: Path, corners: Corners, reference: Values | None, atol_deg: float
) -> tuple[RunReport, Values]:
    """Compare one run directory's rings; returns the report and the corner values by (tile, i, j)."""
    rings = read_run(run_dir)
    values: Values = {}
    max_lon = max_lat = 0.0
    total = shared = 0
    for ring in rings:
        if ring.tile not in corners:
            raise UsageError(
                f"{ring.path}: tile {ring.tile} is not one of {sorted(corners)}"
            )
        x, y = corners[ring.tile]
        rows = slice(ring.j0 - 1, ring.j0 + ring.ny)
        cols = slice(ring.i0 - 1, ring.i0 + ring.nx)
        shape = (ring.ny + 1, ring.nx + 1)
        if x[rows, cols].shape != shape:
            raise UsageError(
                f"{ring.path}: block i={ring.i0}..{ring.i0 + ring.nx} j={ring.j0}..{ring.j0 + ring.ny} lies "
                f"outside the tile's {x.shape[1]}x{x.shape[0]} corners"
            )
        lon = np.array(ring.lon).reshape(shape)
        lat = np.array(ring.lat).reshape(shape)
        away_from_pole = np.abs(y[rows, cols]) < 90.0 - atol_deg
        turn = np.abs((lon - x[rows, cols] + 180.0) % 360.0 - 180.0)
        max_lon = max(max_lon, float(np.max(np.where(away_from_pole, turn, 0.0))))
        max_lat = max(max_lat, float(np.max(np.abs(lat - y[rows, cols]))))
        total += lon.size
        for b in range(ring.ny + 1):
            for a in range(ring.nx + 1):
                key = (ring.tile, ring.i0 + a, ring.j0 + b)
                value = (float(lon[b, a]), float(lat[b, a]))
                if values.setdefault(key, value) != value:
                    shared += 1
    n_corners = next(iter(corners.values()))[0].size
    differing = (
        0
        if reference is None
        else sum(1 for key, value in values.items() if reference.get(key) != value)
    )
    report = RunReport(
        name=run_dir.name,
        rings=len(rings),
        corners=total,
        distinct=len(values),
        expected=len(corners) * n_corners,
        max_lon_error=max_lon,
        max_lat_error=max_lat,
        shared_mismatches=shared,
        reference_mismatches=differing,
    )
    return report, values


def build_parser() -> argparse.ArgumentParser:
    settings = get_settings()
    parser = argparse.ArgumentParser(
        prog="check_corner_ring", description=__doc__.split("\n\n")[0]
    )
    parser.add_argument(
        "--fix-dir",
        required=True,
        type=Path,
        help="directory of the <resolution>_grid.tile<t>.nc supergrid files",
    )
    parser.add_argument("--resolution", required=True, help="e.g. C48")
    parser.add_argument(
        "--run-dir",
        required=True,
        type=Path,
        action="append",
        help=f"a grid_probe run directory holding {settings.corner_ring_glob}; repeatable, the first is the reference",
    )
    parser.add_argument(
        "--atol-deg",
        type=float,
        default=settings.corner_ring_atol_deg,
        help=f"largest difference from the supergrid allowed, degrees (default {settings.corner_ring_atol_deg:g})",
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
    reference: Values | None = None
    reference_name = args.run_dir[0].name
    failed = False
    try:
        corners = read_corners(args.fix_dir, args.resolution)
        for run_dir in args.run_dir:
            report, values = check_run(run_dir, corners, reference, args.atol_deg)
            if reference is None:
                reference = values
            summary = (
                f"check_corner_ring: {report.name}: {report.rings} rings, {report.corners} corners, "
                f"{report.distinct} distinct; max |dlon| {report.max_lon_error:.3e} max |dlat| "
                f"{report.max_lat_error:.3e} deg from the supergrid; {report.shared_mismatches} shared corner(s) "
                f"differ between DEs; {report.missing} of {report.expected} corners missing; "
                f"{report.reference_mismatches} differ from {reference_name}"
            )
            off_grid = max(report.max_lon_error, report.max_lat_error) > args.atol_deg
            if (
                off_grid
                or report.shared_mismatches
                or report.missing
                or report.reference_mismatches
            ):
                failed = True
                logger.error(
                    "%s%s",
                    summary,
                    f"; exceeds atol {args.atol_deg:.1e} deg" if off_grid else "",
                )
            else:
                logger.info("%s; within atol %.1e deg", summary, args.atol_deg)
    except (UsageError, OSError) as exc:
        logger.error("%s", exc)
        return 2
    return 1 if failed else 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
