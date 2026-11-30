"""The corner-ring checker: ring files against the supergrid, across DEs and across decompositions."""

import logging
from pathlib import Path

import netCDF4
import numpy as np
import pytest

from tools import check_corner_ring as ccr
from tools import log

N = 4  # cells per tile side of the fake grid: 5 x 5 corners per tile, a 9 x 9 supergrid
TILES = 2


@pytest.fixture(autouse=True)
def _configured_logger(monkeypatch: pytest.MonkeyPatch) -> None:
    """pytest attaches caplog to the non-propagating project logger only if it is configured before at_level."""
    monkeypatch.setenv("PROTOS_N_TILES", str(TILES))
    log.configure("INFO")


def corner(tile: int, i: int, j: int) -> tuple[float, float]:
    """The fake grid's corner (1-based i, j): distinct per tile, longitudes on both sides of 360 degrees."""
    return 340.0 + 5.0 * i + 0.25 * tile, -40.0 + 20.0 * j + 0.125 * tile


def write_supergrid(fix_dir: Path, tile: int, *, pole: bool = False) -> None:
    m = 2 * N + 1
    with netCDF4.Dataset(fix_dir / f"C{N}_grid.tile{tile}.nc", "w") as ds:
        ds.createDimension("nxp", m)
        ds.createDimension("nyp", m)
        x = ds.createVariable("x", "f8", ("nyp", "nxp"))
        x.standard_name = "geographic_longitude"
        y = ds.createVariable("y", "f8", ("nyp", "nxp"))
        y.standard_name = "geographic_latitude"
        xs = np.full((m, m), -999.0)
        ys = np.full((m, m), -99.0)
        for j in range(1, N + 2):
            for i in range(1, N + 2):
                lon, lat = corner(tile, i, j)
                # the file stores longitudes in 0..360, the grid may hand them back shifted by a turn
                xs[2 * (j - 1), 2 * (i - 1)] = lon % 360.0
                ys[2 * (j - 1), 2 * (i - 1)] = lat
        if pole:
            ys[0, 0] = 90.0
        x[:] = xs
        y[:] = ys


@pytest.fixture
def fix_dir(tmp_path: Path) -> Path:
    path = tmp_path / "fix"
    path.mkdir()
    for tile in range(1, TILES + 1):
        write_supergrid(path, tile)
    return path


def write_ring(
    run_dir: Path,
    pet: int,
    tile: int,
    i0: int,
    j0: int,
    nx: int,
    ny: int,
    *,
    shift: tuple[int, int, float] | None = None,
    lat_at: tuple[int, int, float] | None = None,
) -> Path:
    """A ring file as grid_probe writes it; `shift` adds to one corner's longitude, `lat_at` sets one latitude."""
    run_dir.mkdir(parents=True, exist_ok=True)
    lines = [f"{tile} {i0} {j0} {nx} {ny}"]
    for j in range(j0, j0 + ny + 1):
        for i in range(i0, i0 + nx + 1):
            lon, lat = corner(tile, i, j)
            if shift is not None and (i, j) == shift[:2]:
                lon += shift[2]
            if lat_at is not None and (i, j) == lat_at[:2]:
                lat = lat_at[2]
            lines.append(f"{i} {j} {lon:24.16E} {lat:24.16E}")
    path = run_dir / f"corner_ring_mosaic_pet{pet}.txt"
    path.write_text("\n".join(lines) + "\n")
    return path


def whole_tiles(run_dir: Path) -> Path:
    """One DE per tile: every ring is the tile's whole (N+1) x (N+1) corner array."""
    for tile in range(1, TILES + 1):
        write_ring(run_dir, tile - 1, tile, 1, 1, N, N)
    return run_dir


def split_tiles(run_dir: Path, **first: tuple[int, int, float]) -> Path:
    """Two DEs per tile along j; keyword arguments alter the first ring (the lower DE of tile 1)."""
    pet = 0
    for tile in range(1, TILES + 1):
        for j0 in (1, 1 + N // 2):
            write_ring(
                run_dir, pet, tile, 1, j0, N, N // 2, **(first if pet == 0 else {})
            )
            pet += 1
    return run_dir


def run(fix_dir: Path, *run_dirs: Path, extra: tuple[str, ...] = ()) -> int:
    args = ["--fix-dir", str(fix_dir), "--resolution", f"C{N}", *extra]
    for run_dir in run_dirs:
        args += ["--run-dir", str(run_dir)]
    return ccr.main(args)


def test_matching_rings_pass(
    fix_dir: Path, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    whole = whole_tiles(tmp_path / "np2")
    split = split_tiles(tmp_path / "np4")
    with caplog.at_level(logging.INFO, logger="protos"):
        assert run(fix_dir, whole, split) == 0
    text = caplog.text
    # 2 tiles x 25 corners; the split run holds the shared row twice
    assert "np2: 2 rings, 50 corners, 50 distinct" in text
    assert "np4: 4 rings, 60 corners, 50 distinct" in text
    assert "max |dlon| 0.000e+00" in text
    assert "0 differ from" in text


def test_read_ring_returns_the_block(tmp_path: Path) -> None:
    ring = ccr.read_ring(write_ring(tmp_path, 3, 2, 1, 3, N, 2))
    assert (ring.tile, ring.i0, ring.j0, ring.nx, ring.ny) == (2, 1, 3, N, 2)
    assert len(ring.lon) == len(ring.lat) == (N + 1) * 3
    assert (ring.lon[0], ring.lat[0]) == corner(2, 1, 3)
    assert (ring.lon[-1], ring.lat[-1]) == corner(2, N + 1, 5)


def test_a_corner_off_the_supergrid_fails(
    fix_dir: Path, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    run_dir = split_tiles(tmp_path / "np4", shift=(2, 2, 1e-3))
    with caplog.at_level(logging.INFO, logger="protos"):
        assert run(fix_dir, run_dir) == 1
    assert "max |dlon| 1.000e-03" in caplog.text
    assert "exceeds" in caplog.text


def test_a_latitude_off_the_supergrid_fails(fix_dir: Path, tmp_path: Path) -> None:
    lon, lat = corner(1, 2, 2)
    assert lon  # the corner exists
    assert run(fix_dir, split_tiles(tmp_path / "np4", lat_at=(2, 2, lat + 1e-3))) == 1


def test_the_tolerance_is_an_argument(fix_dir: Path, tmp_path: Path) -> None:
    run_dir = split_tiles(tmp_path / "np4", shift=(2, 2, 1e-3))
    assert run(fix_dir, run_dir, extra=("--atol-deg", "1e-2")) == 0


def test_two_des_disagreeing_on_a_shared_corner_fail(
    fix_dir: Path, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    # (2, 3) is on the row both DEs of tile 1 hold; the change is far inside the tolerance
    run_dir = split_tiles(tmp_path / "np4", shift=(2, 3, 1e-9))
    with caplog.at_level(logging.INFO, logger="protos"):
        assert run(fix_dir, run_dir) == 1
    assert "1 shared corner(s) differ between DEs" in caplog.text


def test_a_decomposition_differing_from_the_reference_fails(
    fix_dir: Path, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    whole = whole_tiles(tmp_path / "np2")
    split = split_tiles(tmp_path / "np4", shift=(2, 2, 1e-9))
    with caplog.at_level(logging.INFO, logger="protos"):
        assert run(fix_dir, whole, split) == 1
    assert "1 differ from" in caplog.text


def test_missing_corners_fail(
    fix_dir: Path, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    run_dir = tmp_path / "np1"
    write_ring(run_dir, 0, 1, 1, 1, N, N)  # tile 2 is absent
    with caplog.at_level(logging.INFO, logger="protos"):
        assert run(fix_dir, run_dir) == 1
    assert "25 of 50 corners missing" in caplog.text


def test_longitude_is_not_compared_at_a_pole(tmp_path: Path) -> None:
    fix = tmp_path / "fix"
    fix.mkdir()
    write_supergrid(fix, 1, pole=True)
    write_supergrid(fix, 2)
    run_dir = tmp_path / "np2"
    write_ring(run_dir, 0, 1, 1, 1, N, N, shift=(1, 1, 77.0), lat_at=(1, 1, 90.0))
    write_ring(run_dir, 1, 2, 1, 1, N, N)
    assert run(fix, run_dir) == 0


@pytest.mark.parametrize(
    ("content", "message"),
    [
        ("", "empty"),
        ("1 1 1\n", "header"),
        ("1 1 1 x 2\n", "header"),
        ("1 1 1 1 1\n1 1 0.0 0.0\n", "4 corners"),
        (
            "1 1 1 1 1\n1 1 0.0 0.0\n2 1 0.0 0.0\n1 2 0.0 0.0\n3 2 0.0 0.0\n",
            "expected corner 2,2",
        ),
        (
            "1 1 1 1 1\n1 1 0.0 0.0\n2 1 0.0 0.0\n1 2 0.0 0.0\n2 2 0.0\n",
            "line 5",
        ),
        (
            "0 1 1 1 1\n1 1 0.0 0.0\n2 1 0.0 0.0\n1 2 0.0 0.0\n2 2 0.0 0.0\n",
            "tile",
        ),
    ],
)
def test_a_malformed_ring_file_is_a_usage_error(
    fix_dir: Path,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    content: str,
    message: str,
) -> None:
    run_dir = tmp_path / "np1"
    run_dir.mkdir()
    (run_dir / "corner_ring_mosaic_pet0.txt").write_text(content)
    with caplog.at_level(logging.INFO, logger="protos"):
        assert run(fix_dir, run_dir) == 2
    assert message in caplog.text


def test_a_run_directory_without_rings_is_a_usage_error(
    fix_dir: Path, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    (tmp_path / "empty").mkdir()
    with caplog.at_level(logging.INFO, logger="protos"):
        assert run(fix_dir, tmp_path / "empty") == 2
    assert "no corner_ring_mosaic_pet*.txt" in caplog.text


def test_a_ring_outside_the_tile_is_a_usage_error(
    fix_dir: Path, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    run_dir = tmp_path / "np1"
    write_ring(run_dir, 0, 1, 2, 1, N, N)  # i runs to N + 2
    with caplog.at_level(logging.INFO, logger="protos"):
        assert run(fix_dir, run_dir) == 2
    assert "outside" in caplog.text


def test_an_unknown_tile_is_a_usage_error(fix_dir: Path, tmp_path: Path) -> None:
    run_dir = tmp_path / "np1"
    write_ring(run_dir, 0, TILES + 1, 1, 1, N, N)
    assert run(fix_dir, run_dir) == 2


def test_a_missing_supergrid_is_a_usage_error(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    (tmp_path / "fix").mkdir()
    with caplog.at_level(logging.INFO, logger="protos"):
        assert run(tmp_path / "fix", whole_tiles(tmp_path / "np2")) == 2
    assert f"C{N}_grid.tile1.nc" in caplog.text


def test_a_supergrid_of_the_wrong_size_is_a_usage_error(
    fix_dir: Path, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    for tile in range(1, TILES + 1):  # the C4 files under a C8 name
        (fix_dir / f"C8_grid.tile{tile}.nc").write_bytes(
            (fix_dir / f"C{N}_grid.tile{tile}.nc").read_bytes()
        )
    args = ["--fix-dir", str(fix_dir), "--resolution", "C8"]
    args += ["--run-dir", str(whole_tiles(tmp_path / "np2"))]
    with caplog.at_level(logging.INFO, logger="protos"):
        assert ccr.main(args) == 2
    assert "expected (17, 17)" in caplog.text


def test_a_resolution_that_is_not_c_number_is_a_usage_error(
    fix_dir: Path, tmp_path: Path
) -> None:
    args = ["--fix-dir", str(fix_dir), "--resolution", "48"]
    args += ["--run-dir", str(whole_tiles(tmp_path / "np2"))]
    assert ccr.main(args) == 2
