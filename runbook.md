# Runbook

How to build the image, run each CI job locally, and what the image contains. Commands here are the ones that were actually run; see `design.md` in the tasking repository for the why.

## 1. Base image

`noaaepic/ufschem-spack-base-ubuntu-gcc-13-dev:latest` (the `develop` prerelease build of [ufs-chem-container](https://github.com/ufs-community/ufs-chem-container)), index digest `sha256:bcca9993e1d88824c0f620fd43c3d29575b588ea06fad9f004dd0ea9ef460b61`, built 2026-09-23, 5.1 GB, **`linux/amd64` only**. Ubuntu 24.04, spack-stack `37c009d` (2.1.1), spack environment `ufschem`. Inspected 2026-10-26 with `spack find -lv` and `esmf.mk` inside the image.

| Component | Version | Provider | Notes |
| --- | --- | --- | --- |
| ESMF | 8.9.1 (`ESMF_VERSION_STRING=8.9.1 beta snapshot`, git `6a09112`) | spack | `+shared +mpi +netcdf +openmp +external-parallelio`, `ESMF_COMM=openmpi`, `ESMF_PIO=1`, `ESMF_YAMLCPP=1` (yaml-cpp compiled into libesmf), `ESMF_MOAB=1`; both `libesmf.a` and `libesmf.so` installed |
| OpenMPI | 4.1.6 | apt (`libopenmpi-dev`), spack external | |
| GCC / gfortran | 13.3.0 | apt | the only spack compiler |
| netCDF-C | 4.9.3 | spack | `+mpi`; apt's `libnetcdf-dev` 4.9.2 is also installed (see caveats) |
| netCDF-Fortran | 4.6.1 | spack | apt's `libnetcdff-dev` also installed |
| HDF5 | 1.14.6 | spack | `+mpi` |
| parallelio / pnetcdf | 2.6.5 / 1.14.0 | spack | |
| yaml-cpp | 0.8.0 | spack | shared; satisfies CECE's `find_package(yaml-cpp 0.8 CONFIG)` |
| CMake | 3.28.3 | apt | Ninja 1.11 also installed |
| Python | 3.12.3 | apt, spack external | no uv in the base |
| Kokkos | absent | | added by this image, see below |
| GTest / RapidCheck | absent | | CECE's and CATChem's test suites are not built |

Paths:

- Spack environment view (everything spack-built): `/opt/ufschem/spack-stack/spack/var/spack/environments/ufschem/.spack-env/view` (`bin/`, `lib/`, `include/`, `lib/cmake/`).
- `ESMFMKFILE=<view>/lib/esmf.mk`.
- The base image sets these only through `~/.bashrc` (`spack env activate ufschem`), i.e. for interactive shells. This image's `Dockerfile` sets `SPACK_VIEW`, `ESMFMKFILE`, `PATH`, `CMAKE_PREFIX_PATH` and `LD_LIBRARY_PATH` as `ENV`, so `docker run … sh -c` sees them too.

## 2. What this image adds (`Dockerfile`)

Stages: `base` → `python`, `kokkos`, `cece`, `catchem` (independent, built in parallel) → `final`.

| Piece | Where | How |
| --- | --- | --- |
| uv 0.10.7 | `/usr/local/bin/uv` | copied from `ghcr.io/astral-sh/uv:0.10.7`; `UV_PYTHON=/usr/bin/python3` (3.12.3), `UV_PROJECT_ENVIRONMENT=/opt/venv`, `PRE_COMMIT_HOME=/opt/pre-commit` |
| Python tooling | `/opt/venv`, `/opt/pre-commit` | `uv sync --frozen --no-install-project` from `pyproject.toml`/`uv.lock`; pre-commit hook environments pre-baked |
| Kokkos 5.1.1 | `/opt/kokkos` (`KOKKOS_ROOT`) | release tarball, `-DCMAKE_CXX_STANDARD=20 -DKokkos_ENABLE_SERIAL=ON -DKokkos_ENABLE_OPENMP=ON -DCMAKE_POSITION_INDEPENDENT_CODE=ON`, Release |
| CECE (`extern/CECE`) | `/opt/cece/src`, `/opt/cece/build`, `/opt/cece/install` (`CECE_ROOT=/opt/cece`) | the superbuild's `cece` target since 2026-11-30 (section 20): Ninja, RelWithDebInfo, `-DENABLE_ESMF=ON -DCECE_BUILD_TESTING=OFF` from its recipe, and the image's own `-DCECE_MPIEXEC_CONTAINER_FLAGS=ON -DKokkos_ROOT=/opt/kokkos -DCMAKE_DISABLE_FIND_PACKAGE_netCDF=ON` (see caveats: netCDF); configure output in `/opt/cece/configure.log` |
| CATChem (`extern/CATChem`) | `/opt/catchem/src`, `/opt/catchem/build`, `/opt/catchem/install` (`CATCHEM_ROOT=/opt/catchem`) | **Unix Makefiles** (Ninja rejects the duplicate `.mod` outputs of `NUOPC_CATChem_cap` and `cc_nuopc`), RelWithDebInfo; the superbuild's `catchem` target since 2026-11-30 (section 20), with its recipe `-DCATCHEM_BUILD_NUOPC=ON -DCATCHEM_BUILD_TESTING=OFF -DCATCHEM_ENABLE_KOKKOS=ON -DCATCHEM_BUILD_MUSICA=OFF -DCATCHEM_USE_SYSTEM_YAML_CPP=ON` against `/opt/kokkos` and the spack view's yaml-cpp (until then: Kokkos off and the vendored yaml-cpp); configure output in `/opt/catchem/configure.log` |
| Prototype sources | `/opt/protos/src` | `COPY .`, the last layer; CI and `tools/ci.sh` bind-mount the live checkout at `/repo` instead |

MPI as root in the container: `OMPI_ALLOW_RUN_AS_ROOT=1`, `OMPI_ALLOW_RUN_AS_ROOT_CONFIRM=1`, `OMPI_MCA_rmaps_base_oversubscribe=1` for any `mpirun`, and `PROTOS_MPIEXEC_PREFLAGS="--allow-run-as-root;--oversubscribe"`, which the top-level `CMakeLists.txt` copies into `MPIEXEC_PREFLAGS` when that cache variable is empty.

Artefacts to expect (checked after the build, section 6):

- `/opt/cece/build/bin/cece_nuopc_app`, `/opt/cece/install/bin/cece_nuopc_app`, `/opt/cece/build/lib/libcece_nuopc_cap.a`
- `/opt/catchem/build/libcc_nuopc.a` and `/opt/catchem/build/include/*.mod` (`cc_nuopc` has no install rule; consumers link the build tree)
- `/opt/kokkos/lib/cmake/Kokkos/KokkosConfig.cmake`

## 3. Build the image locally

Always with the Docker Build Cloud builder (`cloud-bkrlps-cece-builder`, amd64 node; the base image has no arm64 variant):

```bash
tools/ci.sh build
```

which is `BUILDX_BUILDER=cloud-bkrlps-cece-builder docker compose build`; the image lands in the local daemon as `ufs-chem-coupling-protos:dev`. Fallback if compose does not load it: `docker buildx build --builder cloud-bkrlps-cece-builder --platform linux/amd64 --load -t ufs-chem-coupling-protos:dev .`. A single stage can be built for debugging with `--target cece` (or `catchem`, `kokkos`, `python`) and `--progress=plain`.

The build context is the checkout minus `.dockerignore` (`.git`, build trees, `.venv`, `design/`, `data/`): about 70 MB with both submodules.

**Incremental model builds.** The `cece` and `catchem` stages build in BuildKit cache mounts at their final paths (`id=protos-cece-build`, `id=protos-catchem-build`, mounted at `/opt/cece/build` and `/opt/catchem/build`), then copy the tree out of the mount and move it back in a second step (a mount's contents never reach the image, and the prototype links the trees at those paths). A submodule edit still re-runs the stage, but Ninja and make recompile only the changed files. A `.toolchain` stamp in each tree (the `g++` and `gfortran` versions, `esmf.mk`'s checksum, and for CECE Kokkos's version file) wipes the tree when the base image or Kokkos changes; the step then logs `cece: new toolchain, clean build tree`. The mounts live on the cloud builder's node; hosted CI starts with them empty and builds from scratch. Measured on the cloud builder (2026-10-28): the cold build with empty mounts took about 203 s for the CECE step and 80 s for CATChem's (572 s for `tools/ci.sh test ci` in all, Kokkos and the test step included); a one-line edit in each model then rebuilt CECE in 22 s (Ninja: the file, two relinks, the two executables) and CATChem in 14 s (the file, for `NUOPC_CATChem_cap` and `cc_nuopc`), 50 s for the whole image. Copying CECE's 2.3 GB tree out of the mount is included in those times and adds a 2.3 GB layer per CECE rebuild. Keep late settings (environment variables) in `final`: an edit to `base` invalidates every stage.

**One cloud build at a time.** `tools/ci.sh build` and `tools/ci.sh test` take a lock directory, `build/.ci-build.lock`, and a second invocation waits (`another cloud build is running`) until the first exits. Overlapping builds share the builder's cores, each one's time counts against the build minutes, and two `make_mock_data` fixtures racing on the `protos-data` mount fail on the fix file's `.part` rename. A run killed with `kill -9` leaves the lock behind: `rmdir build/.ci-build.lock`.

## 4. Run a CI job locally

Each runs the identical command string the workflow runs, inside `ufs-chem-coupling-protos:dev`, with the checkout bind-mounted at `/repo` (`compose.yaml`, service `ci`):

```bash
tools/ci.sh pre-commit
```

```bash
tools/ci.sh pytest
```

```bash
tools/ci.sh ctest
```

On Apple silicon the prototype runs of `ctest` cannot execute in the local daemon (section 7, Rosetta), so the same tests also run as a **build step on the cloud builder's native amd64 node**: the Dockerfile's `test` stage (`FROM final`, `COPY . /repo`, `uv sync`, `cmake`, `ctest -L ${CTEST_LABEL}`), built with `--no-cache-filter test` so the step always executes, its output being the build log:

```bash
tools/ci.sh test ci
```

```bash
tools/ci.sh test c96
```

```bash
tools/ci.sh test wm
```

(`wm`: the checked-in weather-model sets run as they are for the day, kept out of `ci`: the cap's, end of section 16, 336 s and 1.44 GB per PET; and since section 30 the no-CHM set through CCPP, 1721 s and 1.40 GB. `tools/ci.sh test "ci|wm"` runs both labels in one build.) A third word onward is passed to ctest (`tools/ci.sh test ci -R proto_met_catchem$`). The fix files live in a BuildKit cache mount on the builder (`id=protos-data`), so the EMC download happens once per node; on failure the step prints the ESMF log errors of the prototype run directories. The image people run is still `final` (`compose.yaml` pins `target: final`).

| Job | Command inside the container |
| --- | --- |
| pre-commit | `git config --global --add safe.directory /repo && uv sync --frozen && uv run pre-commit run --all-files` |
| pytest | `git config --global --add safe.directory /repo && uv sync --frozen && uv run pytest tools/tests --cov --cov-report=term --cov-report=html:coverage-html` |
| ctest | `git config --global --add safe.directory /repo && uv sync --frozen && cmake -S . -B build && cmake --build build && ctest --test-dir build --output-on-failure -L ci` |

`ctest -L ci` runs the two smoke tests in `tests/smoke/` (`mpi_smoke`, 2 ranks, expects `ranks=2`; `esmf_version`, expects the version of the ESMF the build was configured with, section 20), the `make_mock_data` fixture test in `tests/mockdata/` (section 8), which downloads the C48 fix files on first run, and the task-3 prototype tests in `protos/met_catchem/` (section 9: the manifest dump, the PET-rule failure case and the C48 runs on 6 and 12 PETs). The `build/` and `data/` directories on the bind mount are created by the container; both are git-ignored and outside the Docker build context.

On the Mac, outside the container: `uv sync --frozen`, `uv run pre-commit run --all-files`, `uv run pytest tools/tests --cov` (host Python is 3.14 per `.python-version`; the image uses its own 3.12.3).

## 5. Submodules

| Path | Repository | Branch | Pinned commit |
| --- | --- | --- | --- |
| `extern/CATChem` | `https://github.com/benkozi/CATChem.git` (fork of `ufs-community/CATChem`) | `feature/cece-coupling-ccpp` since 2026-12-22 (section 25): `feature/cece-coupling-proto` (task 5, cut from upstream `develop` `b22dc16`; sections 11 and 14; upstream `develop` `af0232ea` merged in on 2026-11-24, section 18) at `9e8085c4`, with `bbakernoaa/CATChem@feat/catchem_ccpp` `a45a6478` merged in | `0eb52fe0` |
| `extern/CECE` | `https://github.com/benkozi/CECE.git` (fork of `ufs-community/CECE`) | `feature/multi-tile-host-decomp` (task 4, cut from upstream `develop` `25f7209`; section 10; upstream `develop` `544ad82` merged in on 2026-11-24, section 18; the corner halo, section 19) | `a44f669` (`790154c` the corner halo and its tests, `a44f669` the harness registration and the docs page, on top of `a7dd236`) |
| `extern/ccpp-framework` | `https://github.com/bbakernoaa/ccpp-framework.git` (fork of `NCAR/ccpp-framework`) | `feat/catchem_ccpp` (capgen; section 26) | `b992db8`, the commit CATChem's CCPP drivers were written against and bbakernoaa's weather-model branch builds with |

`extern/CECE` carries `extern/helm` (NOAA-EMC/HELM, `5b7edff` since section 18) and `extern/yaml-cpp`; `extern/CATChem` carries `src/external/GOCART` and `src/external/musica` (unused with `CATCHEM_BUILD_MUSICA=OFF`).

```bash
git submodule update --init --recursive
```

To move a pin: check out the new commit inside `extern/<name>`, rebuild the image (only that model's stage rebuilds), commit the gitlink. When a task needs changes in CATChem or CECE, cut a branch on `benkozi/<name>` from the pinned commit and re-point `.gitmodules`.

## 6. Build and test record (task 1, 2026-10-26, this Mac, cloud builder amd64 node)

Stage build times on the cloud builder (each stage once, cold): `kokkos` ~10 s, `python` ~10 s, `catchem` 92 s (Makefiles; the first Ninja attempt failed with `multiple rules generate include/catchem_nuopc_lengths.mod`), `cece` 190–214 s (the first attempt resolved netCDF to apt's 4.9.2 CMake package; fixed as described in the caveats). A `docker compose build` with every stage cached, including the load of the image into the local daemon, takes about 3 minutes; the loaded image is 1.95 GB of content (8.97 GB on disk as reported by `docker images`): `/opt/cece` 2.4 GB (source + build tree + install), `/opt/catchem` 322 MB, `/opt/venv` 125 MB, `/opt/pre-commit` 27 MB, `/opt/kokkos` 8 MB.

Artefacts, checked non-interactively (`docker compose run --rm ci sh -c …`): `$ESMFMKFILE` is the view's `esmf.mk`; `/opt/cece/build/bin/cece_nuopc_app`, `/opt/cece/install/bin/cece_nuopc_app`, `/opt/cece/build/src/driver/nuopc/libcece_nuopc_cap.a`, `/opt/catchem/build/libcc_nuopc.a` with the `.mod` files in `/opt/catchem/build/include`, `/opt/kokkos/lib/cmake/Kokkos/KokkosConfig.cmake`; `uv 0.10.7`.

Dependency provenance from the configure logs: CECE — Kokkos `system 5.1.1 (/opt/kokkos)`, mdspan `FetchContent (mdspan-0.6.0)`, yaml-cpp `system 0.8.0` (view), ESMF via `esmf.mk`, netCDF `system library (<view>/lib/libnetcdf.so)`, HELM AMIO `netCDF located via nc-config: <view>/lib/libnetcdf.so`, HELM AXIS via pkg-config, MPI `/usr/bin/mpicxx`. CATChem — NetCDF `<view>/include` 4.9.3 (Fortran component), ESMF `<view>/lib/libesmf.a` 8.9.1, `yaml-cpp not found on system, using internal version` (the vendored, symbol-isolated copy, by design in NUOPC builds).

Jobs run locally in the image: `tools/ci.sh ctest` — `mpi_smoke` and `esmf_version` both pass (about 0.5 s each, under emulation on Apple Silicon); with `PROTOS_MPIEXEC_PREFLAGS` and the `OMPI_*` variables unset, `MPIEXEC_PREFLAGS` is empty and `mpi_smoke` fails with OpenMPI's "run as root" refusal, which is the red half of the preflag bridge. `tools/ci.sh pytest` — 1 passed, coverage 100% (no statements yet), HTML report written. `tools/ci.sh pre-commit` — every hook passes; note that `pre-commit run --all-files` only sees git-tracked files, so on a checkout with uncommitted new files the per-file hooks skip them (the tools were also run directly on every new file: ruff check/format, mypy, vulture, codespell, yamlfix, yamllint, `uv lock --check`).

Cache stability: after a `pyproject.toml` change, a rebuild re-ran the `python` stage (about 10 s) and `final` only, with `kokkos`, `cece` and `catchem` reported `CACHED`; after prototype-only edits (`runbook.md`, `tests/smoke/*`), every step was `CACHED` except `final`'s `COPY . /opt/protos/src`, and the whole `docker compose build` took 10 s.

Two fixes the smoke tests forced: `ESMF_Initialize` takes `logkindflag=` in ESMF 8.9 (not `defaultLogType=`), and an executable linking the static `libesmf.a` needs `MPI::MPI_CXX` as well as `MPI::MPI_Fortran` (ESMF uses the MPI C++ bindings and `esmf.mk` leaves `-lmpi_cxx` to the compiler wrappers).

## 7. Caveats

- **Apple Silicon**: the container runs under x86_64 emulation. pre-commit and pytest are fine; MPI launches are slow under emulation, and CI (`ubuntu-latest`, native amd64) is the authority for `ctest`. **With Docker Desktop's Rosetta emulation, nothing in the image that initializes HDF5 runs at all**: any `nc_open` (even the view's `ncdump -h`) dies with `SIGILL`, because `libhdf5.so.310` (spack, `linux-zen2`) executes the x87 instruction `ffreep` in its type initialization and Rosetta does not emulate x87 (found in task 3, 2026-10-27). So `ESMF_GridCreateMosaic` and CATChem's aqmio writer cannot run on such a Mac; the two C48 prototype runs of `ctest -L ci` fail there with that signal and pass in CI. Local alternatives: `tools/ci.sh test ci` (section 4: the tests as a build step on the cloud builder's native amd64 node), `ctest -L local` (section 9, the file-free variant in the local daemon), or switching Docker Desktop from Rosetta to QEMU emulation (Settings, needs a restart; untested).
- **Two netCDF-C installs** in the base image (apt 4.9.2 under `/usr`, spack 4.9.3 in the view; ESMF links the spack one). Spack's netcdf-c installs no CMake package file and apt's does, so a plain `find_package(netCDF CONFIG)` picks apt's regardless of `CMAKE_PREFIX_PATH` (CECE did, in the first task-1 build). The image therefore sets `PKG_CONFIG_PATH` to the view (HELM's AXIS uses pkg-config, `netcdf.pc` → 4.9.3) and CECE is configured with `-DCMAKE_DISABLE_FIND_PACKAGE_netCDF=ON`, which sends CECE to its `NetCDF_ROOT` fallback (the path FindESMF derives from `esmf.mk`) and HELM's AMIO to its `nc-config` fallback (the view's `nc-config`, parallel-enabled). CATChem's own `FindNetCDF.cmake` finds the view directly. Any new CMake project in the image must do the same; check its configure log.
- **ESMF embeds yaml-cpp**; CECE links spack's shared 0.8.0 and CATChem its vendored symbol-isolated copy. The first single-executable link is task 4's `esmApp` (section 10, caveats).
- **Fork pull requests** run CI with a read-only token: they read the GHCR build cache but cannot write it.
- **Python 3.14 on the Mac hides annotation errors.** The host interpreter evaluates annotations lazily; the image's 3.12.3 evaluates them at import. Every module under `tools/` therefore starts with `from __future__ import annotations`, and `tools/ci.sh pytest` (3.12) is the check that counts: a subscripted runtime class in an annotation (`netCDF4.Variable[object]`) passed the host suite and failed only in the image (task 2).
- **Fortran formatting**: `fprettify` runs as a pre-commit hook (`.fprettify.rc`: indent 2, operator spacing, nothing else; the submodules are excluded); `uv run fprettify --config-file .fprettify.rc <file>` formats a file by hand.
- **`pre-commit run --all-files` sees tracked files only.** On a checkout with new, not yet `git add`ed files the per-file hooks skip them; run the tools directly on new files or stage them first.

## 8. Mock data (task 2)

One offline step produces everything a prototype run needs except meteorology (task 3's MET component computes it analytically at run time) and configuration files (task 5's generator; since issue #21 for every rung of the ladder, section 24; tasks 3 and 4 first used hand-written files under `configs/prescribed/`). Its parameter set is the checked-in `tools/defaults/manifest.yaml` (the manifest minus generator, resolution and fix files, with paths relative to `--out`); the command-line options override the clock and the inventory grid, and every environment knob goes through `tools/settings.py` (`PROTOS_*`, table below):

```bash
uv run python -m tools.make_mock_data --resolution C48 --out data/C48
```

```bash
uv run python -m tools.make_mock_data --resolution C96 --out data/C96
```

Run from the repository root (`python -m`, not the script path: `uv` does not install the project, so `tools.*` is importable only from the root). Inside the image the same command runs through the baked venv as `uv run --no-sync python -m tools.make_mock_data …`.

| Option | Default | Meaning |
| --- | --- | --- |
| `--resolution {C48,C96}` | required | C48 for CI, C96 for the prototype |
| `--out PATH` | required | output directory, git-ignored (`data/`) |
| `--defaults PATH` | `tools/defaults/manifest.yaml` (`$PROTOS_DEFAULTS`) | the parameter set to start from |
| `--start ISO8601` | the defaults file's `clock.start` (`2021-03-22T06:00:00Z`, `catchem_control`) | run start with timezone; naive stamps are a usage error |
| `--hours N` | the defaults file's `clock.duration_hours` (24) | run length |
| `--step-seconds N` | the defaults file's `clock.step_seconds` (720) | coupling step; must divide the run length |
| `--levels N` | the defaults file's `clock.n_levels` (127) | model levels (`NPZ`); the `lev` size of `gmi.nc` |
| `--inventory-resolution DEG` | the defaults file's `grids.inventory` (1°) | spacing of the 2-D inventory grid; `360/DEG` must be an integer |
| `--profile {analytic,realistic}` | `analytic` | which parameter set: the six mock categories, or CATChem's production inventories mirrored from the ExtData catalog (section 15) |
| `--grid-factor N` | 1 | coarsen every inventory grid N times (N must divide the cell counts); the realistic profile's CI size is 10 |
| `--fix-url URL` | the settings' `fix_url` (`$PROTOS_FIX_URL`, the EMC server) | directory URL template with `{resolution}` |
| `--fetch-only` | off | fetch and validate the fix files under `--out` and stop: nothing is generated, no manifest is written (section 20) |
| `--log-level LEVEL` | `$PROTOS_LOG_LEVEL` or `INFO` | logging through `tools/log.py` |

Exit status: 0 on success, 1 when the fetch or the generation fails (logged at `ERROR`, traceback at `DEBUG`), 2 for a usage error (including a missing or invalid defaults file).

To run with a different parameter set, copy `tools/defaults/manifest.yaml`, edit it (the file is the manifest schema below without `generator`, `resolution` and `fix`; keep CATChem's `NO` quoted, an unquoted `NO` is boolean false in YAML 1.1), and pass `--defaults` or set `PROTOS_DEFAULTS`. The defaults file never changes behind your back: a test pins its content by digest, so editing it means updating that test on purpose.

### Outputs

```
data/<res>/fix/                      the 13 EMC fix files, unchanged: <res>_mosaic.nc, <res>_grid.tile1-6.nc, <res>_grid_spec.tile1-6.nc
data/<res>/inventories/anthro.nc     hourly, 25 records: NO SO2 POC TERP ISOP PEC PSO4 (kg m-2 s-1), land-masked
data/<res>/inventories/fire.nc       hourly, 25 records: NO SO2 CO (kg m-2 s-1), FRP (MW), land-masked
data/<res>/inventories/gmi.nc        monthly, 12 records x <levels>: oh (cm-3), h2o2, no3 (mol mol-1), unmasked, 2.5 x 2 degree grid
data/<res>/inventories/dms.nc        monthly, 12 records: dms (nmol L-1), ocean-masked
data/<res>/inventories/dust.nc       static, 1 record: clayfrac sandfrac sep (1), uthres (m s-1), land-masked
data/<res>/inventories/fengsha.nc    monthly, 12 records: albedo_drag (1), land-masked
data/<res>/inventories/landmask.nc   land_fraction (float32, [0,1]) and land_mask (int8) on the inventory grid
data/<res>/inventories/totals.yaml   sum of field x area per variable, record and level
data/<res>/manifest.yaml             the run manifest (schema below)
```

Every inventory file is CF: 1-D `lon`/`lat` centres with `lon_bnds`/`lat_bnds`, `area` in m² (exact spherical cell areas, R = 6371 km), `time` with `time_bnds`, dimension order `(time, [lev,] lat, lon)`, float32 with deflate level 1. Time axes: hourly files carry 25 centred records from the start to start + 24 h inclusive (`hours since <start>`), so a linearly interpolating reader brackets the last step; monthly files carry the 12 mid-month records of the start year with month bounds (`days since <year>-01-01`); static files carry one record at the start. Variable names are CATChem's file variable names (the keys of `CATChem_emission_AQM.yml`). `gmi.nc` levels are `bottom_up` (index 0 at the surface, `lev:positive = "up"`); flip with the manifest's `level_order`. The fields are closed-form (background plus Gaussian sources, a diurnal factor from local solar time for hourly data, a seasonal factor from the record month for monthly data, `exp(-k/H)` over levels for 3-D data, times the land or ocean fraction) with every constant in the manifest and no random numbers, so a run is reproducible from the manifest alone.

### Fix files: source, validation, cache

Source: `https://ftp.emc.ncep.noaa.gov/static_files/public/UFS/GFS/fix/fix_fv3/<res>/` (plain directory listing; files dated October 2016; C48 set 3.7 MB, C96 set 13.8 MB). `tools/fixfiles.py` streams each file to `<name>.part` and renames it only when the byte count equals `Content-Length`; a short read or HTTP error removes the partial file, logs an `ERROR` and the command exits 1. Files that are present and valid are skipped, so a second run is offline. Validation per file mirrors what the consumers read: the mosaic must have `ntiles = 6`, `gridfiles` naming the six tiles and `ncontact = 12`; a `grid` tile must carry a `grid_tile_spec` variable with `projection = cube_gnomonic` and `(2N+1)²` `geographic_longitude`/`geographic_latitude` supergrids (that is how `ESMF_GridCreateMosaic` finds them); a `grid_spec` tile must carry `(N, N)` `grid_lont`/`grid_latt`/`area` and `(N+1, N+1)` `grid_lon`/`grid_lat`, with the tile's area within 1 % of a sixth of the sphere. The mosaic's `gridlocation` is the generating machine's absolute path; the driver passes `tileFilePath=data/<res>/fix/` to ESMF instead.

Local cache: `data/<res>/fix/`. CI: the `ctest` job caches `data/C48/fix` with `actions/cache` under the key `fixfiles-C48-<hash of tools/fixfiles.py>`, so only a change to the fetch module re-downloads. The URL template, download timeout, chunk size and the area tolerance are settings (`PROTOS_FIX_URL`, `PROTOS_DOWNLOAD_TIMEOUT_S`, `PROTOS_DOWNLOAD_CHUNK_BYTES`, `PROTOS_AREA_TOLERANCE`).

### Test fixture (downloaded on demand, never committed)

No NetCDF file is committed (`*.nc` is git-ignored). The validator tests read the real `C48_mosaic.nc`, `C48_grid.tile1.nc` and `C48_grid_spec.tile1.nc`, which the session-scoped `c48_fixture_dir` fixture in `tools/tests/conftest.py` downloads once into the settings' `fixture_dir` (`data/fixtures/C48/`, `PROTOS_FIXTURE_DIR`; 627 KB) through the real opener and reuses afterwards; every other download in the suite is mocked, and an autouse fixture makes any other use of `urllib.request.urlopen` fail. The `pytest` CI job caches `data/fixtures/C48` under the key `fixtures-C48-<hash of tools/fixfiles.py>`. The six-tile and failure cases use tiny synthetic tiles (`n = 4`) written in `tmp_path`. To refresh the cache, delete `data/fixtures/C48` and run the suite again.

### CTest fixtures

`tests/mockdata/CMakeLists.txt` registers `make_mock_data` (`FIXTURES_SETUP mockdata`, `LABELS ci`, `TIMEOUT 900`) running the C48 generation from the repository root through `uv run --no-sync`, and `make_mock_data_c96` (`FIXTURES_SETUP mockdata_c96`, `LABELS c96`, `TIMEOUT 1800`), which CI never runs. A prototype test declares `FIXTURES_REQUIRED mockdata` and `ctest -R proto_<name>` then generates its own inputs.

### Measured (2026-10-26)

| Run | Time | Output |
| --- | --- | --- |
| C96 on the Mac (native arm64, Python 3.14) | 18 s wall (fetch included) | 184 MB: `gmi.nc` 110 MB, `anthro.nc` 34 MB, `fire.nc` 20 MB, `fengsha.nc` 2.9 MB, `dms.nc` 2.3 MB, `dust.nc` 1.4 MB, `landmask.nc` 0.7 MB, fix files 13 MB |
| C48 inside the image (`tools/ci.sh ctest`, amd64 under emulation on the Mac, cold fix-file download) | 15.5 s for the fixture test cold (fetch included), 5.8 s warm (13 files already present, no connection opened); `tools/ci.sh ctest` as a whole about 30 s | 180 MB: inventories 176 MB (same grids as C96), fix files 3.5 MB |

The inventory grids do not depend on the cubed-sphere resolution, so the C48 and C96 inventories are the same size; only `fix/` differs.

### Settings (`tools/settings.py`, environment prefix `PROTOS_`)

One shared object for every environment variable, tunable constant and default-file path; `get_settings()` reads it once per process. No other module reads the environment.

`Settings`

| Field | Env | Type | Default | Description |
| --- | --- | --- | --- | --- |
| `log_level` | `PROTOS_LOG_LEVEL` | `Literal['DEBUG', 'INFO', 'WARNING', 'ERROR', 'CRITICAL']` | `'INFO'` | Level of the project logger (PROTOS_LOG_LEVEL); the CLI's --log-level wins when given. |
| `log_format` | `PROTOS_LOG_FORMAT` | `str` | `'%(asctime)s %(levelname)s %(name)s: %(message)s'` | logging.Formatter format of the single stderr handler. |
| `fix_url` | `PROTOS_FIX_URL` | `str` | `'https://ftp.emc.ncep.noaa.gov/static_files/public/UFS/GFS/fix/fix_fv3/{resolution}/'` | Directory URL template of the FV3 fix files; {resolution} is C48 or C96. |
| `download_timeout_s` | `PROTOS_DOWNLOAD_TIMEOUT_S` | `float` | `120.0` | Socket timeout of each fix-file download, seconds. |
| `download_chunk_bytes` | `PROTOS_DOWNLOAD_CHUNK_BYTES` | `int` | `1048576` | Read size while streaming a download to its .part file. |
| `area_tolerance` | `PROTOS_AREA_TOLERANCE` | `float` | `0.01` | Allowed relative deviation of a grid_spec tile's total area from a sixth of the sphere. |
| `earth_radius_m` | `PROTOS_EARTH_RADIUS_M` | `float` | `6371000.0` | Earth radius used for the inventory cell areas, m (FV3's RADIUS). |
| `cf_conventions` | `PROTOS_CF_CONVENTIONS` | `str` | `'CF-1.8'` | Value of the Conventions attribute written to every NetCDF file. |
| `deflate_level` | `PROTOS_DEFLATE_LEVEL` | `int` | `1` | zlib deflate level of the inventory variables (0 disables compression). |
| `deflate_shuffle` | `PROTOS_DEFLATE_SHUFFLE` | `bool` | `True` | Apply the HDF5 shuffle filter before deflate. |
| `generator_version` | `PROTOS_GENERATOR_VERSION` | `str` | `'0.1.0'` | Version string the generator writes into the manifest. |
| `defaults_file` | `PROTOS_DEFAULTS` | `Path` | `PosixPath('tools/defaults/manifest.yaml')` | YAML file with the default manifest parameters (PROTOS_DEFAULTS); --defaults wins when given. |
| `manifest_filename` | `PROTOS_MANIFEST_FILENAME` | `str` | `'manifest.yaml'` | Name of the manifest written under --out. |
| `totals_filename` | `PROTOS_TOTALS_FILENAME` | `str` | `'totals.yaml'` | Name of the totals file written under the inventories directory. |
| `fix_dirname` | `PROTOS_FIX_DIRNAME` | `str` | `'fix'` | Subdirectory of --out holding the fix files. |
| `fixture_dir` | `PROTOS_FIXTURE_DIR` | `Path` | `PosixPath('data/fixtures/C48')` | Where the test suite caches the real C48 mosaic and tile-1 files it downloads on demand (PROTOS_FIXTURE_DIR). |

### Manifest schema (`data/<res>/manifest.yaml`, `tools/manifest.py`)

Every model forbids unknown keys and every field is described; every model reads and writes itself with `Model.from_yaml(path)` / `model.to_yaml(path)`. `ManifestDefaults` (the checked-in `tools/defaults/manifest.yaml`) carries the `Parameters` fields with relative paths; `Manifest` adds `generator`, `resolution` and `fix`. `cece_mapalgo` is derived from `regrid_method` when omitted (`conserve → consd`, `bilinear → bilinear`, `none → passthrough`) and rejected when inconsistent. `met` is read by task 3's MET component and extended there, never by loose keys.

`Manifest`

| Field | Type | Default | Description |
| --- | --- | --- | --- |
| `earth_radius_m` | `float` | required | Earth radius used for the inventory cell areas, m (FV3's RADIUS). |
| `clock` | `Clock` | required | Start, length, step and levels of the run. |
| `grids` | `dict[str, LatLonGrid]` | required | Named regular lat-lon grids the inventories are written on. |
| `land_mask` | `LandMask` | required | The analytic land mask. |
| `categories` | `dict[str, Category]` | required | One entry per CATChem emission category. |
| `met` | `MetParams` | required | Analytic meteorology parameters for task 3's MET component. |
| `generator` | `GeneratorInfo` | required | Who wrote the manifest and how. |
| `resolution` | `Literal['C48', 'C96']` | required | Cubed-sphere resolution: C48 (CI) or C96 (prototype default). |
| `fix` | `FixFiles` | required | The FV3 fix files for the resolution. |

`ManifestDefaults`

| Field | Type | Default | Description |
| --- | --- | --- | --- |
| `earth_radius_m` | `float` | required | Earth radius used for the inventory cell areas, m (FV3's RADIUS). |
| `clock` | `Clock` | required | Start, length, step and levels of the run. |
| `grids` | `dict[str, LatLonGrid]` | required | Named regular lat-lon grids the inventories are written on. |
| `land_mask` | `LandMask` | required | The analytic land mask. |
| `categories` | `dict[str, Category]` | required | One entry per CATChem emission category. |
| `met` | `MetParams` | required | Analytic meteorology parameters for task 3's MET component. |

`GeneratorInfo`

| Field | Type | Default | Description |
| --- | --- | --- | --- |
| `version` | `str` | required | Version of the mock data generator that wrote this manifest. |
| `generated_at` | `AwareDatetime` | required | UTC time at which the manifest was written. |
| `command` | `str` | required | The command line that produced this run, for the record. |

`FixFiles`

| Field | Type | Default | Description |
| --- | --- | --- | --- |
| `source_url` | `str` | required | Directory URL the fix files were (or would be) downloaded from. |
| `directory` | `Path` | required | Local directory holding the mosaic and the twelve tile files. |
| `mosaic` | `Path` | required | Path of the GRIDSPEC mosaic file (<res>_mosaic.nc). |
| `grid_tiles` | `list[Path]` | required | The six supergrid files <res>_grid.tileN.nc, tile 1 first. |
| `grid_spec_tiles` | `list[Path]` | required | The six <res>_grid_spec.tileN.nc files with cell centres and areas, tile 1 first. |
| `sizes` | `dict[str, int]` | `{}` | Byte size of each fix file by file name, recorded after validation. |

`Clock`

| Field | Type | Default | Description |
| --- | --- | --- | --- |
| `start` | `AwareDatetime` | required | Run start (timezone-aware, UTC); the first record of every hourly and static inventory. |
| `duration_hours` | `int` | required | Run length in hours; hourly inventories cover it inclusively. |
| `step_seconds` | `int` | required | Coupling step in seconds (DT_ATMOS and coupling_interval_sec in catchem_control). |
| `n_levels` | `int` | required | Number of model levels (NPZ); the vertical size of 3-D inventories. |

`LatLonGrid`

| Field | Type | Default | Description |
| --- | --- | --- | --- |
| `dlon` | `float` | required | Longitude spacing in degrees. |
| `dlat` | `float` | required | Latitude spacing in degrees. |
| `lon_first` | `float` | required | Longitude of the first cell centre in degrees east. |
| `lat_first` | `float` | required | Latitude of the first (southernmost) cell centre in degrees north. |
| `nlon` | `int` | required | Number of longitude cells; nlon * dlon must be 360. |
| `nlat` | `int` | required | Number of latitude cells; the outer cell bounds must stay within ±90. |

`LandMask`

| Field | Type | Default | Description |
| --- | --- | --- | --- |
| `grid` | `str` | required | Name (in `grids`) of the grid the mask is written on. |
| `file` | `Path` | required | NetCDF file holding land_fraction and land_mask. |
| `threshold` | `float` | `0.5` | land_mask = land_fraction >= threshold. |
| `continents` | `list[Continent]` | required | Super-Gaussian land shapes whose clipped sum is the land fraction. |

`Continent`

| Field | Type | Default | Description |
| --- | --- | --- | --- |
| `lon` | `float` | required | Centre longitude of the land shape in degrees east. |
| `lat` | `float` | required | Centre latitude of the land shape in degrees north. |
| `semi_axis_lon` | `float` | required | Half-width of the shape along its rotated x axis, in degrees. |
| `semi_axis_lat` | `float` | required | Half-height of the shape along its rotated y axis, in degrees. |
| `rotation_deg` | `float` | `0.0` | Counter-clockwise rotation of the shape's axes in degrees. |
| `exponent` | `float` | `4.0` | Super-Gaussian exponent; larger values give flatter tops and sharper edges. |

`Category`

| Field | Type | Default | Description |
| --- | --- | --- | --- |
| `file` | `Path` | required | NetCDF file holding this category's variables. |
| `cadence` | `Literal['hourly', 'monthly', 'static']` | required | CATChem's `frequency` for the category: hourly, monthly or static. |
| `regrid_method` | `Literal['conserve', 'bilinear', 'none']` | required | CATChem-style regrid method the prototype assigns to the category. |
| `cece_mapalgo` | `Literal['consd', 'bilinear', 'passthrough'] | None` | `None` | CECE stream mapalgo; derived from regrid_method when omitted (conserve→consd, bilinear→bilinear, none→passthrough). |
| `grid` | `str` | required | Name (in `grids`) of the regular lat-lon grid the file is written on. |
| `is_3d` | `bool` | required | True when the variables carry a `lev` dimension of n_levels. |
| `level_order` | `Literal['bottom_up', 'top_down']` | `'bottom_up'` | Ordering of the `lev` dimension: bottom_up (index 0 at the surface) or top_down. |
| `masked_by` | `Literal['land', 'ocean', 'none']` | required | Multiply by the land fraction, the ocean fraction, or nothing. |
| `variables` | `dict[str, Variable]` | required | Variables by their CATChem file variable name. |

`Variable`

| Field | Type | Default | Description |
| --- | --- | --- | --- |
| `units` | `str` | required | CF units string written to the variable (informational: consumers do not convert). |
| `long_name` | `str` | required | CF long_name written to the variable. |
| `background` | `float` | required | Value added everywhere (inside the mask) before the Gaussian sources. |
| `sources` | `list[GaussianSource]` | required | Gaussian sources summed onto the background. |
| `diurnal` | `Diurnal | None` | `None` | Diurnal cycle applied to hourly data, or null. |
| `seasonal` | `Seasonal | None` | `None` | Seasonal cycle applied to monthly data, or null. |
| `vertical` | `Vertical | None` | `None` | Vertical profile for 3-D data, or null. |

`GaussianSource`

| Field | Type | Default | Description |
| --- | --- | --- | --- |
| `lon` | `float` | required | Centre longitude of the source in degrees east. |
| `lat` | `float` | required | Centre latitude of the source in degrees north. |
| `sigma_deg` | `float` | required | Standard deviation of the Gaussian in degrees (isotropic in lon/lat). |
| `amplitude` | `float` | required | Peak value of the source in the variable's units before masking and cycles. |

`Diurnal`

| Field | Type | Default | Description |
| --- | --- | --- | --- |
| `relative_amplitude` | `float` | required | Relative amplitude d of the factor 1 + d cos(2 pi (t_local - peak) / 24 h). |
| `peak_local_hour` | `float` | required | Local solar hour of the daily maximum. |

`Seasonal`

| Field | Type | Default | Description |
| --- | --- | --- | --- |
| `relative_amplitude` | `float` | required | Relative amplitude s of the factor 1 + s cos(2 pi (month - peak) / 12). |
| `peak_month` | `int` | required | Calendar month (1-12) of the annual maximum. |

`Vertical`

| Field | Type | Default | Description |
| --- | --- | --- | --- |
| `scale_height_levels` | `float` | required | e-folding depth in level units of exp(-k / H), k = 0 at the surface. |

`MetParams`

| Field | Type | Default | Description |
| --- | --- | --- | --- |
| `surface_pressure_pa` | `float` | required | Mean sea-level pressure used for the surface pressure field, Pa. |
| `temperature_equator_k` | `float` | required | Surface air temperature at the equator, K. |
| `temperature_pole_k` | `float` | required | Surface air temperature at the poles, K. |
| `lapse_rate_k_per_level` | `float` | required | Temperature decrease per model level below the tropopause, K. |
| `tropopause_level` | `int` | required | Level index (0 at the surface) above which temperature is held constant. |
| `zonal_wind_amplitude_m_s` | `float` | required | Peak zonal wind of the analytic jet, m/s. |
| `pbl_height_m` | `float` | required | Boundary-layer height, m. |
| `soil_moisture` | `float` | required | Volumetric soil moisture, fraction. |
| `land_use_class` | `int` | required | Land-use class index reported over land cells. |
| `diurnal_amplitude_k` | `float` | required | Amplitude of the surface temperature diurnal cycle, K. |
| `diurnal_peak_local_hour` | `float` | required | Local solar hour of the temperature maximum. |

### File models (`tools/inventories.py`)

`FileAttributes`

| Field | Type | Default | Description |
| --- | --- | --- | --- |
| `Conventions` | `str` | required | CF conventions version (settings `cf_conventions`). |
| `title` | `str` | required | What the file holds. |
| `source` | `str` | `'tools.make_mock_data'` | The generator that wrote the file. |
| `category` | `str | None` | `None` | CATChem category name (inventory files). |
| `cadence` | `Literal['hourly', 'monthly', 'static'] | None` | `None` | hourly, monthly or static (inventory files). |
| `regrid_method` | `Literal['conserve', 'bilinear', 'none'] | None` | `None` | CATChem-style regrid method the prototype assigns (inventory files). |
| `cece_mapalgo` | `Literal['consd', 'bilinear', 'passthrough'] | None` | `None` | CECE stream mapalgo (inventory files). |
| `masked_by` | `Literal['land', 'ocean', 'none'] | None` | `None` | land, ocean or none (inventory files). |
| `resolution` | `Literal['C48', 'C96'] | None` | `None` | Cubed-sphere resolution of the run (inventory files). |

`VariableEncoding`

| Field | Type | Default | Description |
| --- | --- | --- | --- |
| `zlib` | `bool` | required | Whether the variable is deflated. |
| `complevel` | `int` | required | zlib level, 0-9. |
| `shuffle` | `bool` | required | HDF5 shuffle filter before deflate. |

`Totals`

| Field | Type | Default | Description |
| --- | --- | --- | --- |
| `categories` | `dict[str, CategoryTotals]` | required | Totals per category name. |

`CategoryTotals`

| Field | Type | Default | Description |
| --- | --- | --- | --- |
| `file` | `Path` | required | The category file the totals were computed from. |
| `variables` | `dict[str, VariableTotals]` | required | Totals per variable name. |

`VariableTotals`

| Field | Type | Default | Description |
| --- | --- | --- | --- |
| `units` | `str` | required | Units of the field; the totals are field times area, i.e. these units times m². |
| `records` | `list[list[float]]` | required | Sum of field times cell area, indexed [record][level] (one level for 2-D fields). |

`TimeAxis`

| Field | Type | Default | Description |
| --- | --- | --- | --- |
| `cadence` | `Literal['hourly', 'monthly', 'static']` | required | Cadence the axis was built for. |
| `values` | `list[float]` | required | Record times in `units` (the centre of each record's interval). |
| `bounds` | `list[tuple[float, float]]` | required | Record intervals in `units`. |
| `units` | `str` | required | CF time units string, e.g. 'hours since 2021-03-22 06:00:00'. |
| `calendar` | `str` | `'standard'` | CF calendar attribute. |
| `stamps` | `list[AwareDatetime]` | required | The record times as datetimes, for evaluating the cycles. |

`totals.yaml` is `Totals`: `categories.<name>.file` and `categories.<name>.variables.<var>.units` / `.records[record][level]` (one level for 2-D fields), the sum of field times cell area.

## 9. Driver skeleton: MET and CATChem on the cubed-sphere grid (task 3)

`protos/met_catchem/` is the first prototype: a NUOPC driver (`esmApp`) running the analytic meteorology provider `MET` and CATChem's cap (`cc_nuopc` from the image) under one run sequence on the task-2 mosaic grid. Sources: `esmApp.F90` (program: dictionary, driver create/run, summary line), `proto_driver.F90` (`NUOPC_Driver`: config, clock, grid, PET rule, children, `runSeq::`), `proto_met.F90` (the `NUOPC_Model` provider), `proto_met_analytic.F90` (the closed-form fields), `proto_manifest.F90` (the `ESMF_HConfig` reader of `manifest.yaml`). CATChem is linked from the image's build tree by `cmake/catchem_build_tree.cmake` (`CATCHEM_ROOT`, the thirteen archives in one linker group plus ESMF and the MPI Fortran, C and C++ bindings; `libcc_nuopc.a` alone holds only the nine driver objects).

### Build and run

Inside the image (`tools/ci.sh ctest` does all of it in the local daemon; `tools/ci.sh test ci` does it on the cloud builder's amd64 node, which is the way on Apple silicon):

```bash
docker compose run --rm ci sh -c 'uv sync --frozen && cmake -S . -B build && cmake --build build && ctest --test-dir build --output-on-failure -L ci'
```

By hand: generate the rung's set, stage a run directory from it and run there (`esmApp` takes the config path as its only argument, default `./ufs.configure`; section 24 has the commands of every rung). Until issue #21 CMake rendered `esm.<res>.configure` files with absolute paths from `protos/met_catchem/esm.configure.in`:

```bash
docker compose run --rm ci sh -c 'uv run python -m tools.gen_configs --rung met_catchem --manifest data/C48/manifest.yaml --out build/gen/met_catchem_C48 && uv run python -m tools.stage_wm_run --rung met_catchem --set build/gen/met_catchem_C48 --out build/protos/met_catchem/run_C48_np6 --manifest data/C48/manifest.yaml --pets 6 && cd build/protos/met_catchem/run_C48_np6 && mpirun -np 6 ../esmApp'
```

```bash
docker compose run --rm ci sh -c 'uv run python -m tools.gen_configs --rung met_catchem --manifest data/C96/manifest.yaml --out build/gen/met_catchem_C96 && uv run python -m tools.stage_wm_run --rung met_catchem --set build/gen/met_catchem_C96 --out build/protos/met_catchem/run_C96_np12 --manifest data/C96/manifest.yaml --pets 12 && cd build/protos/met_catchem/run_C96_np12 && mpirun -np 12 ../esmApp'
```

`esmApp --dump-manifest data/C48/manifest.yaml` prints every manifest value the components read. `esmApp --ccpp-suites` prints the CCPP suites compiled into the executable and their groups (section 26). On success PET 0 prints `met_catchem: completed 120 steps to 2021-03-23T06:00:00` (the CTest pass criterion); on failure the message and `ESMF_END_ABORT`, with the detail in `PET*.ESMF_LogFile` in the run directory. The driver logs the tile count, the per-tile decomposition and the one-DE-per-PET check; MET logs the advertised and realized counts, every export's `ShareStatusField`/`ShareStatusGeomObject` (DataInitialize) and a line every ten steps (surface temperature, pressure and the sea-salt maximum of the local DE).

| Config key (the staged `ufs.configure`) | Meaning |
| --- | --- |
| `EARTH_component_list: ATM CHM` | the children, added in this order, under the weather model's labels (section 17); `ATM_model: proto_met` and `CHM_model: catchem` pick the components |
| `<PFX>_petlist_bounds: lo hi` | PET range, filled by staging from `--pets` (`0 5`); `<PFX>_attributes::` is ingested as NUOPC attributes (`Verbosity = 0`, as in the weather model's file) |
| `manifest:` | the task-2 `data/<res>/manifest.yaml`; `data_root:` is the directory its relative paths are relative to (where `make_mock_data` ran) |
| `field_dictionary:` | `fd.yaml` in the run directory: the base dictionary `configs/prescribed/met_catchem/fd_protos.yaml`, with the set's `fd_extemis.yaml` appended when it has one; loaded with `NUOPC_FieldDictionarySetup` before the driver exists |
| `catchem_config_file:` | optional, default `CATChem_new_config.yml` in the run directory: the science config the rung generates (diagnostics on; `--no-catchem-diagnostics` for the `local` variant). `catchem_field_mapping_file:` likewise defaults to the set's `CATChem_field_mapping.yml` |
| `grid_source: mosaic` | `ESMF_GridCreateMosaic` from the fix files (`tileFilePath` = the fix directory); `analytic` = `ESMF_GridCreateCubedSphere` (debug mode, see below) |
| `regdecomp_per_tile: nx ny` | optional; product must equal PET count / 6; default `1 petCount/6` (192 PETs: `4 8`, the `catchem_control` layout) |
| `runSeq::` | `@720 / ATM phase1 / ATM -> CHM / CHM / CHM -> ATM / ATM phase2 / @`: the weather model's `ufs.configure.atmaero.IN` sequence, the step filled by staging from the manifest |

PET counts must be multiples of 6 (one DE per PET on six tiles); otherwise `met_catchem: PET count N must be a multiple of 6 (one DE per PET on six tiles)` and an abort. The CATChem cap's own check only logs, which is why the driver enforces it.

### What runs

- **MET** advertises the 43 imports of the mapping (every entry that is not optional or has `advertise: true`) as exports with `"will provide"`, `SharePolicyField="share"`, `SharePolicyGeomObject="share"`, and CATChem's five exports as its own imports (NUOPC never prunes a model's unconnected exports and the cap needs them realized); every field is reference-shared (`43 of 43 exports are reference-shared`). Shapes: 2-D at centre; 3-D with nz, nz+1 (`vertical_axis: interface`) or `met.n_soil_layers` (`soil_layer`) ungridded levels, k = 1 at the surface; the rank-4 tracer field `(nz, ntracers)` with the Array-Info keys `tracerNames`/`tracerUnits` from `met.tracers`. Fields are recomputed in DataInitialize and every Advance from the manifest's `met` parameters, the grid centre coordinates and `ESMF_FieldRegridGetArea` (cell areas in square radians, scaled by the manifest's Earth radius squared; the global sum over 4πR² is logged as a check of the grid's corners): a quadratic-sigma column (`pressure_top_pa`), a lapse-rate temperature profile, hypsometric geopotential **in m² s⁻²** (the cap divides by g0), a cos² jet, a cloud profile, `sphum` decaying as σ²; surface temperature with a diurnal cycle in local solar time, orography from the land fraction, shortwave and heat fluxes from the solar zenith angle; land/ocean/ice/snow/vegetation/soil fields from the manifest's super-Gaussian continents (the task-2 formula in Fortran); roughness **in cm** (the cap multiplies by 0.01). The tracer export persists CATChem's previous-step chemistry (copied back from the import side) and recomputes `sphum`. Exports are stamped at step start (`label_TimestampExport` override) and MET's `label_CheckImport` is a no-op (CATChem stamps its exports at step end and never marks them `Updated` at initialization).
- **CATChem** runs the `CATChem_new_config.yml` rung `met_catchem` generates (until issue #21 a hand-written file under `configs/prescribed/met_catchem/`): the submodule's `CATChem_species.yml`, copied into the run directory by staging (the cap resolves relative paths against the config's directory), sea salt (`geos12`) as the only process, `extemis: activate: false` (the Fortran reader defaults it to true when absent), aqmio diagnostics hourly into `<run dir>/catchem_diag/` (`diag_list`: the five sea-salt bins; aqmio writes one file per tile, `catchem_YYYYMMDD_HHMMSS.tileN.nc`, so a 24 h run leaves 144 files). The cap maps `sphum` as host-owned (QV) and the sea-salt bins as chemical tracers.
- **Manifest additions** (`MetParams`, `tools/defaults/manifest.yaml`, digest pin updated): `n_soil_layers`, `pressure_top_pa`, `orography_max_m`, `specific_humidity_surface`, `cloud_fraction_max`, `friction_velocity_{land,ocean}_m_s`, `roughness_length_{land,ocean}_cm`, `shortwave_peak_w_m2`, `sensible_heat_peak_w_m2`, `latent_heat_peak_w_m2`, `aerodynamic_conductance_s_m`, `canopy_resistance_s_m`, `leaf_area_index`, `vegetation_fraction`, `sea_ice_latitude_deg`, `snow_latitude_deg`, `soil_type_class`, `tracers` (`name`, `units`; `sphum` exactly once, names unique). A manifest written before task 3 lacks them and fails the Fortran reader by key name; regenerate with `make_mock_data` (the CTest fixture does).

### Tests

| Test | Label | What |
| --- | --- | --- |
| `met_catchem_manifest_dump` | `ci` | `esmApp --dump-manifest` on `data/C48/manifest.yaml`, expects `clock.n_levels=127` |
| `esmapp_lists_ccpp_suites` | `ci` | `esmApp --ccpp-suites`, expects `ccpp.suite=met_catchem_ccpp groups=catchem1,catchem2` (sections 26 and 27) |
| `proto_met_catchem_bad_petcount` | `ci` | 4 ranks on a directory staged for 6 PETs, expects the PET-rule message |
| `proto_met_catchem`, `proto_met_catchem_np12` | `ci` | C48, 6 and 12 PETs, 24 h in 120 steps, mosaic grid, diagnostics on; run directories `build/protos/met_catchem/run_C48_np{6,12}/` |
| `proto_met_catchem_c96` | `c96` | C96, 12 PETs, `FIXTURES_REQUIRED mockdata_c96`; by hand only |
| `proto_met_catchem_local` | `local` | C48, 6 PETs, staged with `--grid-source analytic` from the set generated with `--no-catchem-diagnostics`, nothing read from or written to disk; never run by CI |

### Measured (2026-10-27)

The local-daemon rows ran under Rosetta emulation on this Mac; the first row ran natively on the cloud builder.

| Run | Result |
| --- | --- |
| `tools/ci.sh test ci` (the `test` stage on the cloud builder's amd64 node, native; three runs) | all 7 `ci` tests pass every time: `proto_met_catchem` 28.4-28.8 s, `proto_met_catchem_np12` 18.5-19.1 s, `make_mock_data` 6-7 s (fix files from the cache mount), the rest about a second; `ctest` total about 56 s. Mosaic grid `tileCount=6`, `regDecompPTile` 1x1 and 1x2, 43 of 43 exports reference-shared on every PET, global cell area / 4πR² = 1.0000, 144 aqmio diagnostic files per run |
| `proto_met_catchem_local` (C48, 6 PETs, analytic grid, no diagnostics) | 120 steps in 14 s wall; 43 of 43 exports shared; sea-salt bin 1 maximum grows from 0 to 1.1e-1 ug/kg over the day |
| the same config on 12 PETs | 120 steps in 14 s wall, `regDecompPTile=1x2` |
| C96 analytic, 12 PETs (`esm.C96.configure` edited to `grid_source: analytic` and the `_nodiag` science config) | 120 steps in 41 s wall, local DE 96x48 |
| `proto_met_catchem`, `proto_met_catchem_np12`, `proto_met_catchem_c96` in the local daemon on this Mac (Rosetta) | **not runnable**: `ESMF_GridCreateMosaic` opens the mosaic with netCDF and HDF5's initialization executes x87 `ffreep`, which Rosetta does not emulate (`SIGILL`, section 7); hence `tools/ci.sh test`. |

Link check (task 3): `nm -C build/protos/met_catchem/esmApp` shows 990 `catchem_yaml::` and 770 `YAML::` symbols, CATChem's vendored yaml-cpp and ESMF's embedded one in different namespaces, so the long-standing yaml-cpp reminder is closed for CATChem.

## 10. CECE on the tile grid with MET as the consumer (task 4)

`protos/cece_met/` is the second prototype: CECE's NUOPC cap (`cece_nuopc_cap` from the image) and MET under the task-3 driver on the task-2 mosaic grid. CECE regrids one species, `NO`, from the task-2 `anthro.nc` inventory (1°) onto each PET's tile block with its own AXIS first-order conservative method and exports it; MET hosts the export as a reference-shared import and writes the global totals every step; a Python checker compares them with the inventory's recorded totals. The executable is `protos/met_catchem/esmApp` (the config's `EARTH_component_list` picks the children, `prototype:` names the run); `protos/cece_met/` holds the tests; the configuration is the ladder's rung `cece_met` (section 24; until issue #21 two CMake templates).

### CECE branch

`extern/CECE` is pinned to `benkozi/CECE` branch `feature/multi-tile-host-decomp` (cut from upstream `develop` `25f7209`; `.gitmodules` names the fork over HTTPS for CI, the local remote may be SSH). The branch adds the **host-block path** to the cap: on a parent grid with `tileCount > 1` the cap no longer gathers global coordinates (that code places every tile's block at the same origin and is silently wrong on six tiles) but hands the core this PET's single DE block, centres and the true cell corners from the grid's CORNER stagger (`cece_cap_grid.F90` `cece_cap_extract_local_block`), through the new C ABI entry `cece_sim_create_from_esmf_block` (`GridSpec::from_esmf_block`, corners and `host_block` on `GridSpec`/`CeceGridSpec`). The core then runs the block as its whole grid (`BandDecomposition::whole_grid`, `CeceDriverOrchestrator` host-block constructor, `cece_driver_create_block`) and the regridder builds the destination mesh from the explicit corners (`build_block_mesh_with_corners`, `build_regrid_plan` corner arguments). `output.enabled` and `local_time.enabled` are refused on a host block (both gather by latitude band). The simulation also registers a core export field for every `nuopc.export_fields` species (on `develop` only `output.fields` entries get one, so a coupled run without NetCDF output could not bind its export: "unknown export species 'NO' (not present in export_state.fields)"). The single-tile paths are unchanged. Tests on the branch: `test_grid_spec_esmf` (block cases), `test_grid_spec_block` (gtest: shapes, wrapping, the block mesh equals the synthesized one on a uniform grid); they run in CECE's CI or dev container, not in this image (`CECE_BUILD_TESTING=OFF`, no GTest).

**Corner ring (superseded on 2026-11-30, section 19).** As first written the path needed one DE per tile. Measured with `tests/grid_probe` on 2026-10-27: a DE owns the closed `(nx+1) x (ny+1)` corner ring only when it reaches the tile's upper edges; at 6 PETs every DE is a whole tile (`48x48` cells, `49x49` corners), at 12 PETs the lower DE of a tile has `49x24` corners for `48x24` cells, and the cap of that time stopped with `[CapGrid] DE on tile t owns an open corner ring`. The cap now fetches the missing corners from the neighbouring DEs, so any per-tile decomposition with one DE per PET runs.

### Build

`cmake/cece_build_tree.cmake` defines `CECE::cece_nuopc_cap` over the image's build tree (`CECE_ROOT=/opt/cece`): the cap archive, `libcece_driver.so`, `libcece_core.so`, HELM AMIO/LOGS (shared, not installed), AXIS/DAGR/CONF/HALO/TICK and Kokkos Kernels (static, one linker group), spack yaml-cpp, Kokkos, OpenMP, MPI C++ and ESMF, with an rpath to the three directories of the shared libraries (nothing to set in the environment). `tools/ci.sh build` after a CECE edit rebuilds the `cece` and `final` stages (`cece` about 200 s on the cloud builder); nothing else.

### Run

Inside the image (`tools/ci.sh test ci` on the cloud builder is the way on Apple silicon; see section 4):

```bash
docker compose run --rm ci sh -c 'uv run python -m tools.gen_configs --rung cece_met --manifest data/C48/manifest.yaml --out build/gen/cece_met_C48 && uv run python -m tools.stage_wm_run --rung cece_met --set build/gen/cece_met_C48 --out build/protos/cece_met/run_C48_np6 --manifest data/C48/manifest.yaml --pets 6 && cd build/protos/cece_met/run_C48_np6 && mpirun -np 6 ../../met_catchem/esmApp'
```

```bash
docker compose run --rm ci sh -c 'uv run python -m tools.gen_configs --rung cece_met --manifest data/C96/manifest.yaml --out build/gen/cece_met_C96 && uv run python -m tools.stage_wm_run --rung cece_met --set build/gen/cece_met_C96 --out build/protos/cece_met/run_C96_np6 --manifest data/C96/manifest.yaml --pets 6 && cd build/protos/cece_met/run_C96_np6 && mpirun -np 6 ../../met_catchem/esmApp'
```

On success PET 0 prints `cece_met: completed 120 steps to 2021-03-23T06:00:00`. The run directory holds `met_import_totals.yaml` (PET 0, rewritten every step) and the PET logs with the evidence: `[Cap] Parent grid: tileCount=6, local DE on tile t, block i=1..48 j=1..48 (48x48), corners 49x49`, `[DRIVER] host-block destination: 48x48 cells with 2401 explicit corners; band j0=0 j1=48`, `[Cap] Realized export field "NO" (48x48x1) bound to simulation`, `MET: hosted import extemis_anthro_NO ShareStatusField=shared ShareStatusGeomObject=shared rank=3 levels=1 units=kg m-2 s-1`, and one `MET: totals <stamp> anthro/NO = …` line per step.

| Config key (driver, the staged `ufs.configure`) | Meaning |
| --- | --- |
| `prototype: cece_met` | the run's name: the summary line, the driver component and the CTest pass expression |
| `EARTH_component_list: ATM CECE` | the children in initialize order (`CHM`, `ATM` and `CECE` are known): `ATM` first, because CECE reads its grid off ATM's realized tracer field (section 17) |
| `cece_config_file:` | optional, default `cece.yaml` in the run directory (the rung's generated file), passed with `CECE_SetConfigPath` |
| `met_hosted_imports::` | rows `<standard name> <category> <variable> <source file>`: MET advertises each as a `"cannot provide"`/`"share"`/`"share"` import, checks `ShareStatusField=shared` and records its totals under `categories.<category>.variables.<variable>`. Written by staging from the rung's `hosted_imports`; `catchem_field_mapping_file:` there names the submodule's mapping, which MET builds its export list from in every run |
| `runSeq::` | `@720 / ATM phase1 / CECE / ATM phase2 / @` in the file; the driver adds `CECE -> ATM` before `ATM phase2` for the hosted import (section 24) |

| CECE YAML key (`cece.yaml` of rung `cece_met`) | Value and why |
| --- | --- |
| `driver.start_time`, `end_time`, `timestep_seconds` | the manifest clock |
| `driver.grid.nz: 1` | the only grid key CECE reads on the parent-grid path; the export is rank 3 with one ungridded level |
| `cece_data.streams[0]` | `anthro.nc` as a `series` stream (CATChem's hourly cadence is a 25-record axis, CECE's `cadence: hourly` would be a 24-record profile), `tintalgo: linear`, `taxmode: limit` (a step outside the axis fails), `mapalgo: consd`, variable `NO` → `anthro_NO`, `levels: 1`; the path is `inventories/anthro.nc`, relative to the run directory, where staging links `inventories` |
| `species.anthro_NO`, `nuopc.export_fields.anthro_NO` | the export, `standard_name: extemis_anthro_NO` (in `fd_protos.yaml`); the generator's `<category>_<variable>` key (the hand-written file's key was `"NO"`) |
| `output.enabled: false`, no `local_time` | both are band-gathered and refused on a host block |

`uv run --no-sync python extern/CECE/scripts/validate_cece_config.py build/gen/cece_met_C48/cece.yaml` validates the generated YAML against CECE's schema (the `cece_config_valid` test).

### Totals and the conservation check

`met_import_totals.yaml` has the layout of `tools.inventories.Totals` with the `times` list task 4 added to `CategoryTotals` (the generator writes it too; a `totals.yaml` from before task 4 has no `times` and the checker refuses it): `categories.anthro.{file, times[120], variables.'NO'.{units, records[120][1]}}`, one record per coupling step, each the global Σ field · area in kg s⁻¹ (`ESMF_FieldRegridGetArea` × R², `ESMF_VMAllFullReduce`), stamped with CECE's export time stamp, i.e. the step start, the time CECE evaluates its streams at.

```bash
uv run python -m tools.check_conservation --expected data/C48/inventories/totals.yaml --run-dir build/protos/cece_met/run_C48_np6 --category anthro --variable NO --rtol 1e-4
```

The checker matches the two files by time stamp (24 common hourly stamps in a 24 h run; `--min-matches`, default 24), logs every matched record and the relative error, and exits 0 when every record is within `--rtol` (an expected total of zero is judged absolutely by `--atol`), 1 when one exceeds it (the message names the stamp), 2 on a usage error. Defaults are settings (`PROTOS_CONSERVATION_RTOL`, `_ATOL`, `_MIN_MATCHES`, `PROTOS_MET_TOTALS_FILENAME`); the CTest registration passes the measured tolerance explicitly.

### Tests

| Test | Label | What |
| --- | --- | --- |
| `cece_config_valid` | `ci` | CECE's validator on rung `cece_met`'s generated C48 `cece.yaml` |
| `proto_cece_met` | `ci` | C48, 6 PETs, 24 h in 120 steps; `FIXTURES_SETUP cece_met_run`; run directory `build/protos/cece_met/run_C48_np6/` |
| `conservation_cece` | `ci` | the checker on that run against `data/C48/inventories/totals.yaml`, `--rtol` = the measured error rounded up (below) |
| `conservation_cece_tight_tolerance_fails` | `ci` | the same with `--rtol 1e-15`, expects `exceeds rtol` (the rule's failure case) |
| `proto_cece_met_c96` | `c96` | C96, 6 PETs, `FIXTURES_REQUIRED mockdata_c96`; by hand only |
| `grid_probe_np6`, `grid_probe_np12`, `grid_probe_np24`, `corner_ring_matches_supergrid` | `probe` | the corner-ring probe (`tests/grid_probe`) at 1 x 1, 1 x 2 and 2 x 2 DEs per tile and the comparison of its rings with the supergrid (section 19), never part of `ci` |

### Measured (2026-10-27, `tools/ci.sh test ci` on the cloud builder's amd64 node)

| Run | Result |
| --- | --- |
| `tools/ci.sh test ci` (the `test` stage on the cloud builder's amd64 node) | 11 of 11 `ci` tests pass: `proto_cece_met` 26.3 s, `conservation_cece` 0.7 s, `cece_config_valid` 0.1 s; the task-3 runs unchanged (`proto_met_catchem` 29.2 s, `proto_met_catchem_np12` 18.8 s); `ctest` total 84 s |
| `proto_cece_met` (C48, 6 PETs, 120 steps) | every PET: `tileCount=6`, its tile, block `48x48`, corners `49x49`; `[DRIVER] host-block destination: 48x48 cells with 2401 explicit corners; band j0=0 j1=48`; `Realized export field "NO" (48x48x1) bound to simulation`; `MET: hosted import extemis_anthro_NO ShareStatusField=shared ShareStatusGeomObject=shared rank=3 levels=1 units=kg m-2 s-1`; 120 totals records, the first 4.2444e+03 kg s⁻¹ at 06:00, the last 4.2242e+03 at 05:48 |
| `conservation_cece` (24 matched hourly stamps) | relative error between 4.5e-8 (09:00) and **1.529e-6** (02:00 next day); registered `--rtol 2e-6`; `conservation_cece_tight_tolerance_fails` passes on `exceeds rtol 1.0e-15` |
| `tools/ci.sh test c96` (on request, 2026-10-27) | 3 of 3 `c96` tests pass in 144 s: `make_mock_data_c96` 8.0 s, `proto_met_catchem_c96` (12 PETs) 73.7 s, `proto_cece_met_c96` (6 PETs) 62.7 s; the C96 cap lines read `block i=1..96 j=1..96 (96x96), corners 97x97` and `Realized export field "NO" (96x96x1)`, the hosted import is `shared`, the last total 4.2242e+03 kg s⁻¹ (the inventory is grid-independent, so the C48 and C96 totals agree to the printed precision); no conservation test is registered at C96 (the `c96` label is a run, not a check) |
| `tools/ci.sh test probe -V` (`grid_probe_np6`, `grid_probe_np12`) | 6 PETs: every DE a whole tile, corners `49x49`, DistGrid blocks `1..48 x 1..48` per tile, area/4π = 1.00000000; 12 PETs: blocks `1..48 x 1..24` and `25..48`, corners `49x24` (lower DE, open ring) and `49x25` (upper DE) |
| `tools/ci.sh build` after the CECE edits | the `cece` stage rebuilt (about 3.5 min including Kokkos Kernels and HELM), then `final`; `base`, `python`, `kokkos`, `catchem` `CACHED` |

Why the error is not zero: AXIS normalizes by destination polygon area and treats both grids as great-circle polygons, while the inventory's `area` variable and the task-2 totals are analytic (small-circle latitude edges); the two agree to rounding only on the cubed-sphere side (MET's `ESMF_FieldRegridGetArea` uses the same corners CECE regrids onto). A tighter check, MET's totals against AXIS's own source-mesh totals, is task 9 material.

### Caveats

- Written for one DE per tile (6 PETs); several DEs per tile run since 2026-11-30 (section 19).
- `esmApp` now links three yaml-cpp copies (CATChem's vendored `catchem_yaml::`, ESMF's embedded `YAML::`, CECE's shared spack `YAML::` 0.8.0): `nm -C` on the linked `esmApp` shows 990 `catchem_yaml::` and 770 `YAML::` symbols defined in the executable (unchanged from task 3) and `ldd` one shared `libyaml-cpp` (CECE's spack 0.8.0); the prototype runs and CECE parses its YAML, so the two `YAML::` copies coexist at run time. Which definition CECE's shared library binds to was not checked (`LD_DEBUG=bindings` would tell); a mismatch would surface as a parse failure or a crash in CECE's config reader, neither seen.
- The CECE shared libraries are reached through the rpath baked into `esmApp`; an executable built elsewhere against the same tree needs the same three directories (`/opt/cece/build`, `…/extern/helm/libs/amio`, `…/extern/helm/libs/logs`) on its rpath or `LD_LIBRARY_PATH`.
- CECE's `end_time` is the run's stop time: a shorter one freezes the export after CECE reports completion (the cap logs "already complete"); a run longer than the inventory's 25 records fails in CECE (`taxmode: limit`), by design.
- The CECE branch's own test suites are CECE CI's to run; this image cannot (`CECE_BUILD_TESTING=OFF`, no GTest).

## 11. Emission imports in CATChem and the config generator (task 5)

CATChem now consumes CECE's emission exports through NUOPC instead of its file readers, and `tools/gen_configs.py` writes every configuration file of a run from the task-2 manifest. Nothing runs the three components together yet: that is task 6, on the generated set.

### CATChem branch

`extern/CATChem` is pinned to `benkozi/CATChem` branch `feature/cece-coupling-proto` (cut from `b22dc160`, whose `drivers/` equal `feature/rework` `84532349`; `.gitmodules` names the fork over HTTPS). The branch adds:

- **Mapping entries.** `drivers/nuopc/CATChem_field_mapping.yml` gains one optional, advertised rank-3 import per gridded category and variable of the manifest (20: anthro 7, fire 4, gmi 3, dms 1, dust 4, fengsha 1), `standard_name: extemis_<category>_<variable>`, `catchem_var: extemis/<category>/<variable>`, `vertical_axis: level`, the manifest's units. `point` has none.
- **Pruning.** A `label_RealizeAccepted` specialization removes every optional, advertised import that no provider connected, before NUOPC's generic connected-imports check (`Import Fields not all connected`); the log says `CATChem: RealizeAccepted removed <n> unconnected optional import(s)`. In `proto_met_catchem` that is the 20 emission entries; the five pre-existing optional met imports are covered too.
- **Binding.** In DataInitialize, after `catchem_nuopc_init`, `catchem_emis_bind_imports` hands every present emission import's pointer (the provider's own memory, reference sharing) to its category's field; a category becomes import-fed only when every field is bound. The run-time met loop skips emission entries. `catchem_emis_update` copies the imports every step (`catchem_emis_copy_imports`; since section 29 it reads them in place and keeps no copy) instead of the period-key/read/blend machinery; `catchem_emis_apply`, the vertical distribution and plume rise are unchanged. Log lines: `CATChem: bound emission import extemis_anthro_NO to anthro/NO`, `CATChem: category anthro: 7 field(s) read from NUOPC imports`, `catchem_emis_bind_import: import extemis_gmi_oh not bound: category gmi is not configured or not active`.
- **Contract.** Every export is rank 3 with the model's `nz` levels (one CECE instance has one `nz`); a surface category's flux is in level 1. CATChem keeps `emission_data(nx, ny, nlev, 1)` for every field: a 2-D category takes the import's level 1 and zero above, a 3-D one every level, flipped only when `reverse_vertical` (CECE delivers bottom-up, so the generator writes `false`). An import with another extent fails by name: `CATChem: emission import <name> has <n> levels on <nx>x<ny>, expected <nlev> on <nx>x<ny>`. Since section 29 there is no `emission_data` for an import-fed field, an import may also have one level, and the message ends `expected 1 or <nlev> on <nx>x<ny>`. No `source_file` is needed on the import path; an unconnected import then fails at the first update (`No valid source file specified for category`).
- **Tests.** `tests/CATChem_nuopc_lifecycle_config.yml` activates `extemis` with `anthro` (no `source_file`; `gmi` and `dms` off explicitly, since a category of the emission map without a block is active by default); `nuopc_contract_harness` binds the seven anthro imports in the managed lifecycle, and in its direct part refuses a field with `nz + 1` levels, binds the valid state and checks the copy (level 1 of the import, zero above, shape `nx x ny x nz x 1`). CATChem's GCC CI builds with `CATCHEM_BUILD_NUOPC=OFF`; the NUOPC tests run in the Intel and Docker jobs. Run here (2026-10-28, cloud builder, a scratch stage on the image's `catchem` stage reconfigured with `CATCHEM_BUILD_TESTING=ON`): `nuopc_contract_valid` 1.37 s and `test_nuopc_diag_output` 1.69 s, both passed.

### Names

Emission standard names are `extemis_<category>_<variable>` (the `<species>_emission_flux` style collides for anthro and fire `NO`); task 4's `NO_emission_flux` is now `extemis_anthro_NO` in `fd_protos.yaml` and in the `cece_met` configuration (then `cece_anthro_no.yaml.in` and `protos/cece_met/esm.configure.in`, now the generated rung). `fd_protos.yaml` carries all 20 names with the manifest's units as canonical units. MET exports the mapping's met fields only (entries whose `catchem_var` starts with `extemis/` are skipped), so `proto_met_catchem` still shares 43 of 43 exports.

### The generator

```bash
uv run python -m tools.gen_configs --rung cece_met_catchem --manifest data/C48/manifest.yaml --out build/gen/C48
```

| Option | Meaning |
| --- | --- |
| `--rung` | required: the rung of `tools/defaults/ladder.yaml` to generate (section 24); `--ladder` or `PROTOS_LADDER` names another ladder file |
| `--manifest` | the task-2 manifest; with it every emitted path is relative to the run directory, which is laid out like the manifest's directory (`inventories/...`, `ExtData/...`). `--from-defaults` with `--resolution` generates from a defaults file instead (the checked-in set) |
| `--out` | output directory (git-ignored under `build/`) |
| `--defaults` | category defaults in place of the rung's `category_defaults` (`tools/defaults/gen_configs.yaml` or `gen_configs_realistic.yaml`) |
| `--no-catchem-diagnostics` | CATChem's NetCDF diagnostics off on a rung that has them on (`met_catchem`) |
| `--catchem-source-files` | write the manifest's inventory paths as `source_file` (the file-path comparison run, task 9); by default the science config has none; `--cece-omit <category>/<variable>` is section 14's |
| `--log-level` | `PROTOS_LOG_LEVEL` otherwise |

Exit status: 0; 1 when a file cannot be written or CECE's validator rejects the emitted YAML; 2 for a usage error (an unknown rung or a rule of the ladder, section 24; an invalid manifest, a category or variable without defaults, an emission-map target that is neither a species of `CATChem_species.yml` nor a `MET_*` input). The PET count and the decomposition are staging options (`tools/stage_wm_run.py --pets`, `--regdecomp`); `--layout absolute`, `--pets` and `--regdecomp` on the generator are usage errors that say so.

| Output under `--out` | Content |
| --- | --- |
| `cece.yaml` | `driver` (manifest clock, `grid.nz: 127`), one `series`/`monthly` stream per category (`tintalgo: linear`, `taxmode: limit`, `extend` for the static file, `mapalgo` from the manifest, `levels: 127` on the 3-D variables), one species and one export per variable (`<category>_<variable>` → `extemis_<category>_<variable>`), `output.enabled: false` |
| `fd_extemis.yaml` | the manifest's `extemis_*` dictionary entries, a fragment; staging writes `fd.yaml` from `fd_protos.yaml` and it |
| `CATChem_new_config.yml` | the science config: clock, levels, diagnostics and processes from the defaults, `extemis` with every category on the import path (`time_interpolation: none`, `reverse_vertical: false`, `apply_method` and `vertical_dist` from the defaults), `point` off, the species file and the emission map by name (both in the run directory) |
| `CATChem_emission.yml` | the emission map: anthro as CATChem's `tests/CATChem_emission.yml` (`NO → no3`), fire `NO`/`SO2` likewise and `CO`/`FRP` unmapped, gmi and dms as themselves (`replace`), dust and fengsha to the `MET_*` targets |
| `CATChem_field_mapping.yml` | the submodule's mapping without its `extemis/` entries plus the manifest's |
| `ufs.configure.<name>.IN` | the driver template of the rung's component list, with the weather model's atparse placeholders; staging fills it and appends the prototype's keys (section 24). Until issue #21 the generator wrote a complete `esm.configure` with absolute paths |
| (provenance) | every file starts with a four-line comment naming the generator, the defaults file and the manifest; the `gen_configs_manifest.yaml` record of the absolute layout is gone |

The parameter set `tools/defaults/gen_configs.yaml` (`tools/gen_defaults.py`, digest-pinned by `tools/tests/test_gen_defaults.py`) holds everything the manifest does not: per category `apply_method`, `vertical_dist` (`Ppbl` for fire), `plume_rise`, `diagnostics` and the emission map; the sea-salt scheme (geos12), the diagnostics block, CATChem's unit spellings and CECE's AMIO sizes; the processes, the run sequence, the hosted imports and the run's name are the ladder's. Settings (`PROTOS_` prefix): `ladder_file`, `catchem_field_mapping`, `catchem_species_file`, `base_field_dictionary`, `cece_validator`, `n_tiles`, `standard_name_prefix`, the output names.

### Tests

| Test | Label | What |
| --- | --- | --- |
| `gen_configs_c48` | `ci` | the generator on `data/C48/manifest.yaml` into `build/gen/C48` (after the `mockdata` fixture; `FIXTURES_SETUP genconfigs`) |
| `gen_configs_cece_valid` | `ci` | CECE's validator on `build/gen/C48/cece.yaml` |
| `proto_met_catchem_bad_petcount` | `ci` | now also `FAIL_REGULAR_EXPRESSION "MPI_ABORT|ORTE_ERROR_LOG"`: the PET-rule message must arrive through a normal termination |
| `tools/tests/test_gen_defaults.py`, `test_catchem_yaml.py`, `test_cece_yaml.py`, `test_driver_config.py`, `test_gen_configs.py` | pytest | the models, the naming, the emitted files, CECE's validator in-process, the sync test between the generator and the CATChem branch's mapping, the CLI's exit codes; 136 tests at 100 % |

### Failures end through a normal finalize

`esmApp`'s `check` is collective: after every checked call all PETs reduce a failure flag; when any PET failed, the failing PETs print their line, every PET calls `ESMF_Finalize(endflag=ESMF_END_NORMAL)` and exits with `error stop 1`. The `develop` run 40597634701 had lost PET 0's `PET count 4 must be a multiple of 6` line when rank 3's `MPI_Abort` interrupted Open MPI's stdout forwarding (`ORTE_ERROR_LOG: Data unpack would read past end of buffer`), on the same tree that had passed on the PR. A PET that never returns from a call now waits for the test's `TIMEOUT` instead of aborting the job.

### Measured (2026-10-28, cloud builder amd64 node)

| Run | Result |
| --- | --- |
| `tools/ci.sh test ci -R bad_petcount` with the `FAIL_REGULAR_EXPRESSION` and the old abort | fails on the banner (`Error regular expression found in output. Regex=[MPI_ABORT|ORTE_ERROR_LOG]`): the rule's failure case, red first |
| the same with the collective `check`, `--repeat until-fail:10` | 10 of 10 passed, 0.4-2.5 s each |
| `tools/ci.sh build` after the CATChem and prototype changes | `catchem` and `final` rebuilt, `base`, `python`, `kokkos`, `cece` `CACHED` |
| `tools/ci.sh test ci` with the new mapping, the MET skip and the rename (11 tests, before the generator registrations) | 11 of 11 passed in 97 s: `proto_met_catchem` 30.7 s, `proto_met_catchem_np12` 18.9 s, `proto_cece_met` 26.2 s; MET `43 of 43 exports are reference-shared` and `0 hosted imports` in `met_catchem`, `hosted import extemis_anthro_NO ShareStatusField=shared ... rank=3 levels=1` in `cece_met` |
| `tools/ci.sh test ci` with the generator registrations (13 tests) | 13 of 13 passed in 85 s: `gen_configs_c48` 0.37 s, `gen_configs_cece_valid` 0.09 s, `proto_met_catchem` 29.5 s, `proto_met_catchem_np12` 19.0 s, `proto_cece_met` 26.3 s, `proto_met_catchem_bad_petcount` 0.39 s |
| CATChem `nuopc_contract_valid`, `test_nuopc_diag_output` (scratch stage, see above) | 2 of 2 passed; `7 emission import(s) bound`, 13 `not bound: category ... not configured or not active`, the named extent error for the `nz + 1` field |

### Caveats

- One CECE instance per executable and one `nz` for all its exports: the 17 surface species cost 127 levels each (40 MB per PET at C48, 160 MB at C96). Per-species export depth in CECE is the follow-up if that matters.
- A category of the CATChem emission map without a `processes/extemis/<name>` block is active by default: hand-written configs must switch unused categories off explicitly (the generator writes every category).
- The prune changes the contract of the five pre-existing optional met imports (they become truly optional); UFS provides them today.
- The generated set was first run in task 6 (section 12), which found four things the schema checks could not: the mapping's list indentation, `levels: 1` on 2-D stream variables, CATChem's unit spellings in the emission map and the `CECE -> MET` connector.

## 12. CECE, MET and CATChem on the generated configuration (task 6)

The first three-component run: CECE regrids every manifest category onto the host's tile blocks and exports it, CATChem consumes the 20 emission imports by reference sharing instead of reading files, MET provides the meteorology and the tracer field and, as a second consumer of one CECE export, writes the totals of the conservation check. Everything runs on the set `tools/gen_configs.py` writes; nothing under `build/gen` is edited by hand.

### Commands

```bash
uv run python -m tools.make_mock_data --resolution C48 --out data/C48
uv run python -m tools.gen_configs --rung cece_met_catchem --manifest data/C48/manifest.yaml --out build/gen/C48
```

```bash
tools/ci.sh test ci -R cece_met_catchem
```

By hand inside the image: `uv run python -m tools.stage_wm_run --rung cece_met_catchem --set build/gen/C48 --out build/protos/cece_met_catchem/run_C48_np6 --manifest data/C48/manifest.yaml --pets 6`, then `mpirun -np 6 ../../met_catchem/esmApp` in that directory. Then:

```bash
uv run python -m tools.check_conservation --expected data/C48/inventories/totals.yaml --run-dir build/protos/cece_met_catchem/run_C48_np6 --category anthro --variable SO2 --level 1 --zero-above --rtol 2e-6
```

`--level K` compares level K alone (CECE's exports are all `nz` deep, the inventory total of a surface category has one level); `--zero-above` requires every level above K to be exactly zero.

### What the generated set now contains (changes found by running it)

| Change | Why |
| --- | --- |
| `CATChem_field_mapping.yml` indents its lists (`  - standard_name: ...`) | CATChem's mapping reader (`parse_field_section`) is line based and skips `- ` items at the header's column without an error: CATChem and MET advertised 0 fields |
| `cece.yaml` declares `levels: 1` on every 2-D stream variable | CECE gives a variable without `levels` the grid's `nz` (`cece_io.cpp`) and then refuses the 2-D record (`AMIO field shape is incompatible with configured levels=127`) |
| `CATChem_emission.yml` writes CATChem's unit spellings (`kg/m2/s`, `mol/mol`, `molec/cm3`, `nmol/l`) through `catchem_units:` of `tools/defaults/gen_configs.yaml` | `catchem_emis_apply` converts only those and applies any other string as zero with a warning per cell (12 million lines per PET log, the builder's disk filled) |
| one `met_hosted_imports::` row (`extemis_anthro_SO2`, the rung's `hosted_imports`, written by staging) and the connector `CECE -> ATM`, which the driver adds before `ATM phase2` (section 24; until issue #21 a line of the generated `esm.configure`) | the driver adds only the connectors `runSeq::` names; MET reference-shares the same CECE allocation CATChem binds and writes `met_import_totals.yaml` |
| `Verbosity = low` (`0` since issue #21, as in the weather model's file) | NUOPC's `high` dumps every import on entry and exit of every Run: 56 MB per PET log for the day |
| CATChem diagnostics off (`diagnostics.output.enabled: false`) | aqmio's NetCDF output is not needed by any check; switch it on in a copy for a by-hand run |
| `met.tracers` of the manifest: `so2`, `no3`, `oh`, `h2o2` (kg/kg), `so4`, `oc1`, `oc2`, `bc1`, `bc2` (ug/kg) after `sphum` and `seas1..5` | the applied species accumulate in the host tracer field across steps; `dms_in` stays CATChem-internal (neither gas nor aerosol in the species file, the cap would refuse it) |

Other changes: CATChem logs `CATChem: emission import <name> ShareStatusField=<value>` for every bound emission import and refuses `not shared` (companion change on `feature/cece-coupling-proto`); MET logs `MET: tracer <name> area-weighted sum <x> at <hour>` on the hour; `esmApp` prints `<prototype>: memory per PET max virt <v> KB phys <p> KB (after init|at end)` (`ESMF_VMGetMemInfo`, current not peak); until 2026-11-30 the driver refused CECE with more than one DE per tile (`CECE needs one DE per tile`), a guard removed with CECE's corner halo (section 19).

### Run directory

`build/protos/cece_met_catchem/run_C48_np6/`: `PET0..5.ESMF_LogFile` (about 260 KB each), `met_import_totals.yaml` (127 levels per step for `anthro/SO2`). `tools/ci.sh test <label>` copies every run directory, `build/gen/` and `LastTest.log` to `build/ci-out/<label>/` after the run, green or red, and exits with ctest's status (`ctest.status`).

### Tests

| Test | Label | What |
| --- | --- | --- |
| `stage_cece_met_catchem`, `proto_cece_met_catchem`, `verify_cece_met_catchem` | `ci` | 6 PETs in the directory staged from `build/gen/C48`, pass on `cece_met_catchem: completed 120 steps` (fixtures `mockdata`, `genconfigs`); the directory still holds the set unmodified after the run |
| `log_cece_met_catchem` | `ci` | `tests/log_check.cmake` on the PET logs: `RealizeAccepted removed 0`, the six `category <c>: <n> field(s) read from NUOPC imports` lines (7, 4, 3, 1, 4, 1), `20 emission import(s) bound`, `MET: 43 of 43 exports are reference-shared`, 20 distinct `Realized export field ... (48x48x127)`, 20 distinct CATChem `ShareStatusField=shared`, MET's hosted import shared; no `not shared`, no `Removed unconnected export field`, no `open corner ring` |
| `growth_cece_met_catchem` | `ci` | MET's hourly `so2` sum at the last hour exceeds the first |
| `conservation_cece_met_catchem` | `ci` | `anthro/SO2` level 1 against `totals.yaml` at the 24 hourly stamps, levels 2..127 zero, `--rtol 2e-6` |
| `conservation_cece_met_catchem_tight_tolerance_fails` | `ci` | the same at `--rtol 1e-15`, passes on `exceeds rtol` |
| `stage_cece_met_catchem_np12`, `proto_cece_met_catchem_np12` | `ci` | the same set staged with `--pets 12` (1 x 2 DEs per tile; `gen_configs_c48_np12` is retired, section 24); the run completes 120 steps (until 2026-11-30 the test was `proto_cece_met_catchem_np12_fails` and asserted the driver's refusal `CECE needs one DE per tile`; section 19) |
| `gen_configs_c96`, `proto_cece_met_catchem_c96` | `c96` | the C96 set and run (6 PETs); registered, not run |

`tests/log_check.cmake` (`cmake -DRUN_DIR=<dir> -DSPEC=<file> -P tests/log_check.cmake`) reads a spec of `require`, `forbid`, `count <n>` and `grow` directives (POSIX extended regular expressions, `grep -E`) and fails on the first one that does not hold.

### Measured (2026-10-28, `tools/ci.sh test ci` on the cloud builder's amd64 node)

| Quantity | Value |
| --- | --- |
| `ctest -L ci` | 20 of 20 passed |
| `proto_cece_met_catchem` wall time | 574.7 s for 120 steps (4.8 s per step; `proto_cece_met` 26.0 s, `proto_met_catchem` 33.8 s) |
| memory per PET, max over PETs (physical) | 330 MB after init, 2.34 GB at the end (`proto_met_catchem` 167 / 299 MB, `proto_cece_met` 133 / 318 MB) |
| conservation, `anthro/SO2` level 1 | max relative error 1.529e-6 at 2021-03-23T02:00, the same as task 4's `anthro/NO` (the two variables differ by a constant factor), within 2e-6 |
| `so2` area-weighted sum in the host tracer field | 0 at 06:00, 9.61e4 at 07:00, 2.46e6 at 05:00 next day |
| `proto_cece_met_catchem_np12_fails` | 0.5 s |

### Caveats

- Measured at 6 PETs; the 12-PET run exists since 2026-11-30 (section 19).
- Point sources are off; the file readers stay in CATChem until task 7's switch.
- The 574.7 s above was OpenMP oversubscription, fixed since (section 13): with `OMP_NUM_THREADS` unset, CECE's Kokkos gave each of the 6 PETs all 16 cores. The memory is not a per-step leak: it plateaus at about 2.1-2.35 GB per PET within the first minute, as CECE's AMIO staging pools (one per data file, buffers of at least 32 MiB) fill; their sizing is a separate change.
- `no3` is both the anthro `NO` target (`add`) and a gmi oxidant (`replace`): it is not an accumulating tracer.
- `dms_in` is CATChem-internal and has no host tracer slot.

## 13. Performance: threads, memory, profiling (issue #12)

The task-6 run took 575 s and 2.35 GB per PET. Neither was resolution, CI length or a leak: CECE's Kokkos took every hardware thread on every PET (6 PETs x 16 threads on 16 cores), and CECE's AMIO staging pools (one per data file, buffers of at least 32 MiB) filled in the first minute.

### Threads

CECE's cap asks ESMF how many PEs its PET holds (`ESMF_VMGet(vm, localPet, peCount=)`) and hands that to `cece_set_host_thread_count` before the simulation is created; core init gives Kokkos that many OpenMP threads and ignores `OMP_NUM_THREADS`. A plain MPI launch gives 1 PE per PET; ESMF-managed threading (`ESMF_GridCompSetVMMaxPEs`, UFS's `<COMP>_omp_num_threads`) gives the component's threads. `driver.num_threads` in `cece.yaml` overrides both (experiments only; the generator does not write it). Without a host (CECE standalone) `OMP_NUM_THREADS` still applies. If Kokkos was initialized first by another component with more threads than CECE was given, core init fails by name. The image sets `OMP_NUM_THREADS=1 OMP_PROC_BIND=false` as a backstop for other OpenMP code. Every run logs:

- PET logs: `[Cap] Kokkos OpenMP threads from the ESMF VM: 1 PE(s) on this PET`
- stdout: `CECE: Kokkos OpenMP threads 1 (PEs on this PET 1, source vm)` (or `source config, driver.num_threads`, or `source OMP_NUM_THREADS`)

`proto_cece_met_catchem` runs with `OMP_NUM_THREADS` unset (`ENVIRONMENT_MODIFICATION`) and a 300 s timeout, so a return of the oversubscription fails it; `log_cece_met_catchem` requires the cap's line.

### Memory

`cece_amio` in `tools/defaults/gen_configs.yaml` (`worker_threads: 1`, `staging_buffer_count: 2`, `staging_buffer_capacity_bytes: 4194304`, `prefetch_depth: 1`) is written into `cece.yaml` as `driver.amio_*`. Since 2026-12-08 the block is `prefetch_depth: 0` with a new `staging_max_idle_bytes: 0`, and the pool no longer grows past its count (section 21, "What AMIO keeps between reads"); the rest of this paragraph is the state before that. A record larger than the capacity still gets a buffer of its own size, and a pool grows past its count on demand: AMIO logs about 25 informational `staging pool grew past configured buffer_count=2 (now 3 slots, ceiling 16)` lines per run. `log_cece_met_catchem` bounds the end-of-run memory: `below 1200000 cece_met_catchem: memory per PET max virt [0-9]+ KB phys ([0-9]+) KB \(at end\)` (`tests/log_check.cmake`'s `below <limit> <regex>`: every captured integer at most the limit; `log_check_below_fails` is its failure case on a fake log at task 6's 2348368 KB).

### Profiling CECE

Three layers, cheapest first:

1. **ESMF's profiler, no code.** `ESMF_RUNTIME_PROFILE=ON ESMF_RUNTIME_PROFILE_OUTPUT=SUMMARY` writes `ESMF_Profile.summary` in the run directory: Init/Run time per component and phase, max/min over PETs. CECE's cap adds ESMF trace regions under its phases: `CECE: create sim` and `CECE: bind exports` (InitializeRealize), `CECE: import copy`, `CECE: cece_sim_step` and `CECE: timestamp` (Run). They cost nothing unless profiling or tracing is on (ESMF_refdoc 53.4.1-53.4.2).
2. **Kokkos regions in CECE's core**, read with Kokkos Tools. `CECE::Step` (the same span as `CECE: cece_sim_step`), `CECE::AdvanceTime` with one child per stream named by its file (`CECE::AdvanceTime::anthro`, ...), `CECE::RegridPlan` (first step), `CECE::Read`, `CECE::Regrid`, `CECE::WriteBandToImport`, `CECE::Run`, `CECE::Stacking`, `CECE::ExportCopy`. They are Kokkos core API (`Kokkos::Profiling::ScopedRegion`), compiled in always and a no-op without a tool; a tool is a shared library Kokkos loads at run time from `KOKKOS_TOOLS_LIBS` (Kokkos must link libdl, `KOKKOS_ENABLE_LIBDL`). CECE does not depend on Kokkos Tools; a stack without it (spack-stack) only loses this readout. Where the regions go: one per stage with its own cost driver (streams and records for ingest, cells and source size for the regrid, species x `nz` x cells for stacking, exports x `nz` x cells for the copy); entered at most a few dozen times per step (per stream, never per variable or per cell); nested so the children account for the parent; if `CECE::Step`'s self time in the report exceeds 10 %, the uncovered code gets a region.
3. **Sampling.** gdb stack samples of one rank: `gdb -p $(pgrep -x esmApp | head -1) -batch -ex 'thread apply all bt'` a few times during the run (inside the container, `--cap-add=SYS_PTRACE` for a by-hand run).

The `profile` label runs layers 1 and 2:

```bash
tools/ci.sh test profile
```

`tools/ci.sh` builds the image with `--build-arg KOKKOS_TOOLS=on` for this label (Kokkos Tools 5.2.0, `kp_space_time_stack` and `kp_kernel_timer` in `/opt/kokkos-tools/lib`; off by default, so the CI image is unchanged). Tests: `proto_cece_met_catchem_profile` (the C48 run in `run_C48_np6_profile/`, stdout tee'd to `kokkos_stdout.txt`), `profile_esmf_cece_met_catchem` (the summary holds `[CECE] RunPhase1` and the five cap regions), `profile_kokkos_cece_met_catchem` (the report holds the core regions; reported as skipped when CMake finds no `kp_space_time_stack`). Outputs land in `build/ci-out/profile/build/protos/cece_met_catchem/run_C48_np6_profile/`.

### Measured (2026-10-28, cloud builder amd64 node, C48, 6 PETs, 120 steps)

| Quantity | Task 6 | Now |
| --- | --- | --- |
| `ctest -L ci` | 20 tests, about 11 min | 21 of 21 passed, about 2.5 min of tests |
| `proto_cece_met_catchem` | 574.7 s | 52.9 s |
| `proto_cece_met` | 26.0 s | 11.1 s |
| memory per PET at the end, max over PETs (physical) | 2.35 GB | 867 MB |
| conservation, `anthro/SO2` level 1 | 1.529e-6 | 1.529e-6 |

Profile (`tools/ci.sh test profile`, 5 of 5 passed; per-PET mean over the 120 steps, ESMF summary and Kokkos space-time-stack):

| Region | Time | Per step |
| --- | --- | --- |
| `[cece_met_catchem] RunPhase1` (whole run loop) | 51.8 s | |
| `[CATCHEM] RunPhase1` | 28.7 s | 0.24 s |
| `[MET] RunPhase1` | 12.1 s | 0.10 s |
| `[CECE] RunPhase1` | 10.9 s | 0.091 s |
| `CECE: cece_sim_step` / `CECE::Step` | 10.9 s / 10.2 s | 0.085 s |
| `CECE::Run` | 7.66 s | |
| `CECE::Stacking` (`StackingEngine_FusedSpeciesKernel` 6.21 s) | 6.73 s | |
| `CECE::ExportCopy` | 0.93 s | |
| `CECE::AdvanceTime` | 2.59 s | |
| `CECE::AdvanceTime::gmi` / `anthro` / `fire` / `dms` / `fengsha` | 1.29 / 0.66 / 0.44 / 0.06 / 0.05 s | |
| `CECE: import copy`, `CECE: timestamp`, the four connectors | < 0.01 s each | |
| CECE init (`create sim` 0.064 s, `bind exports` 0.041 s) | 0.11 s | |

`CECE::Step`'s self time is about 0 % (its children account for it), so the region set covers the step. CECE's largest cost is stacking all 20 species over 127 levels, 17 of them 2-D (the `nz`-deep exports of section 12); the ingest's largest self time is per variable in `gmi` and `anthro` (49 % and 31 % of their regions outside `Read`/`RegridPlan`/`WriteBandToImport`: the per-variable allreduces and time-axis checks). The tool prints six `allocation ... was not in the currently allocated set` warnings for buffers allocated before it attached; they do not affect the timings.

## 14. Emission inputs: imports only (task 7, issue #14)

CATChem takes every emission input of the prototype from CECE through NUOPC imports and opens no emission file. The switch is CATChem's, on the companion branch `benkozi/CATChem@feature/cece-coupling-proto`.

### The `source` key

`processes: extemis: source:` in CATChem's science config:

- `file` (the default when the key is absent): CATChem's readers, exactly as before task 7. Imports that are connected and cover a whole category are still bound (the task-5 behaviour, which `nuopc_contract_harness` relies on); every other category reads its `source_file`, point and volcanic categories their `.rc` table. UFS `catchem_control` has no `source` key, so it runs this way.
- `nuopc_import`: every active category must be fed by connected imports. CATChem skips the timing setup (the init-time `AQMIO_ReadTimeCoord` open) and never calls the readers; a `source_file`, if present, is ignored.
- Anything else stops model initialize: `ConfigManager::validate()` reports `processes/extemis/source: unknown source value: <v>` with `use one of: file, nuopc_import`.

Rules under `nuopc_import`, both checked at initialize:

- An active point or non-gridded category (`format: volcano | point | point_rc | volcano_rc`, or `gridded: false`) fails `catchem_emis_init`: `catchem_emis_init: extemis source nuopc_import: category <c> is a point source (format=<f>, gridded=<T|F>); point sources need source: file`. An inactive one (`activate: false`, the generator's `point` block) is accepted.
- An active category with an unconnected import fails the binding step (`InitializeP2`, on the coupled and the standalone path): `CATChem: extemis source nuopc_import: category <c> has no connected import extemis_<c>_<variable> (no file fallback)`. `RealizeAccepted` has already removed the unconnected optional import and counts it (`RealizeAccepted removed <n> unconnected optional import(s)`).

### What a run opened (PET-log DEBUG lines)

Every emission input open writes one `ESMF_LOGMSG_DEBUG` line before it happens; ESMF logs DEBUG by default (refdoc 50.7.13 `ESMF_LogSet`: all non-trace messages):

- `CATChem: emission open category=<c> reader=<r> path=<p>`, `<r>` one of `tile` (aqmio tile read), `regrid` (`catchem_regrid_field`), `time_coord` (`AQMIO_ReadTimeCoord` through CATChem), `rank_probe` (`catchem_emis_detect_field_ranks`), `point_rc` (the `.rc` table).
- `AQMIO: open iomode=<read|write|create> path=<p>` in `AQMIO_Open` (once per DE, every caller, diagnostics included), `AQMIO: open iomode=read path=<p>` in `AQMIO_ReadTimeCoord`, and `AQMIO: open iomode=write1d|read1d path=<p>` for the diagnostic writer's 1-D and global-attribute files.

```bash
grep -h 'CATChem: emission open\|AQMIO: open' build/ci-out/ci/build/protos/cece_met_catchem/run_C48_np6/PET*.ESMF_LogFile | sort | uniq -c
```

On the generated set this prints nothing: diagnostics are off and every category is import-fed.

### The generator

- The default set writes `source: nuopc_import`, no `source_file`, `point: {activate: false, gridded: false}`.
- `--catchem-source-files` is the file-path comparison run (task 9): `source: file`, the manifest's inventory paths as `source_file`, and the 20 `extemis/` field-mapping entries with `advertise: false`, so CATChem advertises no emission import, nothing connects, and the readers feed every category. It needs a rung whose `extemis` pathway is `nuopc` and writes no CECE stream for the categories the files feed. Without the last part, `source: file` would still bind the connected imports and read nothing.
- `--cece-omit <category>/<variable>` (repeatable) leaves that import unconnected: CECE neither reads nor exports it, CATChem still advertises it. It is the input of the unconnected-import failure case; a pair that is not in the manifest, or that MET hosts (`anthro/SO2`), is a usage error (exit 2).

```bash
uv run python -m tools.gen_configs --rung cece_met_catchem --manifest data/C48/manifest.yaml --out build/gen/C48_unconnected --cece-omit anthro/NO
```

### Tests (`ci`)

- `log_cece_met_catchem` gained `require catchem_emis_init: extemis source=nuopc_import`, `require catchem_emis_update: Emission data updated` (a DEBUG line, so the next two cannot pass on a log without DEBUG), `forbid CATChem: emission open category=`, `forbid AQMIO: open iomode=read path=`.
- `log_check_forbid_fails`: `forbid` on a fake log holding an emission-open line must fail (`PASS_REGULAR_EXPRESSION "log_check: forbidden line found"`).
- `gen_configs_c48_unconnected` (fixture `genconfigs_unconnected`): the `--cece-omit anthro/NO` set under `build/gen/C48_unconnected`.
- `proto_cece_met_catchem_unconnected_fails`: that set on 6 PETs in `run_C48_np6_unconnected/`; passes on `cece_met_catchem: Initialize( (user))? failed` on stdout, fails on `MPI_ABORT|ORTE_ERROR_LOG|completed <n> steps`.
- `log_cece_met_catchem_unconnected`: its PET logs require `RealizeAccepted removed 1 unconnected optional import(s)` and the `has no connected import extemis_anthro_NO (no file fallback)` error, and forbid both open lines. esmApp prints only which phase failed; the named error is in the PET logs, so the message check is this test, not a pass expression on the run.

CATChem's own tests for the switch live in its suite (`tests/test_config_validation.cpp`, `tests/test_nuopc_emis_source.F90` with eight `nuopc_emis_source_<case>` tests, `nuopc_contract_multi_de_fails`) and run in CATChem's CI, not in this repository's `ctest`.

### Two CATChem fixes in the same PR

- In `file` mode a failed init-time time-coordinate read (missing or unreadable `source_file`, unparsable time units) now stops initialize: `catchem_emis_read_time_coord: FATAL ERROR: File not found for time coord: <p>` and `catchem_emis_init: FATAL ERROR: Failed timing setup for category: <c>`. It used to be ignored, and the first update then failed on the same file. Point categories are no longer probed for a time coordinate (an `.rc` table has none).
- The cap stops on a PET holding several DEs of an import field: `CATChem: import field <f> has <n> DEs on this PET; CATChem needs one DE per PET (localDeCount must be 1)`. It used to log `localDeCount must be 1` and run on the last DE's coordinates. The prototype driver's own one-DE-per-PET check is unchanged.

### Measured (2026-10-29, `tools/ci.sh test ci` on the cloud builder's amd64 node)

| Quantity | Value |
| --- | --- |
| `ctest -L ci` | 25 of 25 passed (21 before task 7, plus `gen_configs_c48_unconnected`, `log_check_forbid_fails`, `proto_cece_met_catchem_unconnected_fails`, `log_cece_met_catchem_unconnected`) |
| `proto_cece_met_catchem` | 52.6 s, 120 steps |
| emission-open lines in its PET logs | 0 (`CATChem: emission open`, `AQMIO: open`) |
| conservation, `anthro/SO2` level 1 | 1.529e-6 (unchanged) |
| memory per PET at the end, max over PETs (physical) | 869 MB |
| `proto_cece_met_catchem_unconnected_fails` | 1.3 s; `Initialize (user) failed` on stdout, the named error in all six PET logs |

## 15. Realistic synthetic data: the ExtData catalog and the realistic profile (issue #17)

Two parts: a scrape of what a real `catchem_control` run reads (the files CATChem opened, then their layout and statistics on the platform that holds them), and a second parameter set of the mock data step that mirrors it. The analytic profile is unchanged: `--profile analytic` (the default) writes content-identical files to the task-2 command (checked 2026-11-06 against the `develop` tooling on this Mac, every variable, attribute and total equal; `totals.yaml` gains a `files` list per category).

### 15.1 The catalog of a run's file reads (here)

The issue's PET log comes from CATChem `benkozi/CATChem@feature/log-all-filepaths` (`3096a859`, on `v2.1.0`, not the prototype's companion pin), whose readers log `CATCHEM_FILE_READ: format=<yaml|netcdf|point_ascii|binary> source=<routine> path=<path>`. The companion branch's task-7 line `CATChem: emission open category=<c> reader=<r> path=<p>` is parsed too.

```bash
uv run python -m tools.extdata_catalog scan-log PET000.ESMF_LogFile.log --out tools/defaults/extdata/file_catalog.json
```

The catalog (`tools/extdata.py` `FileCatalog`, checked in) lists every unique path with its format, role (`config`, `optics`, `inventory`, `point_table`), reader counts, the CATChem categories and model times that read it (from the preceding `catchem_emis_update: reading emission for <c> @ <t>` or `catchem_emis_populate_category` line), the PETs and the point count of a volcanic table. For the issue's log: 30 files, 4 config, 6 optics, 18 inventory, 2 point tables (97 points each), 110 log lines, PET 0 only. `tools/tests/fixtures/catchem_file_read_PET000.txt` is the log trimmed to the lines the parser reads; a test keeps the checked-in catalog equal to a fresh scan of it.

### 15.2 Describing the files on Ursa

Only the script and the catalog travel; uv installs the dependencies (netCDF4, numpy) from the script's PEP 723 header at run time (the first run needs outbound HTTPS; a cached environment is reused afterwards; `UV_CACHE_DIR` can point at scratch).

```bash
scp tools/extdata_catalog.py tools/defaults/extdata/file_catalog.json ursa:/path/of/choice/
```

```bash
UV=/path/to/uv
EXTDATA=/scratch4/NAGAPE/epic/role-epic/UFS-WM_RT/NEMSfv3gfs/input-data-20260617/GOCART/p8/ExtData
cd /path/of/choice && $UV run --script extdata_catalog.py describe --extdata-root "$EXTDATA" --catalog file_catalog.json --out extdata_headers.json --copy-tables volcanic/
```

```bash
scp 'ursa:/path/of/choice/{extdata_headers.json,volcanic/*.rc}' tools/defaults/extdata/
```

Per catalogued `ExtData/` file the headers JSON (`ExtDataHeaders`) records the NetCDF model, size, dimensions, every variable with dtype, dimensions, shape and typed attributes, the detected `lon`/`lat`/`lev`/`time` axes (count, extent, spacing, uniformity, direction, every value, decoded time stamps), per data variable the value statistics (min, max, mean, std, non-zero and fill fractions, per-record sums and, on uniform grids, area-weighted sums; `--no-stats` skips them, `--stats-max-bytes` caps the unpacked size, default 8 GiB), and for a volcanic table the parsed rows (`PointTable`: `lat lon emission bottom top`, `degrees_north degrees_east "kg S s-1" m m` as `catchem_emis_read_points` reads them, row count, malformed rows, ranges, total emission). `--copy-tables` copies the tables verbatim. Here, `uv run --script tools/extdata_catalog.py --help` took 5.4 s including the environment build (2026-11-06). **Run on Ursa on 2026-11-06** (uv resolved Python 3.14.7; 26 files described, every variable with statistics): `tools/defaults/extdata/extdata_headers.json` (2.1 MB) and `volcanic/so2_volcanic_emissions_Carns.2021032{2,3}.rc` (97 rows each, 337.3 kg S s-1 per day) are checked in; `test_checked_in_headers_validate_when_present` validates them. What the real files look like: every 0.1° inventory (CEDS, QFED, MEGAN, HTAP, FENGSHA 10 km inputs) is 3600 x 1800 from -179.95; CEDS and MEGAN are `NETCDF4_CLASSIC`, float32 with fill -1e31, one record at 00Z (`hours since <day> 00:00:00 GMT`), a `lev` dimension of size 1 the data variables do not use, and a float64 `AREA` map first; QFED is one record at 12Z (`minutes since`); the nine HTAP climatologies have 12 records (`hours since 2010-01-15`) and fill 1e20; GMI is 144 x 91 (pole-centred) x 127 levels, top-down pressures 0.013 to 998.76, 14 records (`minutes since 2020-12-17`), empty unit strings and fill 1e15; DMS is 360 x 181 (pole-centred) on `longitude`/`latitude`, 12 records; the FENGSHA soil inputs (`clayfrac`, `sandfrac`, `sep`, `uthres`) have no time dimension at all while `albedo_drag` in the same file has 12; the 9 km drag file is 4444 x 2222 float64 with NaN fill and month-start records.

### 15.3 The realistic profile

```bash
uv run python -m tools.realistic_defaults --catchem-config extern/CATChem/tests/Configs/Default/CATChem_new_config.yml --emission-map extern/CATChem/tests/Configs/Default/CATChem_emission.yml
```

writes `tools/defaults/manifest_realistic.yaml` (`--headers`, `--catalog`, `--base`, `--out` default to the settings) from the headers, the catalog, CATChem's production `extemis` block and emission map, and the analytic defaults (clock, land mask, meteorology, Earth radius). Per catalogued category: the CATChem template as the file path (`ExtData/...`, relative to `--out`, daily files with `%y4%m2%d2`), `frequency` as the cadence, the config's `regrid_method` (`neareststod` maps to CECE `nn`), a grid from the file's axes (count, extent, origin; pole-centred when the first latitude is ±90; a non-uniform axis is reproduced as uniform with the same count and extent), `is_2d` and `reverse_vertical` (`top_down`), a `layout` (NetCDF model, coordinate names, dtype, fill value, dimension order, the file's own monthly or static time coordinate, the daily record hour; no bounds or area variables), the emission map's variables with the file's units and long names, and magnitudes from the statistics (background = mean, source amplitude = max above it, sources on the mask's continents, ocean spots for `dms`, one global source for `gmi` and the aviation categories; analytic fallbacks with a warning when a variable has no statistics). **Three values are chosen so the dust scheme emits, and are not the files' distribution** (issue #30, 2026-12-22; section 30): FENGSHA's threshold velocity (`dust/uthres`) and drag partition (`fengsha/PC`) flag the cells that do not erode with 999 and 10, so their scraped mean and maximum (550 and 999; 8.0 and 10) describe the flag, and a mock built from them emits nowhere. A variable mapped to `MET_USTAR_THRESHOLD` is its scraped minimum on every cell of the mask (0.185933), one mapped to `MET_RDRAG` is 0.9 with no seasonal cycle (FENGSHA skips a cell above 1), neither has sources; and when a built category feeds the dust scheme the meteorology's soil moisture is 0.05 instead of the analytic 0.25 (Fecan's correction is 1.7 to 3.4 at 0.25 and 1.0 to 1.9 at 0.05, against the 1.45 that 0.9 x 0.3 m/s clears) and the five dust bins (`dust1` to `dust5`, ug/kg) follow the analytic tracers, so MET totals them (20 tracers with `sphum`, 19 totalled). The soil moisture is also the surface wetness CATChem's dry deposition reads. Point categories (`format: volcano`) become `layout: {format: point_table}` with no variables; the mock step copies the checked-in tables. Categories in the config but not in the catalog (`point`, `INPUT/PT.nc`) are left out with a warning; a mapped variable missing from the file, a missing or broken header, a 3-D file whose level count is not the clock's `n_levels`, variables without a time dimension outside a static category, or an unknown NetCDF model is exit 2 by name. Facts the real files forced: dtype, fill and the time-dimension flag come from the category's own variable (CEDS and MEGAN start with a float64 `AREA` map; the FENGSHA soil inputs share a file with a time-bearing field), the file's level values and units are written verbatim (`layout.lev_values`), a NaN fill becomes `null` (xarray writes NaN by default), an empty unit string falls back to the emission map's spelling, and `ship` is masked by the ocean. Scraped magnitudes are rounded to six significant digits, so yamlfix (the pre-commit hook, run on the builder's output before committing) leaves every value unchanged; the checked-in `manifest_realistic.yaml` (2026-11-06, regenerated 2026-12-22 for the dust values: 19 categories, 5 grids: `inventory` for the land mask, `g3600x1800`, `g144x91p`, `g360x181p`, `g4444x2222`) is pinned by two digests and by rebuilding an equal model in `test_realistic_defaults.py`.

```bash
uv run python -m tools.make_mock_data --resolution C48 --out data/C48_realistic --profile realistic --grid-factor 10
```

writes the 20 files under `data/C48_realistic/ExtData/<real relative path>` (its own directory: the analytic set's `manifest.yaml` and `inventories/totals.yaml` under `data/C48` are what the generator and conservation tests read, and the first cloud run of the fixture into `data/C48` overwrote them, failing 14 `ci` tests) (one file per calendar day for daily categories, the CEDS file written once with the ten variables of `anthro1`, `anthro2` and `ship`), copies the volcanic tables from `tools/defaults/extdata/volcanic/`, and records the coarsened grids in `manifest.yaml` (the factor rounds the cell counts and keeps the extent, so 4444 x 2222 becomes 444 x 222 and pole-centred grids keep their polar centres). Measured here: 1.5 s, 20 MB at factor 10. The resolution is the performance lever for the generation and for CECE's ingest: CTest registers `make_mock_data_realistic` (`ci`, factor 10, fixture `mockdata_realistic`), `gen_configs_realistic` (`ci`, section 16; it replaced `gen_configs_realistic_refused`, which held the generator's refusal of the realistic manifest until issue #18) and `make_mock_data_realistic_c96` (`c96`, factor 5, 0.5°; the real 0.1° sizes are `--grid-factor 1` by hand, about 4.5 GB), all behind `if(EXISTS tools/defaults/manifest_realistic.yaml)` in `tests/mockdata/CMakeLists.txt`.

The realistic profile also writes the six GOCART optics tables CATChem's production science config names in its `mie:` section (`ExtData/monochromatic/optics_{SS.v3_3,DU.v15_3,BC.v1_3,OC.v1_3,NI.v2_5,SU.v1_3}.nc`), because the settling scheme (`gocart/simple_scheme`) refuses to initialize without them: `Settling optics directory is not a readable directory: './ExtData/monochromatic/'`, and with the `mie` section removed `Settling gocart/simple_scheme requires a non-empty 'mie.files' section`. The real tables are 74 to 317 MB each, nearly all of it the phase-function moments (`pmom`, `pback`) the settling scheme never reads. `tools/optics.py` writes synthetic ones from the scrape (`extdata_headers.json`, role `optics`): the real file's data model (`NETCDF3_CLASSIC`), dimensions (`nMom` shrunk to one entry), variables, types and attributes, without the two moment variables; `rh` from 0 to 0.99, `lambda` from 0.25 to 40 micrometres, dry radii from the smallest scraped `rEff` to the geometric middle of its range, a growth factor rising with humidity (to the scraped maximum where the table has `growth_factor`, never past the scraped `rEff` maximum), a wet density falling from the scraped dry value toward water, and the scraped mean for every other variable (`bext`, `bsca`, `bbck`, `g`, `qext`, `qsca`, `rMass`, `refreal`, `refimag`). No random numbers; six files, 2.0 MB together; they are not in the manifest, which describes the emission inventories. They let the production configuration run; their optical values are not physical results. What `GOCART2G_MieMod` requires of a table (`extern/CATChem/src/external/GOCART/Process_Library/GOCART2G_MieMod.F90:191-259`): dimensions `rh`, `lambda`, `radius`; variables `lambda`, `rEff`, `bext`, `bsca`, `bbck`, `g`, `rh`; `pback`, `growth_factor`, `rhop`, `refreal` and `refimag` are optional.

### Schema additions (`tools/manifest.py`)

`Cadence` gains `daily`, `RegridMethod` `neareststod`, `CeceMapalgo` `nn`; `LatLonGrid.pole_centred` and `LatLonGrid.coarsened(factor)` (rounding, any factor); `Category.layout: FileLayout` (`format`, `model`, `lon_name`, `lat_name`, `lev_name`, `time_name`, `dtype`, `fill_value`, `lev_before_time`, `write_bounds_and_area`, `daily_record_hour`, `time_dimension`, `lev_values`, `lev_units`, `time_axis: ExplicitTimeAxis {units, calendar, values}`); several categories may share a file (same grid, cadence, levels and layout, distinct variable names) and any category name is allowed (the generator's defaults still decide what `gen_configs.py` accepts). `CategoryTotals.files` lists every file written for a category. Settings: `extdata_defaults_dir`, `file_catalog_filename`, `extdata_headers_filename`, `volcanic_dirname`, `realistic_defaults_file` (`PROTOS_REALISTIC_DEFAULTS`).

### Measured (2026-11-06, this Mac)

| Quantity | Value |
| --- | --- |
| `uv run pytest tools/tests` | 210 passed, coverage 100 % |
| `describe` on Ursa (2026-11-06, `uv run --script`, Python 3.14.7) | 26 files, statistics for every variable, 2.1 MB JSON |
| `tools/realistic_defaults.py` | 19 categories, 5 grids, 1511 lines of YAML |
| realistic C48 generation, `--grid-factor 10` | 1.5 s, 20 files, 20 MB |
| `scan-log` on the issue's log | 30 files, 12 KB JSON |
| `uv run --script tools/extdata_catalog.py --help` (first run, environment build included) | 5.4 s |
| analytic C48 regeneration (`--profile analytic`) | 3.9 s, content identical to the `develop` tooling |
| `tools/ci.sh test ci` (cloud builder amd64 node, 2026-11-06) | 27 of 27 passed, 138 s total: `make_mock_data_realistic` 1.9 s, `gen_configs_realistic_refused` 0.3 s, `proto_cece_met_catchem` 53.5 s (unchanged). The first attempt did not start (expired Docker Hub login, `no credentials found for https://index.docker.io/v1/`); the second failed 14 tests because the realistic fixture wrote into `data/C48` and overwrote the analytic manifest and totals, fixed by `data/C48_realistic`; the third is the result here |

## 16. The three components on the realistic set (issue #18)

The task-6 run on the realistic profile: CATChem's 19 production categories at their real relative paths, grids (coarsened ten times), time coordinates, level order, variable names and units; 18 of them gridded, 33 emission imports, two of them hosted by MET. The generator gained a second defaults file, per-file stream timing, inactive categories and the per-run window files of the daily series; nothing changed in CECE or CATChem. The window files are gone since section 22: CECE reads the daily files by their date-token pattern.

### Commands

```bash
uv run python -m tools.make_mock_data --resolution C48 --out data/C48_realistic --profile realistic --grid-factor 10
uv run python -m tools.gen_configs --rung cece_met_catchem_realistic --manifest data/C48_realistic/manifest.yaml --out build/gen/C48_realistic
```

```bash
tools/ci.sh test ci -R realistic
```

By hand inside the image: `uv run python -m tools.stage_wm_run --rung cece_met_catchem_realistic --set build/gen/C48_realistic --out build/protos/cece_met_catchem/run_C48_realistic_np6 --manifest data/C48_realistic/manifest.yaml --pets 6`, then `mpirun -np 6 ../../met_catchem/esmApp 2>&1 | tee cece_stdout.txt` in that directory. Then:

```bash
uv run python -m tools.check_conservation --expected data/C48_realistic/inventories/totals.yaml --run-dir build/protos/cece_met_catchem/run_C48_realistic_np6 --category anthro1 --variable SO2 --level 1 --zero-above --min-matches 1 --rtol 2e-5
```

```bash
uv run python -m tools.check_conservation --expected data/C48_realistic/inventories/totals.yaml --run-dir build/protos/cece_met_catchem/run_C48_realistic_np6 --category dust --variable sep --level 1 --zero-above --min-matches 1 --rtol 3e-3
```

### The generator defaults (`tools/defaults/gen_configs_realistic.yaml`)

A second parameter set, named by the rungs `cece_met_catchem_realistic` and `catchem_cece_control` as their `category_defaults` (or selected with `--defaults`; the `PROTOS_GEN_DEFAULTS` setting is gone), because the analytic file is digest-pinned and its category set must equal the analytic manifest's. Per production category (from `extern/CATChem/tests/Configs/Default/CATChem_new_config.yml`): `apply_method` (`replace` for `gmi`, `dms`, `dust`, `fengsha`), `vertical_dist` (`P100` for `anthro1` and `ship`, `P500` for `anthro2`, `Ppbl` for `fire`, `aviation_lto|cds|crs` for the nine aviation categories, `none` otherwise), `plume_rise: sofiev` and `scale_factor: 0.7778` for `fire` (new `CategoryDefaults.scale_factor`), and the production emission map (`CATChem_emission.yml`: `biomass -> so2, oc1, oc2, bc1, bc2` with `[1.0, 0.9, 0.9, 0.8, 0.2]`, `SO2 -> so2, so4` with `[0.97, 0.045]`, the `MET_*` targets of the FENGSHA inputs). `volcano` is `inactive: true` (new `CategoryDefaults.inactive`): written to `processes/extemis` as `{activate: false, gridded: false}` next to CATChem's own `point`, no map entry, no import, no CECE stream (CECE has no point path, ufs-community/CECE#167). `hosted_imports` are `anthro1/SO2` and `dust/sep` (not `clayfrac`: it carries fill cells, see below). `time_interpolation` (new `CategoryDefaults.time_interpolation`, default `linear`) is CATChem's key of the same name on its file path: the production config leaves it out, which means `none`, for `anthro1`, `anthro2`, `ship` and `gmi`, and sets `linear` for every other category. `catchem_units` maps the real files' strings (`kg/m2/s`, `kg m-2 s-1`, `kg s-1 m-2`, `mol/mol`, `nmol l-1`, `-`, `count`, `1`) to the four spellings `catchem_emis_apply` converts (`kg/m2/s`, `mol/mol`, `nmol/l`; the `MET_*` inputs bypass the conversion, their `1` is informational). `daily_hold` and `monthly_anchor` are not written: they are absent from the production config and inert on the import path (`catchem_emis_mod.F90:440-500` never enters the file-time bracket under `source: nuopc_import`). A test keeps the shared keys (`prototype`, `verbosity`, `processes`, `diagnostics`, `run_sequence`, `cece_amio`) equal to the analytic file's; `prototype` stays `cece_met_catchem` because it is the esmApp pass line and the log prefix.

### What the generated set does differently

| Change | Why |
| --- | --- |
| `cece.yaml`: the daily categories (`anthro1`, `anthro2`, `ship` on CEDS, `fire` on QFED, `bio` on MEGAN) name the manifest's date-token pattern as it stands (`.../ExtData/CEDS/v2019/%y4/CEDS.2019.emis.%y4%m2%d2.nc`, `.../QFED/%y4/%m2/qfed2.emis_so2.006.%y4%m2%d2.nc4`, `.../MEGAN_OFFLINE_BVOC/v2019-10/%y4/MEGAN.OFFLINE.BIOVOC.%y4.emis.%y4%m2%d2.nc`), `cadence: daily`, `taxmode: extend` (section 22; until then a window file under `build/gen/C48_realistic/streams/`, joined by `tools/stream_window.py`, because CECE read one fixed file per stream) | CECE expands `%y4 %m2 %d2 %h2 %n2` from the simulation time and joins the day's file with the neighbouring day's when a step needs it (ufs-community/CECE#205, the first part of #165); a file missing for the simulation date itself always fails, a missing neighbour is one WARNING and the day's file alone under the stream's `taxmode`. `tools/gen_configs.py` writes no data: it checks that every daily file of the run exists and stops by name when one does not |
| the realistic manifest's clock has `daily_days_before: 0` and `daily_days_after: 1` (section 22; `daily_padding_days: 1` until then): the daily series are written for 2021-03-22 to 24, three files per template, the days Ursa's `ExtData` holds | What CECE does with day-spaced records (`time_label: auto`): a midnight stamp labels the day it opens and a noon stamp is the day's centre, so both CEDS/MEGAN (00Z) and QFED (12Z) records are centred at 12Z, the MAPL and CATChem 12Z-knot convention (`catchem_emis_dt_weight`). A daily file holds one record, so CECE joins it with a neighbour's to place a step. Before the first knot (22 March 12Z) the step needs the 21 March file, which does not exist: `taxmode: extend` holds the 22 March record. Under `limit` the pull request refuses the step from its commit `21d469f` on; the commit tested here (`b386894`) did not check a lone one-record file and would have warned and gone on. That is why `tools/cece_yaml.py` `stream_timing` writes `extend` unless the clock has a day on each side. From 12:12 on the linear series (QFED, MEGAN) blend the 22 and 23 March files, across midnight too; the held CEDS series is the 22 March record until midnight and the 23 March record after; the 24 March files are needed from 23 March 12Z on. The volcanic point tables are copied for the run's two days only (two tables are checked in); the analytic clock keeps 0 and 0 |
| `taxmode: cycle` for the nine HTAP 2010 files, DMS 2011 and the FENGSHA drag 2022; `limit` for GMI | `tools/cece_yaml.py` `stream_timing` decodes a monthly category's explicit time axis: an axis that does not bracket `[start, end]` is a climatology CECE reads by year wrap (`cece_time_indexing.cpp` `find_bracket_impl`: period = span + last interval, about 365 days for a 12-record mid-month axis, so 2021-03-22 resolves between the March and April 2010 records), a bracketing one (GMI, Dec 2020 to Jan 2022) keeps `limit`; the analytic monthly axis (the start year) stays `limit` |
| `cadence: series`, `taxmode: extend`, `levels: 1` for the timeless FENGSHA soil file | AMIO describes a variable without a time dimension as one record and CECE serves it as `single record` |
| `mapalgo: nn` for `dust` and `fengsha` | the manifest's `cece_mapalgo` of `neareststod`, now exercised on the host-block path for the first time |
| `CATChem_new_config.yml`: `reverse_vertical: true` for `gmi` | derived from the manifest's `level_order: top_down`; CATChem's import copy flips a 3-D field when set (`catchem_emis_copy_imports`, `catchem_emis_mod.F90:742`; since section 29 the shared emission step, `catchem_emis_apply_field`), CECE copies levels in file order; the analytic `gmi` (`bottom_up`) stays `false` |
| `CATChem_new_config.yml`: `scale_factor: 0.7778`, `plume_rise: sofiev` for `fire`; `volcano` and `point` inactive | the production config |
| two `met_hosted_imports::` rows (the rung's `hosted_imports`, written by staging) | the conservation checks of the daily and the timeless path |
| `cece.yaml`: `tintalgo: nearest` for `anthro1`, `anthro2`, `ship` and `gmi`, `linear` for the rest | CATChem's `time_interpolation` per category: without the key CATChem holds the record of the current period (the production log opened the 22 March CEDS file at 06Z and the 23 March file at midnight, never two at once; GMI is a monthly step). With CECE's `time_label: auto` a midnight-stamped daily record is held for the day it opens, so `nearest` switches at 00Z exactly as CATChem does. Blending them, as the first version did, would differ from `catchem_control` by construction |

### Run directory

`build/protos/cece_met_catchem/run_C48_realistic_np6/`: the PET logs, `met_import_totals.yaml` (two hosted imports) and `cece_stdout.txt`: CECE's per-step stream lines (`[RANK:n] [INFO] [DRIVER] Reading time slice i/n from '<file>' for field '<var>' (<note>, time=<iso>)` and `Interpolating time slices i & j/n (w=<w>) ...`) go to stdout, not to the PET logs, so the run tees them (as the profile run does) and the timing check reads that file.

### Tests

| Test | Label | What |
| --- | --- | --- |
| `gen_configs_realistic`, `gen_configs_realistic_cece_valid` | `ci` | the set under `build/gen/C48_realistic` (fixture `genconfigs_realistic`, after `mockdata_realistic`), rung `cece_met_catchem_realistic`; CECE's validator on its `cece.yaml` |
| `stage_cece_met_catchem_realistic`, `proto_cece_met_catchem_realistic`, `verify_cece_met_catchem_realistic` | `ci` | 6 PETs, 120 steps in the directory staged from the realistic set, stdout tee'd to `cece_stdout.txt` |
| `log_cece_met_catchem_realistic` | `ci` | the PET logs: `RealizeAccepted removed 0`, the 18 per-category `<n> field(s) read from NUOPC imports` lines (3, 3, 4, 1, 4, nine times 1, 3, 1, 4, 1), `33 emission import(s) bound`, `MET: 43 of 43 exports are reference-shared`, 33 distinct `Realized export field ... (48x48x127)`, 33 distinct `ShareStatusField=shared`, both hosted imports shared, no `not shared`, no emission open, no `Unrecognized emission field units`, no `Unrecognized vertical_dist option`, no `DRIVER FATAL`, one Kokkos thread per PET, memory per PET below the ceiling |
| `timing_cece_met_catchem_realistic` | `ci` | `cece_stdout.txt` (a line per bracket change): the held CEDS window read as record 2 of 4 at 2021-03-22T06:00 and as record 3 at 2021-03-23T00:00, never interpolated; GMI read as record 4 of 14, never interpolated; the QFED window blended between records 1 and 2 (w = 0.75) at 06:00 and, with MEGAN, between 2 and 3 from 12:12; the HTAP 2010, DMS 2011 and FENGSHA 2022 climatologies between records 3 and 4 of 12, all `decoded axis`; `dust_clayfrac` and `dust_sep` as `single record` although their file has a 12-record time axis; no `degraded arithmetic`, no `outside the coverage`, no `DRIVER FATAL` |
| `growth_cece_met_catchem_realistic` | `ci` | MET's hourly `so2` sum grows |
| `conservation_cece_met_catchem_realistic_anthro1`, `conservation_cece_met_catchem_realistic_dust` | `ci` | `anthro1/SO2` level 1 at 2021-03-23T00:00 (the one CEDS stamp inside the run, where the held record of 23 March comes into force) at `--rtol 2e-5` (measured 1.513e-5, consd from the coarsened 1° grid) and `dust/sep` level 1 at the first step (the static record's stamp) at `--rtol 3e-3` (measured 2.008e-3: `nn` is not conservative, the check proves the timeless read), levels 2..127 zero, `--min-matches 1`; the analytic run keeps the 24-stamp check at 2e-6 |

`gen_configs_realistic_refused` (section 15) is retired. Every realistic test is registered behind `if(EXISTS tools/defaults/manifest_realistic.yaml)`.

### Measured (2026-11-06, `tools/ci.sh test ci -R realistic` on the cloud builder's amd64 node)

| Quantity | Value |
| --- | --- |
| `uv run pytest tools/tests` | 231 passed, coverage 100 % |
| realistic C48 generation, `--grid-factor 10` (here) | 27 files written (26 inventories plus the land mask; four per daily template), 31 MB with the two volcanic tables |
| `gen_configs` on the realistic manifest (here) | 10 outputs: the seven files plus the three window files (`CEDS.2019.emis.nc` 10.4 MB, `MEGAN.OFFLINE.BIOVOC.emis.nc` 3.1 MB, `qfed2.emis_so2.006.nc4` 0.8 MB; the classic-model CEDS window is uncompressed) |
| `proto_cece_met_catchem_realistic` wall time | 76.9 s for 120 steps (the analytic run 53.5 s): 18 streams, 16 data files, 33 exports |
| memory per PET, max over PETs (physical) | 420 MB after init, 946 MB at the end (ceiling 1.2 GB, as the analytic run's) |
| conservation, `anthro1/SO2` level 1 at 2021-03-23T00:00 | relative error 1.513e-5 (rtol 2e-5) |
| conservation, `dust/sep` level 1 at 2021-03-22T06:00 (2026-11-09) | relative error 2.008e-3 (rtol 3e-3; `nn`); the first version hosted `dust/clayfrac`, 6.840e-4 |
| CECE slice lines in `cece_stdout.txt` | 63 (one per bracket change); 14 `time_label 'auto'` warnings (one per daily variable) |
| the realistic subset (`-R realistic`, 9 tests) | 9 of 9 passed, 86 s |
| the whole `ci` label (`tools/ci.sh test ci`, 2026-11-06) | 34 of 34 passed, 222.7 s (budget 10 min); `proto_cece_met_catchem` unchanged |

The first realistic run (2026-11-06) completed and passed its log check at the first attempt; the timing spec was then rewritten to CECE's actual day-centred bracketing (it had assumed midnight-to-midnight brackets) and the two conservation tolerances were set from the measured errors.

### Follow-up after the weather-model comparison (2026-11-09)

Comparing the run with `catchem_control` (same clock, levels, categories and emission map) found three properties of the real files and of CATChem's production config the first version did not reproduce; all three are now in the realistic set.

| Property | What the real side does | What changed here |
| --- | --- | --- |
| time interpolation per category | CATChem holds the record of the current period unless the category sets `time_interpolation: linear`; `anthro1`, `anthro2`, `ship` and `gmi` do not | `CategoryDefaults.time_interpolation` (`linear` or `none`), written as CECE's `tintalgo: linear` or `nearest`; the four held categories are `none` in `gen_configs_realistic.yaml` |
| fill cells | `clayfrac` and `sandfrac` are NaN over 77 % of the real file (the ocean); every other mapped variable has no fill cell | `Variable.missing_where_masked`: the layout's fill value (NaN when it has none) where the category's mask fraction is below the land mask's threshold, instead of zero; the builder sets it when the scraped `fill_fraction` is above zero. The synthetic file has 80 % fill cells at factor 10. Totals skip them. MET hosts `dust/sep` instead of `dust/clayfrac` (a total over NaN is NaN) |
| the soil file's time axis | the real file has a 12-record time axis (`hours since 2018-01-01`, month starts) and `albedo_drag(time, lat, lon)` next to the timeless soil variables | `FileLayout.time_bearing_sibling`, and `time_axis` allowed with `time_dimension: false`: the synthetic file carries the axis and a sibling on `(time, lat, lon)`; the category's own totals stay one record at the clock start |

What the run showed (2026-11-09, cloud builder): CECE's `nn` regrid passes the fill cells through and neither CECE nor CATChem stops on them (neither masks fills, and CATChem's own regrid reader does not either, so this is parity with production; the prototype runs no dust process, so nothing consumes the values); AMIO reports the timeless variables as one record although their file has twelve, and CECE serves them as `single record`; the held CEDS records switch at 2021-03-23T00:00:00 as in the production log.

Not reproduced, by decision or for lack of a fact: the neighbouring days were an open question here and are settled in section 22 (Ursa's `ExtData` holds 22, 23 and 24 March and no 21 March file; CATChem falls back to the current day's file when a neighbour is missing, and so does CECE under `taxmode: extend`); the sentinel 999 in the real `uthres` (it inflates the scraped mean the synthetic background is taken from); GMI's `limit` is right for 2021 only (the production config pins the 2021 file for any year).

Measured for the follow-up (2026-11-09, cloud builder): `uv run pytest tools/tests` 235 passed at 100 % coverage; the realistic run 75.4 s for 120 steps, 935 MB per PET at the end; the whole `ci` label 34 of 34 in 219.3 s.

### The checked-in weather-model set, run as it is (issue #16, label `wm`)

The sync test proves `configs/wm/catchem_cece_control/` is what the generator writes; this run proves the files run. `tools/stage_wm_run.py` stages a run directory the way a weather-model regression test would, and the prototype runs in it:

```bash
uv run python -m tools.stage_wm_run --rung catchem_cece_control --set configs/wm/catchem_cece_control --out build/protos/cece_met_catchem/run_wm_catchem_cece_control_np6 --manifest data/C48_realistic/manifest.yaml
```

```bash
tools/ci.sh test wm
```

- **Staged:** the five YAML files of the set copied unmodified; `CATChem_species.yml` copied from the CATChem submodule; `ExtData` linked to the manifest's directory (the realistic mock data; `--extdata` names another target; the only link since section 22, when the `streams` link to the window files went); `fd.yaml`, the prototype's base dictionary with `fd_extemis.yaml` appended; `ufs.configure`, the set's `ufs.configure.atmaero_cece.IN` with its placeholders filled (`proto_met`, `catchem`, `cece`, PET bounds `0 5`, one thread, `ESMF_LOGKIND_MULTI`, the manifest's coupling step) followed by a delimited block of the five keys only the prototype driver reads (`prototype:`, `manifest:`, `data_root:`, `field_dictionary:`, `grid_source:`). The tool replaces only an empty directory or one it staged (marker `.wm_run_staged`); `--verify` compares a directory with the set again. `--rung` names the rung the set was generated for (it gives the file list, the hosted imports and the run's name; section 24). `--pets` must be a multiple of six (exit 2 otherwise), and the tool runs from any working directory: the species file and the base dictionary resolve against the repository root.
- **Driver:** `catchem_config_file:`, `catchem_field_mapping_file:` and `cece_config_file:` are now optional and default to `CATChem_new_config.yml`, `CATChem_field_mapping.yml` and `cece.yaml` in the run directory, so the weather model's configure file needs no prototype path key. No `met_hosted_imports::`, so the run sequence is the pushed one line for line, and there is no conservation check (the realistic run keeps those).
- **What runs:** CATChem's production science config, all seven processes (`seasalt`, `dust`, `carbchem`, `settling`, `drydep`, `so4chem`, `wetdep`), on the analytic meteorology with the manifest's fifteen host tracers, the optics tables of section 15, 120 steps at C48 on 6 PETs. `grid.number_of_levels: 64` and the 2024 dates in the production file do no harm: the cap takes levels and clock from the host.
- **Tests (`wm`):** `stage_wm_catchem_cece_control`; `proto_wm_catchem_cece_control` (passes on `wm_catchem_cece_control: completed 120 steps`; stdout to `wm_stdout.txt`, mpiexec's status to `wm_exit_status.txt`); `exit_wm_catchem_cece_control` (the status is 0) with its failure case `exit_wm_nonzero_fails` (also `ci`); `stdout_wm_catchem_cece_control` (no `CATChem ERROR`, no `ERROR LOCATION`, no invalid wavelength, no double free, no signal); `verify_wm_catchem_cece_control` (the directory still holds the set unmodified after the run); `log_wm_catchem_cece_control` (the realistic log evidence without the hosted imports, the driver's default file names, no ERROR line in a PET log, at most 1.7 GB per PET).

Measured on the cloud builder, 2026-11-10 (`tools/ci.sh test "ci|wm"`, 46 of 46 passed: the 40 `ci` tests and the 6 that carry `wm` only; `exit_wm_nonzero_fails` carries both labels): the run takes 336 s (74 s for the realistic run), 0.52 GB per PET after initialize and 1.44 GB at the end (0.93 GB), exit status 0, `wm_stdout.txt` 1.0 MB without an error line. It is kept out of `ci` for its run time.

Two defects the first registered run (2026-11-10) exposed, both fixed:

| Symptom | Cause | Fix |
| --- | --- | --- |
| after `completed 120 steps` every process aborted: `double free or corruption (!prev)`, signal 6, mpiexec status 134 | `esmApp` held ESMF twice. FindESMF (the weather model's module) prefers the static `libesmf.a`; CECE's `libcece_driver.so` and `libcece_core.so` are linked against `libesmf.so`. The shared library's references resolve to the executable's copy, both copies register a destructor for the same global, and a non-empty one is freed twice at exit: the backtrace is `~vector<MPI_Datatype>` (`ESMCI::VMK::customType`) called from `__cxa_finalize` in `libesmf.so`'s finalizer (symbolized on a non-PIE link with `LD_DEBUG=files` load maps). The other prototype runs carried the same two copies and exited cleanly, presumably because that vector stayed empty | the top-level `CMakeLists.txt` points the `esmf` target at `libesmf.so` when the installation has one (`ESMF linked shared: ...` at configure); every executable of the repository now links one shared ESMF. The same hazard exists in any executable that links `libesmf.a` and loads a CECE built as shared libraries against `libesmf.so` |
| the run completed, but stdout held 1.66 million `CATChem ERROR: Error in running GOCART Chem_SettlingSimple scheme` blocks (`wavelength of 5.5000000000000003E-007 is an invalid value`), 624 MB, and memory reached 3.40 GB per PET | the first synthetic optics tables had no 550 nm channel; GOCART looks a wavelength up by exact match within 1e-9 m (`GOCART2G_MieMod` `getChannel`). CATChem reports a failing process on stdout and carries on, and nothing reaches the PET logs | `tools/optics.py` puts 550 nm on the wavelength axis; `stdout_wm_catchem_cece_control` forbids the error lines, because a completed run proves nothing about its processes without it |

## 17. Alignment with the weather model (issue #16)

The prototype now has the shape the coupling takes in the ufs-weather-model: the driver holds no grid for CECE, the components carry the weather model's labels, the meteorology provider runs in the weather model's two phases, and the configuration files a regression test would stage are checked in, compared with what the generator writes, and run as they are. The companion change in CECE is the host-geometry source (ufs-community/CECE#166, `extern/CECE` `d22e8d4` and `7aea59b`, section 5).

### Where CECE's grid comes from

The CECE cap has three grid sources, tried in this order (`extern/CECE/docs/driver_configuration.md`):

| Source | How it is named | Log line | Who uses it |
| --- | --- | --- | --- |
| a field of another component | `call CECE_SetHostGeometry(host_comp, field_name, rc)` before CECE initializes | `[Cap] grid source: host field <host>/<field> (tileCount=<n>, local DE <d> of tile <t>)` and `[Cap] Host grid block: ... (48x48), corners 49x49` | every prototype run with CECE; the weather model |
| a grid attached to the CECE component | `ESMF_GridCompSet(cece, grid=...)` | `[Cap] Parent grid: ...` | the prototypes before this task |
| the grid block of `cece.yaml` | nothing | `[Cap] No parent grid or mesh ...` | CECE standalone |

`proto_driver.F90` calls `CECE_SetHostGeometry(met_comp, "inst_tracer_mass_frac", rc)` once, after every component is added, and no longer attaches the grid to CECE: the grid goes to the meteorology provider only, CATChem gets it through the reference-shared tracer import, and CECE reads it from the provider's realized export field at the start of its own realize phase. That works in one initialization because a NUOPC driver runs each initialize phase over its children in the order they were added (`NUOPC_Driver.F90:2722-2812`) and a sibling's export state is reachable through its component handle; geometry transfer could not deliver a grid to a provider in the same pass (NUOPC_refdoc 2.4.7). Naming both a host field and an attached grid is an error (`[Cap] both a parent grid on the component and a host ...`); a second call replaces the first (`[Cap] host geometry source replaced: <old> -> <new>`). The host-block path still needs one DE per PET and a closed corner ring (CECE#163), so the driver keeps refusing 12 PETs when CECE is listed.

**Order rule:** the host precedes CECE in `EARTH_component_list:`. The generator refuses a list that breaks it (`list ATM before CECE (CECE's grid comes from ATM's tracer field)`); a hand-written file that breaks it stops in CECE's initialize with the cap's message, `... of <host> is not realized; the host must precede CECE ...` (`proto_cece_met_bad_order_fails`, `log_cece_met_bad_order`). A CECE component without a `proto_met` component is refused by the driver by name.

### Decomposition

The driver passes `decompflagPTile = ESMF_DECOMP_SYMMEDGEMAX` in both dimensions of every tile to `ESMF_GridCreateMosaic` and `ESMF_GridCreateCubedSphere`, as the FV3 cap's forecast grid does (`UFSATM/fv3/module_fcst_grid_comp.F90:232-241`); ESMF's default is `BALANCED` (ESMF_refdoc 55.14). With one or two DEs along a dimension of an even tile size the two rules split alike, so no registered run exercises the difference.

### Labels and model keys

| Was | Is | Not renamed |
| --- | --- | --- |
| `MET` | `ATM` | the `MET: ` log prefix, `met_hosted_imports::`, `proto_met.F90`, the prototype and test names, CATChem's `MET_*` field names |
| `CATCHEM` | `CHM` | the `CATChem: ` log prefix, file and test names |
| `CECE` | `CECE` | |

The driver selects a component by `<LABEL>_model:` (`proto_met`, `catchem`, `cece`), as UFSDriver does (`CHM_model: catchem`), and knows no label itself: an unknown model is a named failure, an unknown label is not. The generator accepts `ATM`, `CHM` and `CECE` only (`tools/driver_config.py` `COMPONENT_MODELS`).

### Run sequence and the two ATM phases

```
runSeq::
  @720
    ATM phase1
    CECE
    ATM -> CHM
    CECE -> CHM
    CHM
    CHM -> ATM
    CECE -> ATM
    ATM phase2
  @
::
```

This is the weather model's `atmaero` sequence with CECE in it; `CECE -> ATM` is the one line the weather model does not have (it feeds the hosted imports the conservation checks read) and the checked-in template omits it. `proto_met.F90` registers the run phases `phase1` and `phase2` with `NUOPC_CompSetEntryPoint(ESMF_METHOD_RUN, phaseLabelList=..., userRoutine=routine_Run)` and then specializes each (`specPhaseLabel=`); the entry-point call is marked deprecated (NUOPC_refdoc 3.6.39) but is the only way to add a run phase, and the FV3 cap does the same.

- **`phase1`** fills the exports for the step. Its timestamp routine sets the model clock back to the driver's current time (`NUOPC_CheckSetClock(..., forceCurrTime=.true.)`, NUOPC_refdoc 3.9.6) and stamps the exports at the step start. That reset is all `phase2` needs to pass NUOPC's default run-clock check; no `label_SetRunClock` override is required.
- **`phase2`** copies CATChem's tracers back, records the hosted import totals, and logs the tracer sums. It fails by name if `phase1` has not run in the step (`MET: run phase phase2 entered before phase1 in this step`; a flag `phase1` sets and `phase2` clears, so a sequence that begins with `phase2` stops in the first step) or if it starts at a time other than the step start `phase1` recorded.
- **Default phase** (since section 27; before it a bare `ATM` line failed with `MET: no default run phase`): a bare `ATM` line runs `phase1` and then `phase2`, as UFSATM's `ModelAdvance` does. Only the ATM-only driver row writes that line. The generator still refuses a sequence with CECE or CHM that does not run `ATM phase1` and then `ATM phase2` once each.

Two things read differently from before. The hosted totals of a step are now recorded in the step that produced them, not one step late: `met_import_totals.yaml` holds 120 records from 06:00:00Z in 720 s steps. The hourly tracer-sum lines are written in `phase2` and labelled with the step end, so the 24 lines run 07:00 to 06:00 next day where they ran 06:00 (zero) to 05:00.

### The configuration set

`configs/wm/catchem_cece_control/` is the hard copy of what a weather-model regression test would stage for CATChem fed by CECE:

| File | What it is |
| --- | --- |
| `cece.yaml` | CECE's configuration: 18 streams, 33 exports, paths relative to the run directory (`ExtData/...`; the five daily streams as date-token patterns, e.g. `ExtData/CEDS/v2019/%y4/CEDS.2019.emis.%y4%m2%d2.nc`) |
| `CATChem_new_config.yml` | CATChem's production science config with `processes.extemis` replaced by the generator's block (`source: nuopc_import`); everything else is the production file |
| `CATChem_emission.yml` | the emission map; equal to the production map for every category it holds, and without `volcano` (a point table, not gridded, inactive in the generated `extemis` block) |
| `CATChem_field_mapping.yml` | the submodule's mapping plus the 33 emission import entries |
| `fd_extemis.yaml` | the 33 emission entries, a fragment to append to `fd_ufs.yaml` |
| `ufs.configure.atmaero_cece.IN` | the weather model's `ufs.configure.atmaero.IN` with the CECE block and the two CECE run-sequence lines added, placeholders (`@[cece_model]`, `@[cece_petlist_bounds]`, `@[cece_omp_num_threads]`) included |

The generator writes it as rung `catchem_cece_control` (the ladder row names the category defaults and CATChem's production science config as the base), with a four-line provenance comment and no time stamp or absolute path, so two runs give the same bytes:

```bash
uv run python -m tools.gen_configs --rung catchem_cece_control --from-defaults tools/defaults/manifest_realistic.yaml --resolution C96 --out build/wm_configs/catchem_cece_control
```

The build runs that command on every build (target `wm_configs_catchem_cece_control`, into the build tree, never the source tree). To refresh the checked-in copy after a change to the ladder, a defaults file, the base config or the generator, then review the diff and commit it:

```bash
cmake --build build --target update_wm_configs_catchem_cece_control
```

To see what the set changes against the production files, diff `CATChem_new_config.yml` and `CATChem_emission.yml` against `extern/CATChem/tests/Configs/Default/`, and the template against `tests/parm/ufs.configure.atmaero.IN` of the weather model (a byte copy at `5651397` is the fixture `tools/tests/fixtures/ufs.configure.atmaero.IN`; `tools/tests/test_wm_configs.py` holds each of these comparisons as a test). The run-directory layout is the only one since issue #21: the absolute layout the prototype runs used (absolute paths, `esm.configure`, the generation record, `--pets`) is gone, and every prototype run is staged from such a set (section 24). `configs/wm/` is excluded from the whitespace, end-of-file, yamlfix and yamllint hooks, because a hook that rewrote a generated file would break the byte comparison. The resolution is `C96` by default and changes nothing in the files: the grid comes from the host field.

Running the set unmodified is the `wm` label, described at the end of section 16.

### CTest additions

| Test | Label | What it holds |
| --- | --- | --- |
| `log_cece_met` | `ci` | the provenance lines of the `cece_met` run: grid from the host field, no `Parent grid` line |
| `proto_cece_met_bad_order_fails`, `log_cece_met_bad_order` | `ci` | CECE listed before its host stops at initialize with the cap's message |
| `proto_cece_met_bad_phase_order_fails`, `log_cece_met_bad_phase_order` | `ci` | `ATM phase2` before `ATM phase1` stops in the first step with MET's message (added after the PR review, with the flag) |
| lines added to `log_cece_met_catchem` and `log_cece_met_catchem_realistic` | `ci` | the provenance lines; both `MET: run phase ...` lines at 2021-03-22T06:00:00 (the `forbid MET: no default run phase` line was dropped in section 27, with the message) |
| `wm_configs_catchem_cece_control_in_sync` | `ci` | the build-tree set equals the checked-in set byte for byte; on a difference it names the file and prints the diff and the refresh command |
| `wm_configs_catchem_cece_control_stale_copy_fails` | `ci` | the failure case of that rule |
| `exit_wm_nonzero_fails` | `ci`, `wm` | the failure case of the exit-status check |
| `stage_wm_`, `proto_wm_`, `exit_wm_`, `stdout_wm_`, `verify_wm_`, `log_wm_catchem_cece_control` | `wm` | the checked-in set run as it is (section 16) |

In CECE's own harness (`extern/CECE/tests/nuopc_coupling/test_nuopc_field_coupling.sh`), scenarios 5a to 5d cover the host-geometry source: a single-tile host grid at 1 and 2 PETs, a six-tile host on 6 PETs with a reference-shared import, the replaced source, and the two failures (host not realized, host field plus attached grid). The single-tile host grid matches the standalone output within 1e-20 absolute, not bit for bit (round-off in the coordinates, 1.9e-24 measured on a field of 3e-10); 1 PET equals 2 PETs bit for bit.

### Measured

Cloud builder, amd64, one whole-label run per step; C48, 6 PETs, 120 steps unless noted.

| Step | Commit | `ci` tests | Label time | Analytic three-component run | Realistic run |
| --- | --- | --- | --- | --- | --- |
| before the task | | 34 of 34 | 219.3 s | | 75.4 s, 935 MB per PET |
| grid from the host field | `e80782b` | 37 of 37 | 220.0 s | 52.5 s, 871 MB | 73.6 s, 932 MB |
| labels, model keys, `SYMMEDGEMAX` | `87c7f2e` | 37 of 37 | 228.6 s | 54.7 s, 867 MB | 77.6 s |
| two ATM phases | `705ed53` | 37 of 37 | 219.3 s | 52.2 s, 868 MB | 73.8 s |
| checked-in set and sync test | `2dcbff9` | 39 registered; 37 of 37, then the 2 new ones after a one-line fix | | | |
| the set run as it is, one shared ESMF | `06cc844` | 40 of 40, with the 6 `wm`-only tests 46 of 46 | 556.5 s for both labels | 52.7 s, 864 MB | 74.3 s, 930 MB |
| PR review fixes (phase guard and its failure case) | after `9c070f2` | 42 of 42, with the 6 `wm`-only tests 48 of 48 | 549.9 s for both labels | 52.0 s | 73.6 s |

- **Conservation** is unchanged to the printed digits through every step: 1.529e-6 (`cece_met` and the analytic three-component run, `anthro/SO2`), 1.513e-5 (`anthro1/SO2`), 2.008e-3 (`dust/sep`, nearest-neighbour).
- **The weather-model set** runs in 336 s at 1.44 GB per PET, exit status 0 (section 16).
- **Python tooling:** `uv run pytest tools/tests` 279 passed at 100 % coverage (235 before the task).
- **Byte equality across platforms:** the set generated on Linux in the image equals the checked-in set generated on this Mac.

Not measured or not run: `SYMMEDGEMAX` where it differs from `BALANCED`; CECE's own CI on the new harness scenarios with the real CEDS file (they passed on the cloud builder with a synthetic stand-in); the `update_wm_configs_catchem_cece_control` target itself (the checked-in files come from the identical generator command); the `ci` label of `2dcbff9` as one run after its one-line script fix (the next step's run covers it); and after the last cloud run of `06cc844` the memory ceiling of `log_wm_catchem_cece_control` was tightened from 3.6 GB to 1.7 GB without a re-run (measured 1.44 GB).

## 18. Upstream `develop` merged into both submodules (2026-11-24)

Both companion branches took a merge of their `ufs-community` `develop`. Nothing about how the prototype is built or run changed; one generator rule is new.

| Submodule | Before | Upstream merged | After |
| --- | --- | --- | --- |
| `extern/CATChem` | `99a17a5c` | `af0232ea` (2.1.2-rc.1, 7 commits past the base `b22dc160`) | `aa6cd078` |
| `extern/CECE` | `1de3ef6` | `544ad82` (15 commits past the base `25f7209`) | `7225f3f` (merge), `a7dd236` (test fix) |
| `extern/CECE/extern/helm` | `a3e36e6` | | `5b7edff` |

To repeat a merge (neither checkout has a remote for `ufs-community`):

```bash
git -C extern/CECE fetch https://github.com/ufs-community/CECE.git develop
```

```bash
git -C extern/CECE merge --no-ff --no-commit FETCH_HEAD
```

```bash
git -C extern/CECE submodule update --init extern/helm
```

**CATChem.** No conflict. `src/external/musica` stays at the companion's `9a5768c6` (MUSICA main; back at `develop`'s `31bd9aa0` since 2026-12-22, section 25); upstream's batched gas chemistry (#220) and that MUSICA were merged textually and **were not compiled together here**: the image builds with `CATCHEM_BUILD_MUSICA=OFF` (user decision, 2026-11-24). CATChem's own CI is where that combination is proven.

**CECE.** Seven files conflicted against upstream's stream geometry pipeline (#124) and logger routing (#183):

- `build_regrid_plan` (`cece_regridder_utils.{hpp,cpp}`): upstream's signature (source and destination gridspec, two `GeometrySettings`) with the host block's `corner_lon`/`corner_lat` pointers appended. The explicit-corner destination mesh is chosen before upstream's destination logic, and explicit corners count as cell boundaries for upstream's new conservative prerequisite.
- `cece_driver_facade.cpp`: upstream's candidate plan and collective publication, with the corner arguments and the `CECE::RegridPlan` region; `cece_driver_create` and `cece_driver_create_block` both inside `extern "C"`.
- `cece_core_initialize_p1.cpp`: the companion's order (parse the config, then initialize Kokkos with the thread count from `driver.num_threads`, the VM or the environment), every line through `CECE_LOG_*` (CECE's pre-commit now forbids raw `std::cout`).
- `cece_cap.F90`, `test_coupling_app.F90`: `CECE_SetHostGeometry` and upstream's `cece_nuopc_export_spec` both public. `tests/CMakeLists.txt`: `test_grid_spec_block` next to upstream's geometry tests.

**What upstream changed for a configuration.** CECE refuses conservative regridding (`consd`, `consf`) when either grid is described by centres only: `conservative mapping needs prepared cell boundaries; center-only geometry cannot be reconstructed implicitly`. A source file with CF `bounds` on its coordinates is read as before. One without them needs `geometry_reconstruction: rectilinear_midpoint` on the stream; a destination generated from `driver.grid` needs the same key under `driver`. The host block is not affected: its corners come from the parent grid.

- The generator writes the stream key for a conservative stream whose file layout has no bounds (`cece_yaml.source_reconstruction`): every `consd` stream of the realistic profile and of the checked-in weather-model set (16 streams), none of the analytic profile.
- Two defects in upstream's own tests, visible only when `data/OC-em-anthro_CMIP_CEDS_2023.nc` exists (upstream's CI has no such file, so the tests are not registered there), fixed in `a7dd236`: the two CEDS example configs lacked the `driver` key above, and the coupling harness was registered with `tests/nccmp_var.c` although the script now executes its comparator.

**Runs** (all on the Build Cloud builder's amd64 node unless noted):

| Run | Result |
| --- | --- |
| `tools/ci.sh test "ci\|wm"` before the merge (`3a5fdb3`, pins `99a17a5c` / `1de3ef6`) | 48 of 48 in 562.3 s |
| the same after the merge (`403c85b`) | 48 of 48 in 592.6 s; `proto_cece_met_catchem` 56.3 s and 877 MB per PET, the realistic run 79.5 s and 933 MB, the weather-model set 362.1 s and 1.44 GB, exit status 0 |
| conservation, before → after | 1.529e-6 → 1.530e-6 (`anthro/SO2`, analytic), 1.513e-5 unchanged (`anthro1/SO2`), 2.008e-3 → 1.791e-3 (`dust/sep`, nearest-neighbour); the registered tolerances are unchanged |
| CECE's own suite on the merged tree (a scratch image stage with `CECE_BUILD_TESTING=ON`, GTest and RapidCheck fetched, a synthetic 72 x 36 stand-in with bounds for the CEDS file linked at `/work/data`) | 808 tests: 802 passed in the first complete run; the five CEDS tests passed after `a7dd236`, the coupling harness with all of scenarios 1a to 5d (5a within 1.3e-24 of standalone, np1 equal to np2 bit for bit); `test_verify_submodules_python` cannot run there (the build context has no `.git`) |
| `tools/ci.sh test c96` | 6 of 6 in 389.7 s: `proto_met_catchem_c96` (12 PETs) 91.0 s, `proto_cece_met_c96` (6 PETs) 47.4 s, `proto_cece_met_catchem_c96` (6 PETs) 240.4 s |
| `uv run pytest tools/tests`, `uv run pre-commit run --all-files` (this Mac, natively, not in the image) | 284 passed; every hook passed |

**The C96 three-component run** (`proto_cece_met_catchem_c96`, its first run): 120 steps in 240.4 s on 6 PETs, one `96x96` block with `97x97` corners per PET, 1.14 GB per PET after initialization and 2.27 GB at the end, `so2` growing to 2.557e6, no `ERROR` line in any PET log. Its stdout is not tee'd and it has no log, growth or conservation check registered, so a CATChem process failing on stdout would not have been seen (section 17's rule); the C48 runs carry those checks.

Not done: the branches are merged, not rebased; nothing was pushed by the agent; the CEDS tests ran against a stand-in, not the real file; the gas chemistry with MUSICA on (above).

## 19. Several DEs per tile: CECE's corner halo (CECE issue 163, 2026-11-30)

CECE's host-block path hands the core each PET's DE with its true cell corners. ESMF pads the CORNER stagger on a tile's upper edges only, so with several DEs per tile most DEs do not own their last corner row, their last corner column, or both. Since `790154c` the cap fetches them from the neighbouring DEs with one ESMF halo of the corner coordinates during realize (`extern/CECE/src/driver/nuopc/cece_cap_grid.F90`, `cece_cap_extract_local_block`; described in `extern/CECE/docs/driver_configuration.md`), and a grid it rejects on one PET is rejected on all of them. Nothing changes in how the prototype is configured: the driver's `regdecomp_per_tile:` (default 1 x PETs/6) may now be any layout with CECE in the run, and the driver's refusal `CECE needs one DE per tile` is gone.

Each PET logs `[CapGrid] corner ring: <a> corners owned, <b> from neighbouring DEs` next to `[Cap] Host grid block: ...`. A PET that stops because another PET rejected the grid logs `[CapGrid] <n> PET(s) rejected the parent grid; this PET stops with them`.

### Why an ESMF halo

- A Grid's own coordinate arrays cannot be haloed (its total region is its exclusive region, ESMF_refdoc 32.3.19), so the cap copies the corners into a CORNER-stagger field with an upper halo width of one and halos that (ESMF_refdoc 27.6.10, 27.6.60).
- HELM's HALO library exchanges data between ranks once it is told the neighbours, the counts and the indices. It does not derive them from an ESMF grid, which is the part this needs; ESMF derives them from the grid the cap already holds.
- Corners read from the supergrid file would bypass the grid the weather model's ATM component provides.
- The weather model builds its forecast grid with `ESMF_GridCreateCubedSphere` and ESMF's default corner padding (`UFSATM/fv3/module_fcst_grid_comp.F90:227-293`), the case tested here. A CORNER stagger without padding is neither refused nor supported.

### Commands

The probe and the comparison of its rings with the supergrid (label `probe`, never part of `ci`):

```bash
tools/ci.sh test probe -V
```

`grid_probe <mosaic> <tile directory/> [<DEs along i> <DEs along j>]` runs the halo on the mosaic, on ESMF's analytic cubed sphere and on a cubed sphere without corner padding, and writes each PET's ring to `corner_ring_mosaic_pet<p>.txt` in its run directory (`build/tests/grid_probe/run_np{6,12,24}/`; the `Dockerfile` test stage exports them to `build/ci-out/<label>/`). The comparison by hand:

```bash
uv run python -m tools.check_corner_ring --fix-dir data/C48/fix --resolution C48 --run-dir build/ci-out/probe/build/tests/grid_probe/run_np6 --run-dir build/ci-out/probe/build/tests/grid_probe/run_np12 --run-dir build/ci-out/probe/build/tests/grid_probe/run_np24
```

The first `--run-dir` is the reference. Exit status 0 when every corner equals the supergrid's value at every second point within `--atol-deg` (default 5e-5, `PROTOS_CORNER_RING_ATOL_DEG`), DEs sharing a corner hold the same bits, no corner is missing and none differs from the reference; 1 when one of these fails; 2 for a usage error. It runs natively on a Mac (the Python NetCDF library reads the fix files there).

The C96 case, on request like every `c96` test:

```bash
tools/ci.sh test c96 -R np24
```

### Tests

| Test | Label | What it checks |
| --- | --- | --- |
| `grid_probe_np6`, `grid_probe_np12`, `grid_probe_np24` | `probe` | the halo at 1 x 1, 1 x 2 and 2 x 2 DEs per tile; fixture of the next |
| `corner_ring_matches_supergrid` | `probe` | `tools.check_corner_ring` on the three runs' rings |
| `proto_cece_met_np12` | `ci` | CECE and MET at 12 PETs complete 120 steps |
| `log_cece_met_np12` | `ci` | 12 PETs report `48x24` blocks with `49x25` corners; six report 1176 corners owned and 49 from neighbours, six all 1225 |
| `conservation_cece_np12` | `ci` | the 12-PET totals against the inventory at the 6-PET tolerance (2e-6) |
| `totals_cece_np12_equal_np6` | `ci` | MET's totals of the 6- and 12-PET runs at every step, within 1e-12 |
| `proto_cece_met_catchem_np12` | `ci` | the three components at 12 PETs complete 120 steps |
| `proto_cece_met_c96_np24` | `c96` | C96 at 2 x 2 DEs per tile on 24 PETs completes 120 steps |

CECE's own tests of the change (`extern/CECE/tests/nuopc_coupling`, not built in this image: `CECE_BUILD_TESTING=OFF`): `test_cap_corner_ring_np{6,12,24}`, two comparisons of the 12- and 24-rank rings with the 6-rank ones, `test_cap_corner_ring_failure_is_collective`, `test_cap_corner_ring_open_count`, and scenarios 5e to 5g of `test_nuopc_field_coupling`.

### Measured (2026-11-30)

| Run | Where | Result |
| --- | --- | --- |
| `tools/ci.sh test probe -V` | cloud builder | 4 of 4. Mosaic and analytic cubed sphere: every ring closed at all three layouts, each haloed corner the right one. The cubed sphere without padding also reports closed rings, filled from other tiles |
| `tools.check_corner_ring` on those rings | this Mac, natively, and as a CTest test on the cloud builder | 14 406 corners at 6, 12 and 24 PETs: difference from the supergrid 0 in both coordinates, no two DEs disagree, none missing, none differs from the 6-PET run |
| CECE's nine tests (a session-local scratch image stage with `CECE_BUILD_TESTING=ON` and a synthetic CEDS stand-in) | cloud builder | 9 of 9. Rings at 12 and 24 ranks bit for bit the 6-rank ones; the sink's export bit for bit equal between 1 x 1, 1 x 2 and 2 x 2 DEs per tile; with 12 ranks on six DEs all 12 PETs stop together |
| `tools/ci.sh test "ci\|probe"` | cloud builder | 50 of 50 in 278.5 s. `proto_cece_met_np12` 8.3 s (6 PETs: 11.5 s); conservation at 12 PETs 1.530e-6 at 2021-03-23T02:00, the 6-PET value and stamp; 6-PET against 12-PET totals differ by at most 1.2e-15 over 120 steps; `proto_cece_met_catchem_np12` 41.4 s and 661 MB per PET at the end (6 PETs: 54.3 s, 880 MB) |
| `tools/ci.sh test c96 -R np24` | cloud builder | 2 of 2. `proto_cece_met_c96_np24` 27.9 s on 24 ranks of a 16-core node, `48x48` blocks with `49x49` corners; per tile the DEs report 2304 + 97, 2352 + 49, 2352 + 49 and 2401 + 0 corners (owned + from neighbours); 318 MB per PET at the end; no `ERROR` line |
| `uv run pytest tools/tests`, the pre-commit hooks on the changed files | this Mac, natively | 306 passed, coverage 100 %; every hook passed |

### Not run

- The weather model's `catchem_control` layout (C96, 4 x 8 DEs per tile, 192 PETs): not on a 16-core builder. It is task 10's, on an HPC system.
- A layout with a DE interior in both dimensions (3 x 3 DEs per tile or more).
- CECE's whole test suite on the changed tree (807 of 808 before, section 18); no C++ file changed. CECE's harness ran against a synthetic CEDS file, not the real one.
- `proto_cece_met_c96_np24` and `proto_cece_met_catchem_np12` are completion checks: neither has a conservation, log or growth check of its own.

## 20. Build trees from a module environment (assay integration, 2026-11-30)

The prototypes link CECE and CATChem from their build trees (sections 9 and 10), and until now the two CMake modules assumed the trees the image builds. [ufs-chem-assay](https://github.com/benkozi/ufs-chem-assay) will build the prototypes on Gaea C7 against spack-stack modules, where both trees look different. `cmake/catchem_build_tree.cmake` and `cmake/cece_build_tree.cmake` now follow the tree they are given; nothing changes in how they are used (`CATCHEM_ROOT`, `CECE_ROOT`, the trees at `<root>/build`).

| | The image's tree | A module environment's tree | What the module links |
| --- | --- | --- | --- |
| CATChem's yaml-cpp | vendored, `_deps/yaml-cpp-build/libyaml-cpp.a` (namespace `catchem_yaml`) | none: configured with `-DCATCHEM_USE_SYSTEM_YAML_CPP=ON` | the archive when the tree has it, in the linker group; else `find_package(yaml-cpp)`'s target |
| CATChem's Kokkos | off | `-DCATCHEM_ENABLE_KOKKOS=ON` | when the tree's `CMakeCache.txt` has `CATCHEM_ENABLE_KOKKOS` on: `Kokkos::kokkos`, `OpenMP::OpenMP_CXX` when Kokkos has the OpenMP backend, `${CMAKE_DL_LIBS}` (what CATChem links `cc_nuopc` with, its `CMakeLists.txt:591-609`) |
| CECE's Kokkos Kernels | fetched by HELM's AXIS, `_deps/kokkos-kernels-build/libkokkoskernels.a` | none: AXIS took the installed package | the archive when the tree has it, in the linker group; else `find_package(KokkosKernels)`'s `Kokkos::kokkoskernels`, after the group and before Kokkos |

The other twelve CATChem archives and the other CECE libraries are the same in both. A tree without the archive in an environment without the package stops the configure: `CATChem's yaml-cpp not found: ...`, `CECE's kokkos-kernels not found: ...`. A CATChem tree without a `CMakeCache.txt` is linked as a Kokkos-off build, with a warning. Each configure says what it chose, next to the existing `CATChem build tree:` and `CECE build tree:` lines:

```text
-- CATChem link set: vendored yaml-cpp; Kokkos OFF
-- CECE link set: its own Kokkos Kernels
```

### Tests

The image only ever has one layout of each tree, so the other one is held by stand-in trees: `tests/build_tree/standin` is a CMake project without a compiler (`LANGUAGES NONE`) that writes empty files at the paths the modules link, stubs the packages they look up, includes the two modules and fails on a wrong link set. It configures anywhere, on a Mac too:

```bash
cmake --fresh -S tests/build_tree/standin -B /tmp/build_tree -DCASE=environment -DPROTOS_CMAKE_DIR=$PWD/cmake
```

| Test | Label | What |
| --- | --- | --- |
| `build_tree_image` | `ci` | the image's trees: the vendored yaml-cpp and the fetched Kokkos Kernels are linked, no package is looked up |
| `build_tree_environment` | `ci` | a module environment's trees: `yaml-cpp::yaml-cpp`, `Kokkos::kokkos` and `OpenMP::OpenMP_CXX` on CATChem's target, `Kokkos::kokkoskernels` on CECE's, neither archive |
| `build_tree_no_kokkoskernels` | `ci` | no archive and no package: expects `CECE's kokkos-kernels not found:` (the rule's failure case) |
| `build_tree_no_yaml_cpp` | `ci` | no archive and no package: expects `CATChem's yaml-cpp not found:` (the rule's failure case) |

The two passing cases are judged by the configure's exit status, not by a line of its output: a CMake error that is not fatal lets the configure print its last line and still fail.

### Tests that assumed the image's toolchain

Two things in the tests held only for the image's GCC and ESMF 8.9.1:

- `esmf_version` expected `ESMF_VERSION_STRING=8.9.1`. It now expects the version of the ESMF the build was configured with: `FindESMF` reads major, minor and revision from `esmf.mk` (`ESMF_VERSION`), the executable prints `esmf_version: major.minor.revision=<M>.<m>.<r> string=<ESMF_VERSION_STRING>` from the library it runs against, and the test matches the numbers. In the image that is still 8.9.1; under a module environment it is that environment's ESMF. A configure that cannot read the three numbers stops. `esmf_version_other_fails` is the failure case: the same executable against `0.0.0` must not pass (`WILL_FAIL`).
- `esmApp` and `grid_probe` were compiled with `-Wall -ffree-line-length-none` whatever the compiler. These are gfortran's options and are now given under gfortran only (`$<COMPILE_LANG_AND_ID:Fortran,GNU>`). The sources have 39 lines over 132 columns, which is why gfortran needs the second; another compiler takes its own default.

### Fix files ahead of time (`--fetch-only`)

The mock-data fixtures download the FV3 fix files (section 8), each into its own `<out>/fix`. Where the tests run without a network (a compute node), the files are fetched beforehand on a node that has one, with the fixture's own arguments plus `--fetch-only`:

```bash
uv run --no-sync python -m tools.make_mock_data --resolution C48 --out data/C48 --fetch-only
```

```bash
uv run --no-sync python -m tools.make_mock_data --resolution C96 --out data/C96 --fetch-only
```

```bash
uv run --no-sync python -m tools.make_mock_data --resolution C48 --out data/C48_realistic --profile realistic --grid-factor 10 --fetch-only
```

```bash
uv run --no-sync python -m tools.make_mock_data --resolution C96 --out data/C96_realistic --profile realistic --grid-factor 5 --fetch-only
```

The command validates its arguments and builds the manifest as the full run does, so the directory is the one the fixture will use; then it fetches, validates and stops. Under `--out` it leaves `fix/` and nothing else. The fixture's later run finds the files present and valid and downloads nothing (`0 downloaded, 13 already present`). Exit status 1 when a download or a validation fails, 2 for a usage error, as without the flag. The Python suite's `c48_fixture_dir` (three real C48 files in `data/fixtures/C48`, section 8) has no such command: copy `C48_mosaic.nc`, `C48_grid.tile1.nc` and `C48_grid_spec.tile1.nc` there from `data/C48/fix`.

### The superbuild

Outside the image nothing built CECE and CATChem for the prototypes: the recipe was `RUN` lines in the `Dockerfile`. `superbuild/CMakeLists.txt` is that recipe as a CMake project (no language of its own), with three external projects: `cece` and `catchem` from the submodules, then `protos`, this repository, against the two trees. On a machine with a module environment loaded (compilers in `CC`, `CXX`, `FC`; `ESMFMKFILE`; Kokkos, Kokkos Kernels, ArborX and yaml-cpp findable; `uv` on the `PATH` and `uv sync --frozen` done):

```bash
cmake -S superbuild -B build
```

```bash
cmake --build build --parallel 8
```

```bash
ctest --test-dir build/protos --output-on-failure -L ci
```

| Target | Source | Build tree | Recipe |
| --- | --- | --- | --- |
| `cece` | `extern/CECE` | `build/cece/build` | `-DENABLE_ESMF=ON -DCECE_BUILD_TESTING=OFF` |
| `catchem` | `extern/CATChem` | `build/catchem/build` | `-DCATCHEM_BUILD_NUOPC=ON -DCATCHEM_BUILD_TESTING=OFF -DCATCHEM_ENABLE_KOKKOS=ON -DCATCHEM_BUILD_MUSICA=OFF -DCATCHEM_USE_SYSTEM_YAML_CPP=ON`, generator Unix Makefiles |
| `protos` | the repository | `build/protos` | `-DCECE_ROOT=build/cece -DCATCHEM_ROOT=build/catchem`; after the other two |

CATChem's recipe is not the image's (Kokkos off, vendored yaml-cpp): it is the build a module environment gives, and the link set follows it (above). Each project is configured exactly as it is standalone, in its own tree; the top-level `CMakeLists.txt` is unchanged and remains the way to build against two trees that already exist (the image).

What reaches the three configures, lowest precedence first:

1. The forwarded variables, when set on the superbuild's own command line: `CMAKE_BUILD_TYPE` (default `RelWithDebInfo`), `CMAKE_{C,CXX,Fortran}_COMPILER`, `CMAKE_{C,CXX,Fortran}_FLAGS`, `CMAKE_PREFIX_PATH`, `Kokkos_ROOT`, `MPIEXEC_EXECUTABLE`, `MPIEXEC_NUMPROC_FLAG`, `MPIEXEC_PREFLAGS` (the list is `PROTOS_SUPERBUILD_FORWARD`). One toolchain for all three; a value may hold spaces and lists. An MPI launcher for the tests goes here: `-DMPIEXEC_EXECUTABLE=$(command -v srun) -DMPIEXEC_NUMPROC_FLAG=-n`.
2. Each project's recipe.
3. `PROTOS_CECE_CMAKE_ARGS`, `PROTOS_CATCHEM_CMAKE_ARGS`, `PROTOS_CMAKE_ARGS`: more arguments for one project, semicolon-separated, last on its command line, where the last definition of a name wins (`-DPROTOS_CATCHEM_CMAKE_ARGS=-DCATCHEM_BUILD_MUSICA=ON`). A value that itself holds a semicolon cannot be written here; forward it.

| Variable | Default | Meaning |
| --- | --- | --- |
| `PROTOS_SUPERBUILD_TARGETS` | `cece;catchem;protos` | the targets to declare; fewer where only some sources are present. A dependency that is not declared is expected to exist already. An unknown name stops the configure |
| `CECE_ROOT`, `CATCHEM_ROOT` | `<build>/cece`, `<build>/catchem` | the models' roots; the trees are `<root>/build`. Never read from the environment |
| `PROTOS_CECE_SOURCE_DIR`, `PROTOS_CATCHEM_SOURCE_DIR`, `PROTOS_SOURCE_DIR` | `extern/CECE`, `extern/CATChem`, the repository | the three source trees |
| `PROTOS_CECE_GENERATOR`, `PROTOS_CATCHEM_GENERATOR` | the superbuild's, `Unix Makefiles` | CATChem's two NUOPC targets emit the same `.mod` files, which Ninja rejects (section 6) |

Each configure's output is in `build/logs/<target>-configure.log` (printed when the configure fails); the build output is on the terminal. Every build rebuilds what its sources changed: the external projects are always re-entered and their own build systems decide. Nothing is installed.

`tests/superbuild/standin.cmake` holds the superbuild's mechanics on three stand-in projects without a compiler, which print every variable they may be handed and build by touching a file:

| Test | Label | What |
| --- | --- | --- |
| `superbuild_all` | `ci` | the three targets: each model's recipe and none of the other's, the forwarded variables in all three (a flag value with a space, two lists), an extra argument overriding the recipe for its own target only, CATChem's generator, both models built before the prototypes configure, the roots inside the build directory whatever the environment says, the three logs |
| `superbuild_one_model` | `ci` | `PROTOS_SUPERBUILD_TARGETS=cece` with the other two sources absent |
| `superbuild_unknown_target` | `ci` | a name that is not a target: expects `superbuild: unknown target 'cecee'` (the rule's failure case) |

### The image on the superbuild

The image's `cece` and `catchem` stages no longer carry the recipe: each configures the superbuild with its one target and the image's paths, and builds it.

```bash
cmake -S /opt/protos-superbuild -B /tmp/superbuild -DPROTOS_SUPERBUILD_TARGETS=cece -DPROTOS_CECE_SOURCE_DIR=/opt/cece/src -DCECE_ROOT=/opt/cece -DPROTOS_CECE_GENERATOR=Ninja -DKokkos_ROOT=/opt/kokkos "-DPROTOS_CECE_CMAKE_ARGS=-DCECE_MPIEXEC_CONTAINER_FLAGS=ON;-DCMAKE_DISABLE_FIND_PACKAGE_netCDF=ON;-DCMAKE_INSTALL_PREFIX=/opt/cece/install"
```

```bash
cmake -S /opt/protos-superbuild -B /tmp/superbuild -DPROTOS_SUPERBUILD_TARGETS=catchem -DPROTOS_CATCHEM_SOURCE_DIR=/opt/catchem/src -DCATCHEM_ROOT=/opt/catchem -DKokkos_ROOT=/opt/kokkos -DPROTOS_CATCHEM_CMAKE_ARGS=-DCMAKE_INSTALL_PREFIX=/opt/catchem/install
```

What changed for the image, and what did not:

- **CATChem is the module-environment build now**: Kokkos on (the image's one Kokkos, `/opt/kokkos`, which CECE links too), the spack view's yaml-cpp 0.8.0 instead of the vendored copy, MUSICA still off. The stage fails unless the configure log holds `Using system Kokkos` and lacks `yaml-cpp not found on system`. The prototypes' configure then reports `CATChem build tree: /opt/catchem/build (12 archives, ...)` and `CATChem link set: installed yaml-cpp 0.8.0 from <view>/lib/cmake/yaml-cpp; Kokkos ON`: the environment branch of the link set, linked for real for the first time.
- **CECE's build is the same** (same options, Ninja, Kokkos Kernels fetched by AXIS: `CECE link set: its own Kokkos Kernels`).
- The trees, the install trees and the two `configure.log` files are where they were (`/opt/cece`, `/opt/catchem`); `cmake --install` still runs in each stage, after the superbuild.
- **The stamp that wipes a cached tree now holds the recipe** (the superbuild file and the stage's arguments) next to the compilers, `esmf.mk` and Kokkos. A tree reconfigured in place keeps what the old recipe built, and the link sets go by what is in the tree: a CATChem tree switched to the installed yaml-cpp would still hold the vendored archive, and the prototypes would link that. The first build after the change therefore rebuilt both models from scratch (`new toolchain or recipe, clean build tree`). The same holds by hand: wipe a tree before changing its yaml-cpp or Kokkos Kernels provider.
- `esmApp`'s yaml-cpp, as the test stage reports it: `0 catchem_yaml::, 188 YAML:: defined; shared: 1 libyaml-cpp` (990 and 770 with the vendored copy, section 10). CATChem and CECE now share spack's `libyaml-cpp`; ESMF still embeds its own.
- An edit to `superbuild/CMakeLists.txt` rebuilds both model stages. The superbuild's third target, `protos`, is not used by the image: CI and `tools/ci.sh` configure the top-level project against the two trees, as before.

### Measured (2026-11-30)

| Run | Where | Result |
| --- | --- | --- |
| the four cases by hand, against the modules before the change | this Mac, CMake 4.3.3 | `image` passed; the other three stopped at `CATChem archive not found` (the red half) |
| the same after the change | this Mac, CMake 4.3.3 | `image` and `environment` exit 0; the two failure cases stop with their messages |
| the `image` case's two link sets, modules before against after | this Mac | identical, item for item |
| `tools/ci.sh test ci`, with both changes of this section | cloud builder | 51 of 51 in 277.2 s (46 before, plus the four `build_tree_*` tests and `esmf_version_other_fails`). The configure reports `CATChem link set: vendored yaml-cpp; Kokkos OFF` and `CECE link set: its own Kokkos Kernels`; `esmf_version` prints `major.minor.revision=8.9.1 string=8.9.1 beta snapshot`; `proto_cece_met_catchem` 54.4 s, the 12-PET run 42.0 s, the realistic run 77.6 s; conservation 1.530e-6 at 2021-03-23T02:00, 6-PET against 12-PET totals 1.197e-15: the values of section 19. `esmApp` and `grid_probe` compile under gfortran, which rejects their long lines without its option, so the option still reaches it |
| `uv run pytest tools/tests --cov`, the pre-commit hooks on the two changed Python files | this Mac, natively | 310 passed (306 and the four `--fetch-only` tests), coverage 100 %; every hook passed |
| `--fetch-only` on real files without the network: `--fix-url file://$PWD/data/{resolution}/fix/` into an empty directory, then again with an unreachable URL, then from a source that does not exist | this Mac, natively | `13 downloaded, 0 already present`, exit 0, `fix/` alone under `--out`; `0 downloaded, 13 already present`, exit 0; exit 1 with the download error |
| the three superbuild cases by hand, before `superbuild/` existed | this Mac, CMake 4.3.3 | `all` and `one_model` failed at the configure; `unknown_target` failed its configure without the expected message (the red half) |
| the same after | this Mac, CMake 4.3.3, Unix Makefiles | `all` and `one_model` exit 0 without a CMake error or warning; `unknown_target` stops with its message |
| `cmake --fresh -S superbuild -B <scratch>` on the real sources, configure only | this Mac | the three targets declared (`extern/CECE -> <scratch>/cece/build`, ...), `CMAKE_BUILD_TYPE=RelWithDebInfo`; nothing built |
| `tools/ci.sh test ci`, the image built through the superbuild (both model trees wiped by the new stamp and rebuilt) | cloud builder | 51 of 54 in 279.0 s. Every test that was there before passed against the Kokkos-on CATChem: `proto_cece_met_catchem` 54.1 s and 875 MB per PET at the end (54.4 s before), the 12-PET run 41.2 s and 661 MB, the realistic run 76.0 s and 931 MB; conservation 1.530e-6, 1.513e-5 and 1.791e-3, the 6-PET against 12-PET totals 1.197e-15, all as before; CECE's cap still reports `Kokkos OpenMP threads from the ESMF VM: 1 PE(s) on this PET`, and CATChem takes the Kokkos CECE initialized. The three that failed were the `superbuild_*` tests themselves, at their first line: `standin.cmake` used `IN_LIST` without `cmake_minimum_required`, and a script has no policies set under the image's CMake 3.28.3 (CMake 4.x no longer has the old behaviour, so the Mac did not show it) |
| the three `superbuild_*` cases after adding `cmake_minimum_required` to the script | this Mac, in the existing `ufs-chem-coupling-protos:dev` image under emulation, CMake 3.28.3 | `all` and `one_model` exit 0, `unknown_target` stops with its message |
| `tools/ci.sh test 'ci\|c96' -R 'superbuild_\|c96'`: the three fixed tests and the `c96` label in one run | cloud builder | 10 of 10 in 408.8 s: the three `superbuild_*` tests; `proto_met_catchem_c96` (12 PETs) 86.9 s, `proto_cece_met_c96` 47.1 s, `proto_cece_met_c96_np24` 27.7 s, `proto_cece_met_catchem_c96` 235.8 s and 2.28 GB per PET at the end (240.4 s and 2.27 GB with the Kokkos-off CATChem, section 18); no `ERROR` line in its PET 0 log; `esmApp`: `0 catchem_yaml::, 188 YAML:: defined; shared: 1 libyaml-cpp` |
| the whole superbuild and `pytest` plus `ctest -L '^(ci\|c96)$'`, by ufs-chem-assay (`813fd43`; its `ufs-chem-coupling-protos` application, one run on a fresh root) | **Gaea C7**: Intel oneAPI 2025.3.1 (`icx`, `icpx`, `ifx`), cray-mpich 9.2.0, spack-stack 2.2.0 with ESMF 9.0.0b17, Kokkos and Kokkos Kernels 5.1.1, ArborX 2.1, yaml-cpp 0.8.0, CMake 3.31.11; build and tests on compute nodes | **Build:** the three targets in one build directory, configured and built in two `srun` steps of 8 cores, about two minutes in all. CECE reports Kokkos, yaml-cpp, ESMF (`9.0.0 beta snapshot`), mdspan and netCDF as `system` and ArborX `found via find_package`; CATChem `Using system Kokkos 5.1.1`; the prototypes `ESMF linked shared`, `CATChem link set: installed yaml-cpp 0.8.0 ...; Kokkos ON` with 12 archives, `CECE link set: installed Kokkos Kernels 5.1.1`. `ifx` compiles `esmApp` and `grid_probe` without an option for their long lines. **Source:** `--fetch-only` against the EMC server, four times, 13 files each. **Tests**, one 24-task job without a network: `pytest` 310 passed, coverage 100 %, Python 3.14.10; `ctest` 61 of 61 in 414.1 s (54 `ci`, 7 `c96`), every MPI run an `srun` step. `esmf_version` prints `major.minor.revision=9.0.0 string=9.0.0 beta snapshot`. `proto_cece_met_catchem` 36.1 s, the 12-PET run 24.6 s, the realistic run 59.4 s, `proto_cece_met_catchem_c96` 152.6 s, `proto_cece_met_c96_np24` 7.4 s. Every registered tolerance holds unchanged: the analytic conservation checks at 2e-6, the 6-PET against 12-PET totals at 1e-12, the realistic ones at their measured 1.513e-5 and 1.791e-3; the memory ceilings hold (`log_cece_met_catchem`, 28 checks). The job's peak resident memory was 5.7 GB |
| the same on `feature/one-ladder-for-config` (`d069cec`, the ladder of section 24), by ufs-chem-assay (`6dd053c`, 0.1.0-rc.17; graph run `01MAD8R0369BVE0SDVPTQ7CBSF`, 2026-12-21, a fresh root and a fresh clone; test job 269311602) | **Gaea C7**: the same stack (spack-stack 2.2.0, ESMF 9.0.0b17, Kokkos 5.1.1), `RelWithDebInfo`, `-DPROTOS_MEMORY_CEILING_HEADROOM_KB=800000`, `-fp-model=precise` | source, build and test nodes passed; the report has no issue. `pytest` 364 passed; `ctest` **96 of 96** in 484.7 s: the 79 `ci` names of the cloud run and the 17 of `c96` (4 model runs, their `stage_` and `verify_` pairs, 3 `gen_configs_*_c96`, 2 mock-data sets); `gen_configs_c48_np12` is gone. `log_cece_met` passes its 10 checks, one of which requires the driver's `run sequence line "CECE -> ATM" added before "ATM phase2"`: `NUOPC_FreeFormatAdd(line=)` inserts under ESMF 9.0.0b17 as under 8.9.1. Conservation as printed: 1.513e-05 (`anthro1/SO2`) and 1.791e-03 (`dust/sep`), the cloud run's values; the other conservation checks pass (their values are past the 1 KB ctest keeps of a passing test). Run times: `proto_met_catchem` 13.2 s (12 PETs 10.4, C96 48.0), `proto_cece_met` 5.2 s (12 PETs 4.3, C96 19.7, C96 on 24 PETs 7.8), `proto_cece_met_catchem` 51.7 s (12 PETs 49.9, realistic 66.7, C96 170.2). Memory per PET at the end: 662 MB analytic, 850 MB realistic. The job's peak resident memory was 2.3 GB. Against the row above the three-component runs are slower (36.1, 24.6, 59.4 and 152.6 s there); the two rows are three weeks of CECE and prototype commits apart and no run separates this change from the rest, while the cloud builder's before and after at `516d2e0` showed none (section 24) |
| the same on `feature/catchem-ccpp-cece` (`fe32ef4`, CATChem `fa5ed318`, ccpp-framework `b992db8`: the CCPP rungs of sections 26 to 30), by ufs-chem-assay (`6dd053c`, 0.1.0-rc.17; graph run `01MAYXDTKF6VMX92DFZ1K3KFYZ`, 2026-12-28, a fresh root and a fresh clone; build job 269350615, test job 269350616) | **Gaea C7**: the same stack (Intel oneAPI 2025.3.1, spack-stack 2.2.0, ESMF 9.0.0b17, Kokkos 5.1.1), `RelWithDebInfo`, `-DPROTOS_MEMORY_CEILING_HEADROOM_KB=800000`, `-fp-model=precise` | source, build and test nodes passed; the report has no issue. **The first Intel compile of the CCPP pieces** (CATChem's CCPP drivers, the generated caps, the host): the superbuild took 2 min 25 s, capgen ran on the environment's Python 3. `pytest` 463 passed; `ctest` **169 of 169** in 920.0 s (the 152 `ci` names of the cloud run and the 17 of `c96`); the test job 957 s of its 45 minutes, peak resident memory 4.78 GB (2.33 GB before). Run times: `proto_met_catchem_ccpp` 35.5 s, `proto_cece_met_catchem_ccpp` 16.8 s, `proto_wm_catchem_ccpp_cece_control` 68.5 s against the cap's `proto_wm_catchem_cece_control_cap` 26.9 s (cloud builder: 67.4, 28.3, 136.3, 42.4), `proto_cece_met_all` 82.3 s; the blocked failure case stops in 1.9 s. The cap's rungs are slower than in the row above: `proto_met_catchem` 31.0 s (13.2), 12 PETs 19.8 s (10.4), C96 87.6 s (47.9), `proto_cece_met_catchem` 65.7 s (51.7), C96 218.6 s (170.2); the cloud builder shows the same step at the CATChem merge (30.3 s to 46.9 s at `0eb52fe0`), so it came with the merged CATChem; section 31 attributes most of it and removes it. Totals, cap against CCPP, as far as ctest's 1 KB of a passing test goes: the analytic pair as on the cloud builder to four digits (sea salt 2.446e-07, `so2`, `no3`, `h2o2` 1.036e-05, `oh` 1.640e-04), `met_catchem`'s pair sea salt 2.800e-06, the control pair sea salt 2.800e-06, `so2` 9.100e-05 (9.094e-05 with GCC), `no3`, `oh` 1.036e-05, `h2o2` 1.028e-05; the dust lines and the summary are past the 1 KB, and the test passed at `--rtol` 3e-4. Memory per PET at the end (largest of six): the control rung through CCPP 1,297,020 KB (1,003,972 on the cloud builder; ceiling here 1,950,000), `cece_met_catchem_ccpp` 973,056 KB, `cece_met_all` 596,864 KB, realistic 809,604 KB, and `cece_met_catchem` 1,395,548 KB against 662,336 in the row above: section 20's rank-0 excess, confirmed from the run's PET logs (PET 0 1,395,548 KB, PETs 1 to 5 592,264 to 605,432 KB). Not in this run: the `ccpp` and `wm` labels (the day-long runs), the weather model. |
| the same branch with CATChem's group exchange (`94f2972`, CATChem `d2ac06e1`: sections 31 and 32), by ufs-chem-assay (`6dd053c`, 0.1.0-rc.17; graph run `01MAZ7GP3YJBCASARZR6NX01JK`, 2026-12-28, a fresh root and a fresh clone; build job 269351425, test job 269351426) | **Gaea C7**: the same stack and arguments as the row above | source, build and test nodes passed; the report has no issue. **The first Intel compile of the group exchange.** `pytest` 464 passed; `ctest` **169 of 169** in 845.6 s (920.0 s in the row above); the test job 884 s, peak resident memory 5.21 GB. Run times, this row against the row above: `proto_wm_catchem_ccpp_cece_control` **25.3 s** (68.5) against the cap's `proto_wm_catchem_cece_control_cap` 21.8 s (26.9), so 1.16 times the cap from 2.5; `proto_met_catchem_ccpp` 10.8 s (35.5) against `proto_met_catchem_removal` 10.0 s (14.5); `proto_cece_met_catchem_ccpp` 8.2 s (16.8) against `proto_cece_met_catchem_cap` 7.2 s (7.0). The cap's rungs are back near the row of 2026-12-21 with section 31's fingerprint fix: `proto_met_catchem` 16.3 s (31.0; 13.2 then), 12 PETs 12.2 s (19.8; 10.4), C96 56.3 s (87.6; 47.9), `proto_cece_met_catchem` 52.6 s (65.7; 51.7), C96 207.0 s (218.6; 170.2). Totals, cap against CCPP, as far as ctest's 1 KB goes: the row above's, digit for digit (sea salt 2.800e-06, `so2`, `no3`, `h2o2` 1.036e-05, `oh` 1.640e-04; control `so2` 9.100e-05, `no3` and `oh` 1.036e-05, `h2o2` 1.028e-05). Largest resident memory per PET at the end: the control rung through CCPP 1,085,212 KB (1,297,020) and `cece_met_catchem_ccpp` 764,232 KB (973,056), each about 210 MB less, the size of the four levels-deep copies of the tracer state a scheme call no longer makes (4 x 54 MB; a reading of the numbers, not a measurement of the copies); `cece_met_catchem` 610,620 KB, so no rank carried the 0.8 GB excess this time; realistic 802,544 KB; `cece_met_all` 590,136 KB. Slower than in the row above, one sample each and no CATChem change behind them: `proto_cece_met_all` 128.7 s (82.3; no CATChem in that run), `proto_cece_met_catchem_np12` 67.9 s (54.2), `stage_met_catchem_removal` 21.1 s (0.4; a staging step that copies files). Not attributed; the filesystem is the candidate. Not run there: the `ccpp` and `wm` labels, the weather model |

### The memory ceiling on Gaea C7: two failures in six runs, and a headroom (2026-12-01)

`log_cece_met_catchem` failed once on Gaea C7: `log_check: value 1639284 exceeds 1200000` for `memory per PET max ... phys ... (at end)` of `proto_cece_met_catchem` (C48, 6 PETs), 1.64 GB where the ceiling is 1.2 GB and the image measures 875 MB. It is the only failure of the run (370 of 371); `log_cece_met_catchem_realistic`, whose run has the same ceiling, passed in the same job on the same node.

| Run | Commit | `log_cece_met_catchem` | `proto_cece_met_catchem` |
| --- | --- | --- | --- |
| 2026-11-30, the application alone | `813fd43` | passed | 36.1 s |
| 2026-11-30, the daily run | `036db09` | passed | 36.0 s |
| 2026-12-01, a fresh root after the merge | `08eb315` | failed, 1.64 GB | 35.7 s |

The three commits have the same tree apart from this runbook (`git diff 036db09 08eb315` is empty), the submodule pins are the same, the run times agree to a second, and Slurm's peak for the whole job is the same 5.67 GB each time. So the code did not change; the number did. The number is `ESMF_VMGetMemInfo`'s current resident memory, the largest over the PETs, read once at the end of the run (`protos/met_catchem/esmApp.F90`).

**What the failed run's own logs and Slurm's accounting show** (read on Gaea C7, 2026-12-01):

| | PET 0 | PETs 1 to 5 |
| --- | --- | --- |
| after init | 374 MB resident, 648 MB virtual | 374 to 378 MB, 666 to 691 MB |
| at end | **1639 MB resident, 8.44 GB virtual** | 826 to 837 MB, 7.60 to 7.67 GB |

- **It is PET 0 alone.** At the end PET 0 holds about 0.8 GB more than the other five, in virtual memory (+789 MB) and in resident memory (+806 MB) alike. After initialization the six are the same. In the image's run PET 0 is not an outlier (870 MB resident, 1.55 GB virtual, as the others).
- **It is real memory, not the way it is measured.** Slurm's peak for that run's step is 1645 MB, and 861 and 864 MB in the two runs that passed. `ESMF_VMGetMemInfo` and Slurm agree.
- **Nothing else moved.** Every other step of the three jobs has the same peak within one percent, the realistic run (1.02 GB) and the 12-PET run (0.59 GB) on the failing job's node included.
- **The node differs:** the two passes were on `c7n1207`, the failure on `c7n1208`. Two and one runs cannot tell a node from chance.
- **Huge pages do not explain it**, which was my first guess. The nodes have transparent huge pages on (`enabled: [always]`, `defrag: [madvise]`), and that can make a sparse reservation resident; but it cannot add virtual memory, and here the virtual size grew by the same 0.8 GB. CECE's AMIO pools are also small here (two 4 MiB buffers per data file) and the same on every PET.

**Three more samples of that one run** (the same day, on the same root, the old PET logs removed before each; jobs `269257256`, `269257264`, `269257267`, all on `c7n1207`): passed, passed, failed. In the passing one whose lines were read, PET 0 is like the others at the end (836 MB resident, 7.63 GB virtual; PETs 1 to 5 825 to 839 MB). In the failing one PET 0 has 1646 MB resident and 8.44 GB virtual and PETs 1 to 5 825 to 835 MB: +814 MB resident and +795 MB virtual over the others, against +806 and +789 MB in the first failure. So:

- **Two failures in six runs on Gaea C7**, and the second on the node where it had passed three times: it does not follow the node.
- **The same allocation both times**, within one percent, and absent altogether when the run passes (PET 0's virtual size is then the others'). It is not something reserved always and touched sometimes.
- For scale, the only inputs of that order in the analytic set are the three GMI oxidant fields (12 records x 127 levels x 90 x 144: 158 MB each as doubles, 474 MB together). That is a size, not a finding about who allocates what.

So in two runs of six, rank 0 allocated about 0.8 GB that the other ranks did not and still held it at the end. The same size each time and a pass or a failure from identical inputs on the same node point at something that depends on timing. What allocates it is not known: nothing in the driver is specific to PET 0 beyond printing. The candidates are in the layers below (MPI buffering on rank 0, an ESMF or model step that gathers on the root), and they need the per-PET lines of more runs, passing ones included, to narrow down.

**A third occurrence, 2026-12-28** (`fe32ef4`, graph run `01MAYXDTKF6VMX92DFZ1K3KFYZ`, test job 269350616, a fresh root; `proto_cece_met_catchem`, which passed under the 2,000,000 KB ceiling). At the end PET 0 holds 1,395,548 KB resident and 8,233,132 KB virtual; PETs 1 to 5 hold 592,264 to 605,432 KB and 7,454,988 to 7,481,316 KB: +790 to +803 MB resident and +752 to +778 MB virtual. The run of 2026-12-21 (`d069cec`) did not show it (662,336 KB largest). Since the first two occurrences the other ranks' memory fell from about 830 MB to about 600 MB and the excess did not move, so it is not a share of what the run holds: it is one allocation of a fixed size, about 0.8 GB, still unexplained. In this job the realistic run (809,604 KB largest) and the CCPP rungs' largest values (973,056 and 1,297,020 KB) were read as maxima only, so whether a rank of theirs carried the excess is not known. The next run the same day (`94f2972`, graph run `01MAZ7GP3YJBCASARZR6NX01JK`, test job 269351426, a fresh root) did not show it: `proto_cece_met_catchem` 610,620 KB largest.

**To collect a sample** (about two minutes each; through ufs-chem-assay, on the root that has the build). ESMF appends to PET logs that are already in a run directory, and `below` reads every matching line, so the old logs must go first or the stale 1.64 GB line fails the check again whatever the new run does:

```bash
rm -f build/protos/protos/cece_met_catchem/run_C48_np6/PET*.ESMF_LogFile
```

```bash
ops/assay run --config-file config/c7.local.yaml --application ufs-chem-coupling-protos --stage test --watch --override 'applications:ufs-chem-coupling-protos:tests:filter=^(proto_cece_met_catchem|log_cece_met_catchem)$'
```

```bash
grep -h "memory of this PET" build/protos/protos/cece_met_catchem/run_C48_np6/PET*.ESMF_LogFile | grep "at end" | cut -c38-
```

The first and third run in the prototypes' checkout under the root, the second in the harness checkout. With the change above, the check's own output also carries the largest value.

**What was done about it: a headroom, set by the machine.** The ceilings registered in `protos/cece_met_catchem/CMakeLists.txt` are still the image's (1.2 GB for the two C48 runs, 1.7 GB for the weather-model set), and in the image they are what is checked. `PROTOS_MEMORY_CEILING_HEADROOM_KB` (`cmake/memory_ceiling.cmake`; a whole number of KB, 0 by default) is added to each of them at configure time, and the configure prints it (`memory ceiling headroom: <KB> KB`). Gaea C7 sets 800000, which makes the C48 ceilings 2.0 GB: above the 1.65 GB of the two failures, below the 2.35 GB per PET the check exists to catch (CECE's pools before the generator sized them). Through the superbuild the variable is one of the prototypes' own arguments:

```bash
cmake -S superbuild -B build -DPROTOS_CMAKE_ARGS=-DPROTOS_MEMORY_CEILING_HEADROOM_KB=800000
```

ufs-chem-assay's `config/gaea-c7.yaml` carries that argument. It is an allowance for something not understood, not a new measurement of what the run needs: on four of the six runs the ceiling of the image would have held on C7 too. When the 0.8 GB is explained, the headroom goes.

The headroom's tests are `memory_ceiling_default`, `memory_ceiling_headroom` and `memory_ceiling_not_a_number` (`ci`; `tests/memory_ceiling`: configures of a stand-in project without a compiler, the last one the refusal of `0.8GB`). Run on 2026-12-01 in the local `ufs-chem-coupling-protos:dev` image (CMake 3.28.3, amd64 emulated on an arm64 Mac): the top-level project configures with a headroom of 0 and of 800000, the three specs carry `below 1200000`, `1200000`, `1700000` and then `2000000`, `2000000`, `2500000`, and the three tests pass with `log_check_below_fails` and `log_check_below_reports`. With a headroom of 0 every generated spec is byte for byte what it was before the change (compared on the Mac, CMake 4.3). Not run with it in the image: the prototype runs themselves.

**First run with the headroom on Gaea C7** (2026-12-01, `93af18e`, by ufs-chem-assay `323b3b4` from a fresh root, all its applications; job `269257395` on `c7n1208`): the prototypes' configure prints `memory ceiling headroom: 800000 KB`; `pytest` 310 passed at 100 %, `ctest -L '^(ci|c96)$'` 65 of 65 in 409.4 s (58 `ci`, 7 `c96`). This was a run without the extra 0.8 GB, and the checks now say so themselves: `log_cece_met_catchem` printed `log_check: below 2000000: largest value 839160 in 6 match(es)`, `log_cece_met_catchem_realistic` `largest value 961832`. That makes two failures in seven runs of the C48 test on Gaea C7; the headroom has not yet been met by a run that needs it.

A second thing this turned up: because ESMF appends to existing PET logs (`esmApp` does not pass `logappendflag`), any rerun of the tests in a build tree that already ran them reads the old lines too. The image and a fresh root never do that; a test-stage rerun on an existing root does. Not changed here.

### Not run

- The `wm`, `probe` and `profile` labels against the Kokkos-on CATChem, in the image or on Gaea C7.
- All 54 `ci` tests in one run in the image after the script fix (they ran together on Gaea C7; in the image the 51 others passed in the run before it and nothing they use changed since).
- The analytic conservation maxima and the memory per PET on Gaea C7 as numbers: the tests that bound them passed, but ctest keeps only the first kilobyte of a passing test's output, and the PET logs stayed on the machine.
- Whether ESMF 9.0.0b17 exports a yaml-cpp of its own beside the environment's, which CECE and CATChem now both link (`nm -DC --defined-only $(dirname $ESMFMKFILE)/libesmf.so | grep -c ' YAML::'`). Nothing in the tests shows a clash.

## 21. CECE's memory per PET, one Kokkos per process, and the real-size run (CECE issue 202, 2026-12-08)

### Measuring

`CECE_LOG_LEVEL=debug` in the environment of `tools/ci.sh test <label>` turns on CECE's debug records on every rank, among them `[MEM] <label> rss=<n> KB hwm=<n> KB t=<UTC time>` at the start and end of CECE's step, around each stream variable's ingest, plan build (with three stage records inside) and record read. The driver writes the process's high-water mark beside the resident figure: `<driver>: memory peak per PET max phys <n> KB (<when>)`.

```bash
CECE_LOG_LEVEL=debug tools/ci.sh test wm
```

```bash
grep -c "\[MEM\]" build/ci-out/wm/build/protos/cece_met_catchem/run_wm_catchem_cece_control_np6/wm_stdout.txt
```

`tools/ci.sh test cece-test` builds and runs CECE's own unit tests (seven targets by default; `CECE_TEST_TARGETS` and the ctest arguments choose others) against the image's ESMF and Kokkos. `tools/ci.sh test amio-test` does the same for AMIO's unit tests in CECE's HELM checkout (`extern/CECE/extern/helm/libs/amio`; three targets by default, `AMIO_TEST_TARGETS` and the ctest arguments choose others).

### The inventories at their real grid sizes

The realistic C48 set is generated ten times coarser than the files it mirrors (`--grid-factor 10`), and what CECE holds per PET grows with the source grid, so a memory figure from the `ci` or `wm` label says nothing about the weather model. Two settings of `tests/mockdata/CMakeLists.txt` and one of `tools/ci.sh` make the real-size run:

| Setting | Default | Meaning |
| --- | --- | --- |
| `PROTOS_REALISTIC_GRID_FACTOR` | 10 | coarsening of the realistic C48 inventories; 1 writes 3600 x 1800, 4444 x 2222, 360 x 181 and 144 x 91 x 127 (2.5 GB, 80 to 90 s on the cloud builder) |
| `PROTOS_REALISTIC_HOURS` | empty (the defaults file's 24) | run length of that set in hours; the weather-model run expects 5 steps per hour |
| `PROTOS_WM_TIMEOUT` | 900 | timeout in seconds of `proto_wm_catchem_cece_control` |
| `PROTOS_TEST_CMAKE_ARGS` (environment of `tools/ci.sh test`) | empty | arguments for the prototypes' configure in the `test` stage |
| `PROTOS_TEST_ENV` (environment of `tools/ci.sh test`) | empty | `NAME=VALUE` pairs, space-separated, exported for the tests only |

```bash
CECE_LOG_LEVEL=debug PROTOS_TEST_CMAKE_ARGS="-DPROTOS_REALISTIC_GRID_FACTOR=1 -DPROTOS_REALISTIC_HOURS=1 -DPROTOS_WM_TIMEOUT=1800" tools/ci.sh test wm
```

Only the `wm` label is meant for another factor or length: the `ci` tests on the realistic set (conservation tolerances, time-slice lines, memory ceilings) are set for factor 10 and 24 hours. `log_wm_catchem_cece_control` fails at factor 1 on its memory ceiling; that failure is the measurement.

### Measured (cloud builder, 1 core, 31 GiB; weather-model set, 6 PETs, 48 x 48 blocks; MiB per PET)

| | Factor 10, before | Factor 10, shared plan | Factor 10, and 1 MiB chunk cache | Factor 10, and AMIO keeping nothing | Factor 1, before | Factor 1, shared plan | Factor 1, and 1 MiB chunk cache | Factor 1, and AMIO keeping nothing | Factor 10, and window-relative plans | Factor 1, and window-relative plans | Factor 10, and the source cut to the block | Factor 1, and the source cut to the block |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Resident at entry to CECE's first step | 500 to 503 | 499 to 506 | 502 to 505 | 500 to 506 | 500 to 505 | 500 to 503 | 500 to 504 | 500 to 504 | 500 to 505 | 502 to 506 | 501 to 505 | 502 to 505 |
| Left resident by the first step, median / max | 365 / 383 | 339 / 346 | 367 / 370 | 257 / 262 | 3715 / 3981 | 2653 / 2655 | 1538 / 1540 | 1021 / 1183 | 255 / 257 | 771 / 926 | 249 / 253 | 742 / 845 |
| Peak added by the first step, median / max | 365 / 383 | 339 / 346 | 367 / 370 | 257 / 262 | 4204 / 4559 | 3144 / 3146 | 2129 / 2130 | 1785 / 1947 | 255 / 257 | 1759 / 1880 | 249 / 253 | 742 / 845 |
| Time of the first step | 1.7 to 1.8 s | 0.6 s | 0.7 to 0.8 s | 0.7 s | 110.9 s | 20.3 to 20.7 s | 19.1 to 19.9 s | 18.1 to 18.3 s | 0.7 s | 17.0 s | 0.6 s | 10.9 s |
| Plan builds per PET | 16 | 5 | 5 | 5 | 16 | 5 | 5 | 5 | 5 | 5 | 5 | 5 |
| Six PETs together, second step / last step (GiB) | | | 5.9 / 8.3 | 5.2 / 7.6 | 26 to 27 / killed | 18.1 / 20.6 | 12.2 / 14.5 | 9.8 / 12.2 | 5.2 / 7.6 | 8.2 / 10.6 | 5.2 / 7.6 | 8.0 / 10.2 |
| Resident at the end of the run (driver line, max) | 1423 | 1390 | 1417 | 1303 | run killed at step 61 (node out of memory, twice) | 3654 | 2541 | 2175 | 1300 | 1928 | 1299 | 1855 |
| Later steps, mean / slowest | | | 0.181 s / 0.38 s | 0.197 s / 0.37 s | | 0.200 s / 0.93 s | 0.201 s / 1.27 s | 0.208 s / 1.33 s | 0.201 s / 0.40 s | 0.202 s / 1.15 s | 0.204 s / 0.38 s | 0.212 s / 1.15 s |
| `proto_wm_catchem_cece_control` | 336 s | 339 s | 332 s | 335 s | killed | 369 s | 357 s | 354 s | 336 s | 352 s | 344 s | 353 s |

At factor 1 before the changes, six PETs held 26 to 27 GiB from the second step on and the build was killed with exit code 137 near step 61, exporting nothing; a real-size run then had to be read from a verbose build log (`tools/ci.sh test wm -V`, clipped at 2 MiB) or made short with `PROTOS_REALISTIC_HOURS`.

At factor 10 the chunk-cache setting costs 27 MiB per PET (4 to 5 MiB per HTAP file; not explained), against 1.1 GiB saved at factor 1. "AMIO keeping nothing" is the prototypes' `cece_amio` block at `prefetch_depth: 0` and `staging_max_idle_bytes: 0` on top of the chunk cache: 0.5 GiB less per PET at factor 1 (the median; the highest PET is 0.35 lower) and 110 MiB less at factor 10, where a staging buffer is never smaller than its configured 4 MiB. "Window-relative plans" is the change of "A plan relative to its source window" below, on top of the others: 250 MiB less per PET at factor 1 (the median; 257 on the highest PET), nothing at factor 10, where the arrays it removes are a hundredth of the size. "The source cut to the block" is the change of "A source prepared only where the block can touch it" below, on top of the others: the first step's peak is now what the step leaves (1.0 GiB lower on the median and the highest PET at factor 1), the step is 6 s shorter, and a little less stays (29 MiB on the median PET, 81 on the highest; PET 3 keeps 20 more). `log_wm_catchem_cece_control` still fails at factor 1 after 24 hours on its ceiling (1,899,716 KB against 1,700,000; 1,974,500 before the cut, 2,227,440 before the window-relative plans, 2,601,912 before the AMIO settings); the one-hour real-size run is below it (1,489,524 KB) and passes 9 of 9.

### What stays resident after a stream's reads (factor 1)

Per stream variable, the `[MEM]` records give what its plan build and its reads added (`plan begin` to `plan end`, `read begin` to `read end`) and what its ingest left (`ingest begin` to `ingest end`). Read that way, with two measuring runs (`PROTOS_TEST_ENV`), the 2.6 GiB the streams left on PET 0 after the shared plan was:

| Share | MiB on PET 0 | What it is | How it was seen |
| --- | --- | --- | --- |
| netCDF chunk caches | about 1100 | every chunked variable of an open file has a cache of uncompressed chunks; its size is netCDF's default at open time, 67,108,864 bytes in the image, and it fills as the variable is read. CECE keeps its files open | opening with a 1 MiB cache: 2593 to 1470 left; HTAP (chunks of 4 x 600 x 1200 floats, 11.5 MiB) 5 chunks, MEGAN (1 x 900 x 1800) up to 10 |
| freed memory glibc keeps | about 600 | the allocator's arenas after the reads' buffers are freed | `MALLOC_MMAP_THRESHOLD_=131072 MALLOC_TRIM_THRESHOLD_=131072`: 2593 to 1972 left; `malloc_trim(0)` after the step gave back only 105 to 112. With the chunk-cache setting as well: 995 left, the first step leaves 1063 (median over PETs), the one-hour run ends at 1,741,640 KB and takes 37.6 s against 35.0 s |
| AMIO's look-ahead and staging records | about 450 | after every read AMIO reads the next time record of that variable into a staging buffer and holds it until it is asked for or the file is closed; `driver.amio_prefetch_depth` could not be below 1 (it can now, see "What AMIO keeps between reads"). One window-sized record per variable, and one free buffer per file | the ten CEDS variables (contiguous, so no chunk cache) leave 12.3 MiB each on PET 0 and 7.5 on PET 2: 902 and 548 rows of 3600 floats |
| the three plan builds | about 460 | 159 to 224 for the first 3600 x 1800 plan, 176 to 193 for the 9 km FENGSHA plan, 115 to 127 for the 2022 FENGSHA plan (PETs 0 and 2) | the rise between a stream's `plan begin` and `plan end` records |

The whole-record read buffers (window-sized since "A plan relative to its source window") are not in the list: the two 49 MiB records of a time-interpolated stream are returned when its ingest ends (98.8 MiB every time). They are a short-lived rise, below the plan builds' peak.

`build/ci-out/<label>/inventory-storage.txt` (written by the `test` stage) lists how each inventory of the weather-model set is stored: the mock CEDS files are contiguous, HTAP is in chunks of 4 x 600 x 1200 with deflate 1, MEGAN 1 x 900 x 1800. The real files' chunking was not checked.

### The netCDF chunk cache input files are opened with (CECE)

`driver.netcdf_chunk_cache_bytes` (default 1048576; `0` turns the cache off; `-1` keeps netCDF's default). The driver sets netCDF's process-wide default chunk cache to this size while it opens an input file and puts the previous value back (`io::NetcdfDefaultChunkCache`, `cece_netcdf_chunk_cache.hpp`); netCDF takes a file's caches from that default at open time. The driver reads a record's window in one call, so it gains little from a cache.

`test_netcdf_chunk_cache` (5 cases) holds the scope and the setting's parse. Seen red on the builder with the scope doing nothing (3 of 5: the default stays 67,108,864 and a file opened inside the scope gets it), then green with CECE's stream-configuration, handle-key and open-once tests (56 of 56). Results: the tracer totals of the factor-10 and the factor-1 weather-model runs are the same line for line before and after (336 lines on each of two PETs); later steps take 0.20 s on average before and after, and the slowest one 1.3 s against 0.9 s.

The prototypes' configurations do not name the key; they take the default.

### What AMIO keeps between reads (HELM and CECE)

Two settings of AMIO's manifest, added in CECE's HELM checkout (`extern/CECE/extern/helm`, branch `feature/cece-wm-nuopc`, `libs/amio`), and the two CECE keys that write them:

| CECE key (`driver.`) | AMIO manifest key | CECE default | Meaning |
| --- | --- | --- | --- |
| `amio_prefetch_depth` | `prefetch.depth` | 2 | records read ahead per variable. `0` is new (the range was [1, 1024]): no look-ahead, a record is read when it is asked for and nothing is fetched after it |
| `amio_staging_max_idle_bytes` (new) | `staging_pool.max_idle_bytes` (new) | -1: the key is not written and AMIO keeps everything, as before | the most storage a pool keeps in buffers nobody holds. When a buffer is released, free buffers give their storage back, largest first, until what is idle is at most this; `0` keeps nothing. A held buffer is never touched |

A pool belongs to one open file, and CECE keeps its files open, so with the old behaviour every file held a staging buffer per variable for the whole run: the look-ahead record, and the buffer of the record before it on the free list. The prototypes turn both off: `cece_amio.prefetch_depth: 0` and `cece_amio.staging_max_idle_bytes: 0` in `tools/defaults/gen_configs.yaml` and `gen_configs_realistic.yaml`, written to `cece.yaml` as `driver.amio_prefetch_depth` and `driver.amio_staging_max_idle_bytes`; `configs/wm/catchem_cece_control/cece.yaml` is regenerated (those two lines only). CECE's own defaults are unchanged, so a configuration that names neither key behaves as before. `extern/CATChem/tests/Configs/CECE/cece.yaml` carries the same two lines since CATChem `1c2c6e6f` and is the same bytes as the checked-in set's file again; a CECE without this change refuses a depth of 0.

Tests, in the order they were run on the builder:

| Run | Result |
| --- | --- |
| `tools/ci.sh test amio-test`, tests written, AMIO unchanged (red) | 0 of 3: `unit.staging_pool` fails on the idle bound, `unit.config_loader` and `unit.read_prefetch` abort on a depth of 0 |
| `AMIO_TEST_TARGETS` with the four other read tests added (green) | 7 of 7: `unit.read_prefetch`, `staging_pool`, `config_loader`, `read_bbox_validation`, `read_capacity_guard`, `read_close_guard`, `read_release_view` |
| `AMIO_TEST_TARGETS=all` | 73 of 86. The 13 are not this change: 11 `integration.mpi_netcdf_*` (`nc_create_par` on the image's netCDF, which has no parallel I/O), `amio_discovery_find_package_resolves_without_rust_cargo_go`, and `unit.evolution_contract`, which fails the same way on the unmodified HELM tree (run from a `git archive` of its `HEAD`). AMIO's property tests (`tests/pbt`) were edited for the new range and were not built |
| `tools/ci.sh test cece-test`, `test_amio_read_memory_settings` written against stubs (red) | 1 of 7; five cases fail on the settings and the manifest, the file-read case on the test's own registration (no MPI), fixed before the next run |
| `cece-test` with the stream-configuration, handle-key, stream-key, no-reparse, open-once and driver-configuration suites (green) | 125 of 125 |
| real size, 1 hour | 8 of 9; first step leaves 1023 / 1185 MiB (median / max), 18.1 s; the ten CEDS variables leave 0.0 MiB each (12.3 on PET 0 and 7.5 on PET 2 before); the streams leave 926 MiB on PET 0 (1470 before) and 1116 on PET 2 (1324) |
| real size, 24 hours | 8 of 9: 120 steps in 354 s, clean exit; `log_wm_catchem_cece_control` on its ceiling (2,227,440 KB against 1,700,000); six PETs hold 9.8 GiB at step 2 and 12.2 at step 120 |
| `tools/ci.sh test wm` (factor 10, 24 hours) | 9 of 9; 335 s; end of run 1,333,880 KB, peak 1,484,544 KB (1,451,424 and 1,602,088 before) |
| `tools/ci.sh test ci` | 58 of 58 in 322 s |
| `tools/ci.sh test cece-test` with the stage's new defaults | 39 of 39 |

Results are unchanged: at factor 10 and at factor 1 the six PET logs of the 24-hour runs are those of the runs before the change line for line, apart from the eight memory lines per PET (the `MET: tracer` lines among them, 336 on each of PET 0 and PET 3). AMIO's 13 `staging pool grew past configured buffer_count=2` lines per run are gone.

What it costs: a record that the look-ahead had fetched on a worker thread is now read in the calling thread when it is asked for. On the builder's one core that is 0.007 s on the mean later step at factor 1 (0.208 s against 0.201) and 0.016 s at factor 10; the whole run is within 1 %. A host with idle cores per PET and a slow file system would lose more, and was not measured.

After the change the two PETs that were lowest (2 and 5) are the highest by about 160 MiB (1148 and 1183 against 1017 to 1022); before, they were about 160 lower. Not explained.

### A plan relative to its source window (CECE)

The weights of a host block reference a small rectangle of the source grid, but the matrix was numbered over the whole grid. Two things on every rank then had the whole grid's size: the record buffer of each read (49 MiB of doubles for a 3600 x 1800 record, zero-filled and filled again for every record), and two arrays inside every plan with one entry per source cell, the source fractions and areas AXIS returns with the weights (99 MiB for a 3600 x 1800 plan, 158 MiB for the 4444 x 2222 one). The second is most of the "three plan builds" row of the table above, and was not seen when the read buffers were measured as a short-lived rise.

`make_plan_window_relative` (`cece_regridder_utils.hpp`), called by `build_regrid_plan`, takes the rows and columns the weights use, renumbers the weights over that window and cuts the two arrays to it. The plan then applies to a record of the window alone (`apply_regrid_plan_to_record`), the read asks AMIO for the window in rows and columns (`plan_read_window`; it was rows only), and the values read become the plan's record without a second buffer (`fill_plan_record`). The renumbering keeps the order of the weights, so the mapped field is the same number for number. `apply_regrid_plan` still takes a record of the whole grid, for tests and benchmarks.

| Kept as before | Why |
| --- | --- |
| a block that straddles the source grid's seam uses every column | the column window is one interval that does not wrap; a wrapped window needs two reads per record |
| a plan with a linear reconstruction (second-order conservative) stays numbered over the whole grid, with a row window for its reads | the reconstruction computes a gradient in every source cell from neighbours indexed over the whole grid. `build_regrid_plan` refuses second order for a rectilinear inventory, so no stream of the weather-model set is such a plan |

Windows of the weather-model set at factor 1, from the `read end` records (`window_rows=`, the new `window_cols=`, `buffer_elements=`):

| PET | 3600 x 1800 streams | 9 km FENGSHA (4444 x 2222) | Record buffer of a 3600 x 1800 read |
| --- | --- | --- | --- |
| 0, 1, 4 (tiles on the equator, off the seam) | 902 x 902 | 1092 x 1093 | 6.2 MiB (49.4 before) |
| 3 (the tile on the seam) | 902 x 3600 | 1092 x 4420 | 24.8 MiB |
| 2, 5 (polar tiles) | 548 x 3600 | 649 or 650 x 4443 | 15.1 MiB |

Runs, in the order they were made on the builder:

| Run | Result |
| --- | --- |
| `tools/ci.sh test cece-test`, `test_window_relative_plan` against stubs (red) | 0 of 8: seven cases on the missing implementation; the eighth built a second-order plan from the file, which `build_regrid_plan` refuses for a rectilinear inventory, and was replaced by a hand-built plan that was not seen red |
| `cece-test` with CECE's plan, regrid, endpoint, band and geometry suites (green; 20 targets) | 111 of 111 |
| real size, 1 hour | 9 of 9 (the first real-size run under the ceiling: 1,562,824 KB); first step leaves 770 / 926 MiB (median / max) in 17.0 s; streams leave 623 MiB on PET 0 (926 before), 836 on PET 2 (1116), 754 on PET 3 (950); the 9 km FENGSHA plan build leaves 38 MiB on PET 0 (185 before) |
| real size, 24 hours | 8 of 9: 120 steps in 352 s, clean exit; `log_wm_catchem_cece_control` on its ceiling (1,974,500 KB against 1,700,000); six PETs hold 8.2 GiB at step 2 and 10.6 at step 120 |
| `tools/ci.sh test wm` (factor 10, 24 hours) | 9 of 9; 336 s; end of run 1,331,504 KB, peak 1,482,168 KB |
| `tools/ci.sh test ci` | 58 of 58 in 333 s |
| `tools/ci.sh test cece-test` with the stage's new defaults | 47 of 47 |

Results are unchanged: the six PET logs of the three weather-model runs are those of the runs before the change line for line, apart from the eight memory lines per PET (336 `MET: tracer` lines on every PET of the 24-hour runs). The first step is 1.3 s shorter at real size (no 49 MiB buffer to clear and fill per record); later steps are as before.

The peak of the first step is 26 MiB lower on the median PET and 67 on the highest. It was still the plan builds, the mesh of the whole source grid, which the next section removes.

### A source prepared only where the block can touch it (CECE)

To generate a block's weights, every rank prepared the whole source grid: for a conservative plan a mesh of all its cells (6.48 million at 0.1 degree; 400 MiB held while AXIS built its search tree and clipped, about 1 GiB at the peak), for a nearest-neighbor plan a sample for each of its centers (9.9 million for the 9 km FENGSHA file, 0.7 GiB at the peak). The weights then used an eighth of it.

For a rectilinear source the cells follow from two axes, so any part can be made without the rest. `cece_source_window.hpp` describes such a source by its axes (`rectilinear_source`), finds the rows and columns a destination can touch (`source_box_for_cells` from the destination cells' corners, `source_box_for_points` from its centers; two more rows and columns on each side), and builds the mesh of those cells alone (`build_source_box_mesh`). `build_regrid_plan` generates the weights from that part and renumbers them straight to the window they use; the mesh of the whole grid is no longer made first (`prepare_grid_geometry` is called only when something needs it).

| What | How |
| --- | --- |
| the cells are the whole grid's | the corner lattice comes from AXIS's own corner synthesis, run on two thin grids (every column with three rows, three columns with every row), and the areas from the same expression AXIS uses; `TheCellsAreThoseOfTheWholeGridsMesh` compares corners and areas bit for bit over seven layouts |
| a block on the source's seam | two runs of columns (PET 3 builds 819,930 cells, as its neighbours do); its record for reads is still one interval of the whole width |
| a block over a pole, or reaching a polar row of the source | every column of its rows (PETs 2 and 5: 550 x 3600 of 1800 x 3600) |
| a box that was too small | the weights may not use the box's outer ring (`source_box_ring_is_unused`); if they do, or nothing overlaps, the plan is generated from the whole grid and an info record says so. No plan of the weather-model set fell back |

Prepared whole, as before, with `cut=0` in the `plan stage=source_mesh` or `source_samples` debug record:

| Source or plan | Why |
| --- | --- |
| curvilinear centers, a gridspec file, a mask, bounds in the file (CF `bounds`) | not described by two axes of centers; a file with bounds also builds its whole mesh when it is loaded, which this does not change |
| bilinear, bicubic, second-order conservative | their stencils are located on the whole structured source |
| a conservative plan onto a host block that is itself a latitude-longitude lattice | AXIS then overlaps the two lattices as rectangles in place of clipping cell against cell, and a part of the source that is not one lattice would send it to the clipper, with other weights (up to 0.65 % apart in the first green attempt). A cubed-sphere block is general quadrilaterals and is cut; a destination of constant-latitude strips is overlaid cell by cell and is cut |

What a rank builds for one plan at factor 1 (`plan stage=source_mesh cells=<built> of <grid>`, `source_samples` for nearest neighbor), and the rise of resident memory above the plan's start at its peak (median / max over PETs):

| Plan | PETs 0, 1, 3, 4 | PETs 2, 5 (polar) | Peak rise before | Peak rise now | Time before / now (max) |
| --- | --- | --- | --- | --- | --- |
| first 3600 x 1800 conservative plan | 819,930 of 6,480,000 | 1,980,000 | 975 / 1064 MiB | 198 / 537 MiB | 8.1 s / 4.8 s |
| 9 km FENGSHA, nearest neighbor (4444 x 2222) | 264,136 of 9,874,568 | 2,691,864 or 2,687,748 | 716 / 747 MiB | 50 / 120 MiB | 2.5 s / 0.6 s |
| 2022 FENGSHA, nearest neighbor (3600 x 1800) | 213,600 of 6,480,000 | 1,822,670 | below the earlier peak | 4 / 65 MiB | 1.6 s / 0.4 s |
| 360 x 181 and 144 x 91 conservative plans | 9,025 of 65,160; 2,091 or 2,050 of 13,104 | 20,880; 4,320 | | | |

The `plan stage=window` record also carries a fingerprint of the weights (`nnz=`, `cell_sum=`, the sum of the source cells they reference numbered over the whole grid, and `weight_sum=`), for comparing two builds of a plan.

Runs, in the order they were made on the builder:

| Run | Result |
| --- | --- |
| `cece-test`, `test_source_window_mesh` against stubs (red) | 0 of 10 (the cases as first written; the comparison blocks were changed and two cases added after the first green attempt, and those versions were not seen red) |
| the same with the implementation, first attempt | 7 of 10: the nearest-neighbor plans equal the whole grid's weight for weight; the conservative plans did not, because the test's blocks were latitude-longitude lattices (see the table above and the two AXIS notes below). The blocks became general quadrilaterals and the cut was withheld from lattice destinations |
| `test_source_window_mesh` (green) | 12 of 12 (two cases added) |
| `cece-test` with every CECE target that touches plans or geometry (29 targets) | 165 of 165 |
| real size, 1 hour | 9 of 9; the first step adds 744 / 844 MiB at its peak (1760 / 1880 before) and takes 10.9 s (17.0); the run ends at 1,489,524 KB (1,562,824) with a peak of 1,640,188 KB (2,438,508) |
| real size, 24 hours | 8 of 9: 120 steps in 353 s, clean exit; `log_wm_catchem_cece_control` on its ceiling (1,899,716 KB against 1,700,000); peak 2,050,380 KB (2,440,016); six PETs hold 8.0 GiB at step 2 and 10.2 at step 120 |
| `tools/ci.sh test wm` (factor 10, 24 hours) | 9 of 9; 344 s; end of run 1,330,264 KB, peak 1,480,928 KB |
| `tools/ci.sh test ci` | 58 of 58 in 342 s |
| `tools/ci.sh test cece-test` with the stage's new defaults | 59 of 59 |

Results: the six PET logs of the three weather-model runs are those of the runs before the change line for line, apart from the eight memory lines per PET (336 `MET: tracer` lines on every PET of the 24-hour runs). In the unit test the conservative and nearest-neighbor plans generated from the block's part equal those from the whole grid weight for weight (largest difference 0) for blocks away from everything, on the seam, next to a pole and over it, on sources from 0 or 180 W and with rows on the poles.

One difference was measured. At real size the 3600 x 1800 conservative plan has 845,620 weights on PETs 0, 1, 3 and 4 where it had 847,520; every other plan has the count it had. Those tiles have edges on meridians and the equator, where the 0.1-degree grid has cell edges; a block cell and a source cell that only share an edge overlap in no area, and whether AXIS's clipper returns nothing or a weight of rounding size for the pair depends on the last bit of the corners' sines and cosines, which AXIS takes from a table for a whole even lattice and computes for any other mesh. `EdgesOnSourceCellEdgesDifferOnlyByOverlapsOfNoArea` reproduces it on a regional 0.1-degree source (23,906 weights in both plans, 3 only in one, the largest 2.7e-15) and holds every such weight below 1e-12; the sum of a tile's weights is 2304 to 1e-10 at real size.

Later steps were 0.212 s on average at real size against 0.202 before (0.200 to 0.208 over the earlier real-size runs), 0.221 against 0.208 in the one-hour runs; `proto_wm_catchem_cece_control` took 353 s against 352, the first step's 6 s included. Not explained; the plans and the reads are the same. One guess, not checked: with the peak gone the allocator holds no pool of touched pages from the first step, and each step's buffers are faulted in afresh.

Two things in AXIS (HELM `448a3e8`) came out of the comparison, and were then pinned down by an AXIS-only probe run later the same day (`axis-lattice-probe.cpp` beside the task document, with its output). Neither is changed here, and neither affects the weather-model set (cubed-sphere blocks, sources stored south to north). Issue texts for both are in the task document's folder (`issue-1-axis-lattice-detectors-ignore-node-order.md`, `issue-2-axis-lattice-weights-depend-on-node-sharing.md`):

| What | Where it shows |
| --- | --- |
| a whole even lattice whose rows go from north to south is read from south to north by the regular-grid shortcuts (`detect_regular_grid` accepts the connectivity without looking at the direction of the rows; the node table of sines and cosines and the rectangle overlap then take row `j` at `lat_min + j * delta`) | a conservative plan from the whole grid of such a source onto general quadrilaterals has no weights at all away from the equator (`ThePlanPutsTheSourcesLatitudesWhereTheyBelong` prints it: no weights against 400 for a block at 20 to 35 N, 97 against 404 on the equator, the source's latitudes mapped 6 to 87 degrees off). The plan from the block's part is right (0.0003 to 0.35 degrees off), because its mesh is not a lattice. A plan still generated from the whole grid (a lattice destination, a fallback) has the defect, and onto a lattice destination its rows are mirrored, also when the source's rows are unevenly spaced (the probe: 55 degrees off, every weight sum 1). Whether a source with bounds in its file is affected depends on the mesh CECE builds for it and was not checked. The same missing check lets a lattice destination across the 0/360 seam through with its longitudes inside [0, 360), which is how CECE passes it (`normalize_lons`): AXIS reads its columns in sorted order, each takes the source cells of another, and one takes 343 source columns (5808 weights for 384). The mock inventories are all written south to north (`tools/realistic_defaults.py` takes the lower of a file's first and last latitude), so the set never had such a source |
| two lattices are overlapped as rectangles between parallels, any other pair is clipped with great-circle edges, whatever the meshes' metadata says | the same destination cells given with shared nodes and with nodes of their own get weights up to 3.6 % apart (the probe; 0.65 % in the first green attempt), with the same source cells and the same sums. A convention, not a wrong result; it is why a lattice host block is not cut. Not reached by a cubed-sphere block |

Corrected 2026-12-09: this table first said that AXIS's rectangle overlap does not join the two ends of a source that goes once around. The probe shows it does (a lattice across the seam with continuous longitudes, below 0 or above 360, gets the right 384 weights); what the first attempt's seam block showed (no weight from source columns 0 and 1) is the wrapped-longitude case of the first row. The "336 weights against 356" quoted with it belonged to another block, next to the pole, and is not explained.

### One plan for streams on the same source grid (CECE)

CECE cached a regrid plan per stream file. The nine HTAP files, CEDS, QFED and MEGAN carry one 3600 x 1800 grid, so every PET built the same plan twelve times: eight seconds and about a gibibyte of working memory each. `build_regrid_plan` now takes a second cache (`io::SharedRegridPlans`) keyed by what a plan is computed from, without the file's name: the fingerprint and dimensions of the loaded source coordinates, the source geometry settings, the canonical method, the destination band, and the destination's centers, corners, gridspec and settings. It is consulted right after the source coordinates are read, before any mesh or weight is built; on a hit the plan is a copy of the published one, and the copy refers to the same weight arrays. The driver publishes a plan to that cache after every rank has accepted it. A `plan end` record carries `shared=1` for a reused plan.

`test_shared_regrid_plan` (7 cases) holds the contract. Seen red on the builder with the reuse disabled (26 of 27, the failure `SecondFileOnTheSameGridReusesThePublishedPlan`), then green with CECE's existing plan, endpoint and regridding tests (55 of 55). The tracer totals of the factor-10 weather-model run are the same line for line before and after (336 lines on each of two PETs).

### One Kokkos per process

From 2026-11-30 (the image built through the superbuild, `08eb315`) to 2026-12-08 every prototype run aborted at process exit, after its summary line: `malloc_consolidate(): unaligned fastbin chunk detected` or `corrupted size vs. prev_size in fastbins`, SIGABRT, `mpiexec exit status 134`.

| Symptom | Cause | Fix |
| --- | --- | --- |
| every rank aborts in a static destructor of `libesmf.so` after `completed 120 steps`; `exit_wm_catchem_cece_control` and `stdout_wm_catchem_cece_control` red, the `ci` runs green | `esmApp` held Kokkos twice. `/opt/kokkos` was static only; CECE's shared libraries each embedded what they use of it, and since CATChem is built with Kokkos on, its link set pulled a second copy into the executable. Nine Kokkos globals (among them `Kokkos::Impl::OpenMPInternal::all_instances`) were defined in both `esmApp` and `libcece_core.so`, both copies registered a destructor for the same object, and its buffer was freed twice. The corrupted fastbin is found by the next consolidating `free`, which happens to be in ESMF. The mechanism of section 16's "ESMF twice", with Kokkos in ESMF's place | the image's Kokkos is built with `-DBUILD_SHARED_LIBS=ON` (`Dockerfile`, stage `kokkos`), so every consumer links `libkokkoscore.so`; the `cece`, `catchem` and `cece-test` stamps hash `KokkosTargets*.cmake`, which changes with the library kind, so the cached trees were rebuilt once; `/opt/kokkos/lib` is in the loader cache as a backstop |
| the `ci` runs did not show it for a week | a test with a `PASS_REGULAR_EXPRESSION` is not judged on its exit status, and only the `wm` label has an exit check | the prototype runs fail on `Program received signal` or `exited on signal` (`PROTOS_EXIT_SIGNAL_REGEX`, top-level `CMakeLists.txt`); the `test` stage writes `/out/kokkos-once.txt`, the objects that define that global (one line: `/opt/kokkos/lib/libkokkoscore.so`) |

A module environment with a static Kokkos (not checked on Gaea C7 or Ursa) has the same duplication as long as CECE is linked shared there.

## 22. Daily series by date token (ufs-community/CECE#205, 2026-12-10)

CECE on `feature/test-date-tokens` (`600743d`: the pull request's head `b386894` with `feature/multi-tile-host-decomp` at `a5cc019`, which carries upstream `develop` at `17a6485`) expands `%y4 %m2 %d2 %h2 %n2` in a stream's `file` from the simulation time. The prototypes now give CECE the daily files the way the weather model's run directory holds them: by pattern under the `ExtData` link, with no window file.

### What changed

| Change | Why |
| --- | --- |
| `tools/cece_yaml.py`: a daily category's `file` is the manifest's pattern as it stands; `stream_file` lost its `windows` argument | CECE opens the file of the simulation date and, when a step needs it, the neighbouring day's (at most two open per stream) |
| `tools/cece_yaml.py` `stream_timing`: a daily series gets `taxmode: limit` only when the clock has a day of files on each side of the run, `extend` otherwise | each daily file holds one record; a step before the first knot needs the previous day's file, and without it `extend` holds the record, as CATChem does. `limit` refuses the step (`no file for ..., and taxmode 'limit' rejects times outside ...`) only from the pull request's commit `21d469f` on: at `b386894`, the commit tested here, `find_bracket_impl` returns a one-record file's record whatever the `taxmode`, so `limit` was not run and would not have failed |
| `tools/manifest.py`: `clock.daily_padding_days` is replaced by `daily_days_before` and `daily_days_after`; the realistic defaults have 0 and 1 | Ursa's `ExtData` for `catchem_control` holds CEDS, QFED and MEGAN for 22, 23 and 24 March 2021 and nothing for the 21st (`ls` in the test's run directory, 2026-12-10). The mock set writes the same three days per template |
| `tools/gen_configs.py`: `write_windows` and `window_names` are gone; `require_daily_files` stops with the file's name when a daily file of the run is missing (exit 2) | the generator writes no data any more; a missing file would otherwise show only in the run |
| `tools/stage_wm_run.py`: `--streams` is gone, `ExtData` is the only link | the weather model's `control_run.IN` links `ExtData` and has no `streams` directory, which is where the runs on Ursa stopped (`streams/CEDS.2019.emis.nc`) |
| `tools/stream_window.py` and its test are removed | nothing joins daily files any more |
| `configs/wm/catchem_cece_control/cece.yaml`: the five daily streams name `ExtData/CEDS/v2019/%y4/CEDS.2019.emis.%y4%m2%d2.nc` (`anthro1`, `anthro2`, `ship`), `ExtData/QFED/%y4/%m2/qfed2.emis_so2.006.%y4%m2%d2.nc4` (`fire`) and `ExtData/MEGAN_OFFLINE_BVOC/v2019-10/%y4/MEGAN.OFFLINE.BIOVOC.%y4.emis.%y4%m2%d2.nc` (`bio`), with `taxmode: extend`; nothing else in the set changed | regenerated with the command of `update_wm_configs_catchem_cece_control`; the same file is copied to `extern/CATChem/tests/Configs/CECE/cece.yaml`, which the weather model's test copies into its run directory |

### What CECE does with the files (realistic run, `cece_stdout.txt`; a line is logged when a stream's bracket changes)

| Stream | 22 March 06:00 | from 12:12 | 23 March 00:00 |
| --- | --- | --- | --- |
| `anthro1`, `anthro2`, `ship` (CEDS, held) | `Reading time slice 1 from '.../CEDS.2019.emis.20210322.nc'` | unchanged | `Reading time slice 1 from '.../CEDS.2019.emis.20210323.nc'` |
| `fire` (QFED, linear) | `Reading time slice 1 from '.../qfed2.emis_so2.006.20210322.nc4'` (held: no earlier file) | `Interpolating time slices 1 & 1 (w=0.008333) from '...20210322.nc4' and '...20210323.nc4'` | no new line: the same pair |
| `bio` (MEGAN, linear) | `Reading time slice 1 from '.../MEGAN.OFFLINE.BIOVOC.2021.emis.20210322.nc'` (held) | `Interpolating time slices 1 & 1 (w=0.008333)` from the 22 and 23 March files | no new line: the same pair |

One WARNING per daily stream, five in all, at the first step: `stream 'fire': no file for 2021-03-21T00:00 after expanding '.../qfed2.emis_so2.006.%y4%m2%d2.nc4' (looked for '.../qfed2.emis_so2.006.20210321.nc4'); using '.../qfed2.emis_so2.006.20210322.nc4' alone with taxmode 'extend'.` Against the window files the difference is the first six hours of the linear series: the window blended the 21 and 22 March records at 06Z (w=0.75), the tokens hold the 22 March record until 12Z, because the 21 March file is not there. The held CEDS values are the same at every step. The pull request also dropped the record count from these log lines (`2/4` is now `2`), which `timing_cece_met_catchem_realistic` follows.

### Tests

`tools/tests`: the window tests are replaced by `test_realistic_config_names_date_token_patterns_and_skips_point_tables`, `test_realistic_set_generates_with_date_token_patterns`, `test_the_mock_daily_files_are_the_days_ursa_holds`, `test_daily_days_can_differ_by_side` and the `extend`/`limit` cases of `test_timing_rules_on_the_realistic_manifest`; `test_a_missing_daily_file_is_a_usage_error` stays. They were seen red before the tools changed (23 failures). `timing_cece_met_catchem_realistic` requires the lines of the table above and the two WARNINGs of the linear series, and forbids a missing file for 22 to 24 March and any read under `gen/C48_realistic/streams/`.

### Measured (2026-12-10, cloud builder)

| Quantity | Value |
| --- | --- |
| `uv run pytest tools/tests --cov` (this Mac) | 305 passed, coverage 100 % |
| `tools/ci.sh test ci` | 58 of 58 in 329 s; `proto_cece_met_catchem_realistic` 75.8 s for 120 steps |
| conservation, `anthro1/SO2` level 1 at 2021-03-23T00:00 | relative error 1.513e-5, the value the window file gave (the 23 March record, now read from its own file) |
| `tools/ci.sh test wm` | 9 of 9 in 344 s; `proto_wm_catchem_cece_control` 335.6 s, `completed 120 steps to 2021-03-23T06:00:00`, exit status 0; the staged `cece.yaml` is the checked-in one byte for byte and its `wm_stdout.txt` has the same slice lines and the same five WARNINGs as the realistic run |

### Not run

The mock daily files carry `hours since <day> 00:00:00` and a `standard` calendar for all three series. The real ones differ: CEDS and MEGAN have `hours since <day> 00:00:00 GMT` with `gregorian`, QFED has `minutes since <day> 12:00:00` as `int32` with no calendar. CECE's reader takes each of these by its source (`cece_calendar.cpp`: the `GMT` suffix and minutes; `cece_time_indexing.cpp` `read_time_axis`: integer values), but CECE has not read the real files; the run on Ursa is the first. CECE under oneAPI and the weather model itself were not run here.

## 23. Fire's diurnal cycle on the import path (2026-12-15)

`catchem_control` with CECE (`feature/cece-nuopc`) was compared on Ursa with a baseline from ufs-weather-model develop and CATChem develop (`af0232e`, no CECE). BC and OC differed by up to twice the baseline's largest value: higher over the Americas and Africa, lower over India, mainland Southeast Asia and northern Australia. The generated `CATChem_new_config.yml` had dropped two keys of the production `fire` block, `diurnal_bb: true` and `use_oc_fbb: true`, so fire emissions went in at their daily mean around the clock. At the 06 UTC start, the production diurnal factor is 0.03 over the Americas and West Africa (night) and 3.9 to 4.7 over India and Southeast Asia (midday), which matches the sign of every regional difference. CATChem reads both keys per category on either source, after the import, so CECE needs no change: it delivers the daily mean, as the file path reads it.

### What changed

| Change | Why |
| --- | --- |
| `tools/gen_defaults.py` `CategoryDefaults`: `diurnal_bb` and `use_oc_fbb`, default false | the generator had no field for them, so they could not be written |
| `tools/catchem_yaml.py` `ExtemisCategory` and `extemis_block`: both keys, written only when on (absent is the reader's false) | the other categories, and the analytic set, stay byte for byte as they were |
| `tools/defaults/gen_configs_realistic.yaml`: `fire` sets both | as the production config does |
| `configs/wm/catchem_cece_control/CATChem_new_config.yml`, and its copy `extern/CATChem/tests/Configs/CECE/CATChem_new_config.yml`: two lines in `fire` | regenerated with the command of `update_wm_configs_catchem_cece_control` |
| `tools/tests/test_wm_configs.py`: every key of a production `extemis` category is in the generated block with the same value, except the file path's own keys, the diagnostics and the point table's stack variables, or equals the reader's default (`topfraction: -1.0`) | a dropped key changes the science silently; this found exactly the two keys and nothing else |
| `tools/tests/test_gen_defaults.py`: the digest pin of the analytic defaults | the model has two more fields; the file is unchanged |

### Not run

The weather-model test with the regenerated config. It needs the CATChem change committed, the weather model's CATChem pin moved, and `catchem_control` rerun on Ursa against the same baseline.

## 24. The ladder: one generator layout, one table of rungs (issue #21, 2026-12-21)

Until this task the five configurations a prototype can run were made five ways: two CMake templates and two hand-written science configs (tasks 3 and 4), the generator's absolute layout (tasks 6 and 7c), and the generator's run-directory layout staged by `tools/stage_wm_run.py` (the checked-in weather-model set). They are now five rows of one file, `tools/defaults/ladder.yaml`, generated by one layout and run from a staged directory, all of them. Nothing under `extern/` changed, and `configs/wm/catchem_cece_control/` is byte for byte what it was.

### The rungs

| Rung (`--rung`) | Components | Data | Processes and pathway | Adds over the rung below | Tests (`ci` unless noted) | Run time (C48, 6 PETs, 120 steps) | Memory per PET at end | Generate, then stage |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `met_catchem` | `ATM CHM` | analytic meteorology; no inventory | `seasalt` nuopc, `extemis` off | the driver, MET and CATChem's cap on the mosaic grid, CATChem's diagnostics | `gen_configs_met_catchem_c48`, `stage_`/`proto_`/`verify_met_catchem`, `_np12`, `_bad_petcount`; `_local` (`local`), `_c96` (`c96`) | 30.3 s (12 PETs: 18.5 s) | 297 MB (12 PETs: 200 MB) | `gen_configs --rung met_catchem --manifest data/C48/manifest.yaml --out build/gen/met_catchem_C48`; `stage_wm_run --rung met_catchem --set build/gen/met_catchem_C48 --out build/protos/met_catchem/run_C48_np6 --manifest data/C48/manifest.yaml --pets 6` |
| `cece_met` | `ATM CECE` | `anthro/NO` of the analytic inventories, one level | none (no CATChem) | CECE on the host's tile grid; one export, hosted by MET; conservation at the 24 hourly stamps | `gen_configs_cece_met_c48`, `cece_config_valid`, `stage_`/`proto_`/`verify_cece_met`, `_np12`, `log_cece_met`, `log_cece_met_np12`, `conservation_cece`, `conservation_cece_np12`, `totals_cece_np12_equal_np6`, the two fault cases; `_c96`, `_c96_np24` (`c96`) | 12.2 s (12 PETs: 9.1 s) | 153 MB (12 PETs: 112 MB) | `gen_configs --rung cece_met --manifest data/C48/manifest.yaml --out build/gen/cece_met_C48`; `stage_wm_run --rung cece_met --set build/gen/cece_met_C48 --out build/protos/cece_met/run_C48_np6 --manifest data/C48/manifest.yaml --pets 6` |
| `cece_met_catchem` | `ATM CHM CECE` | the analytic inventories: 6 categories, 20 variables, 127 levels | `seasalt` nuopc, `extemis` nuopc | CATChem consuming CECE's 20 exports by reference; MET hosts `anthro/SO2` | `gen_configs_c48`, `gen_configs_cece_valid`, `stage_`/`proto_`/`verify_cece_met_catchem`, `_np12`, `log_`, `growth_`, `conservation_cece_met_catchem`, the unconnected-import failure case (`gen_configs_c48_unconnected`); `_c96` (`c96`), `_profile` (`profile`) | 72.3 s (12 PETs: 67.5 s) | 619 MB (12 PETs: 425 MB) | `gen_configs --rung cece_met_catchem --manifest data/C48/manifest.yaml --out build/gen/C48`; `stage_wm_run --rung cece_met_catchem --set build/gen/C48 --out build/protos/cece_met_catchem/run_C48_np6 --manifest data/C48/manifest.yaml --pets 6` |
| `cece_met_catchem_realistic` | `ATM CHM CECE` | the realistic mock `ExtData`: 18 gridded categories, 33 variables, daily series by date token | `seasalt` nuopc, `extemis` nuopc | CATChem's production categories, files, time axes and units; MET hosts `anthro1/SO2` and `dust/sep` | `gen_configs_realistic`, `gen_configs_realistic_cece_valid`, `stage_`/`proto_`/`verify_cece_met_catchem_realistic`, `log_`, `timing_`, `growth_`, the two `conservation_` checks | 74.4 s | 823 MB | `gen_configs --rung cece_met_catchem_realistic --manifest data/C48_realistic/manifest.yaml --out build/gen/C48_realistic`; `stage_wm_run --rung cece_met_catchem_realistic --set build/gen/C48_realistic --out build/protos/cece_met_catchem/run_C48_realistic_np6 --manifest data/C48_realistic/manifest.yaml --pets 6` |
| `catchem_cece_control` | `ATM CHM CECE` | the realistic mock `ExtData` | `extemis`, `seasalt`, `dust`, `drydep`, `wetdep`, `settling`, `so4chem`, `carbchem`, all nuopc | CATChem's production science config with every process; the set is checked in (`configs/wm/catchem_cece_control`) and staged unmodified; no hosted import | `wm_configs_catchem_cece_control_in_sync`, `_stale_copy_fails`; label `wm`: `stage_`/`proto_`/`verify_wm_catchem_cece_control`, `exit_wm_`, `stdout_wm_`, `log_wm_` | 335.4 s | 1.35 GB | `gen_configs --rung catchem_cece_control --from-defaults tools/defaults/manifest_realistic.yaml --resolution C96 --out build/wm_configs/catchem_cece_control`; `stage_wm_run --rung catchem_cece_control --set configs/wm/catchem_cece_control --out build/protos/cece_met_catchem/run_wm_catchem_cece_control_np6 --manifest data/C48_realistic/manifest.yaml` |
| `met_catchem_removal` | `ATM CHM` | analytic meteorology of `data/C48_realistic`; its optics tables; no inventory | `seasalt`, `wetdep`, `settling`, `drydep` nuopc; the rest off | the production science config with four processes through the cap; `met_tracer_totals.yaml` | `gen_configs_met_catchem_removal`, `stage_`/`proto_`/`verify_met_catchem_removal` (two hours); `_day` (`ccpp`) | 286.8 s (two hours: 25.4 s) | 781 MB | section 27 |
| `met_catchem_ccpp` | `ATM` | the same | the same four, ccpp (`ccpp_suite: met_catchem_ccpp`) | no CHM: MET hosts the CCPP suite; the weather model's ATM-only driver file | `gen_configs_met_catchem_ccpp`, `stage_`/`proto_`/`verify_met_catchem_ccpp`, `log_`, the two totals tests, the two fault cases (two hours); `_day` (`ccpp`) | 805.1 s (two hours: 72.6 s) | 887 MB | section 27 |
| `cece_met_all` | `ATM CECE` | the realistic mock `ExtData`: 18 gridded categories, 33 variables | none (no CATChem) | CECE before the atmosphere (driver row `atm_cece_first`: `CECE`, `CECE -> ATM`, `ATM phase1`, `ATM phase2`); MET hosts all 33 exports by reference, checks their time at phase1 and removes its unconnected exports, as UFSATM does; conservation of every export at every step | `gen_configs_cece_met_all`, `_cece_valid`, `stage_`/`proto_`/`verify_cece_met_all`, `log_cece_met_all`, `_wrong_count_fails`, `conservation_cece_met_all`, `_tight_tolerance_fails`, the late-provider failure case | 64.2 s | 565 MB | section 28 |
| `cece_met_catchem_ccpp` | `ATM CECE` | the analytic inventories: 6 categories, 20 variables | `extemis`, `seasalt`, both ccpp (`ccpp_suite: cece_met_catchem_ccpp`) | no CHM with emissions: MET hosts the suite and all 20 exports, and gives the suite one list of them; CATChem's CCPP emission scheme reads each where CECE wrote it; totals compared with `cece_met_catchem` | `gen_configs_cece_met_catchem_ccpp`, `stage_`/`proto_`/`verify_cece_met_catchem_cap` and `_ccpp`, `log_`, `stdout_`, the two totals tests, the unhosted-import failure case (two hours); `_day` and `conservation_cece_met_catchem_ccpp_day` (`ccpp`) | 352.7 s (two hours: 29.9 s); the cap's pair run 86.4 s (9.2 s) | 678 MB | section 30 |
| `catchem_ccpp_cece_control` | `ATM CECE` | the realistic mock `ExtData` | `extemis`, `seasalt`, `dust`, `wetdep`, `settling`, `drydep`, `so4chem`, `carbchem`, all ccpp (`ccpp_suite: catchem_ccpp_cece_control`) | `catchem_cece_control` without CHM: the production science config with every process through CCPP, 33 exports in the list; the set is checked in (`configs/wm/catchem_ccpp_cece_control`) and staged unmodified | `wm_configs_catchem_ccpp_cece_control_in_sync`, `_stale_copy_fails`, `stage_`/`proto_`/`verify_wm_catchem_ccpp_cece_control`, `exit_`, `stdout_`, `log_`, `conservation_` (two hours); `_day` (`wm`) | 1720.7 s (two hours: 141.4 s) | 1.40 GB (two hours: 990 MB) | section 30 |

Both tools are run as `uv run python -m tools.<name>` from the repository root. The run itself is `mpirun -np <pets> <build>/protos/met_catchem/esmApp` in the staged directory (`esmApp` reads `./ufs.configure` by default). Times and memory are from the cloud builder's amd64 node on 2026-12-21 (`tools/ci.sh test ci`, `tools/ci.sh test wm`; the last five rows on 2026-12-22): CTest's time of the `proto_` test, and the largest resident memory over the PETs on the driver's end-of-run line.

### The ladder file

`tools/defaults/ladder.yaml`, read by `tools/ladder.py` (`PROTOS_LADDER` or `--ladder` names another file):

| Key | Meaning |
| --- | --- |
| `drivers[]` | one row per component list: `components`, `template` (the name of the driver template the generator writes) and `run_sequence`. A rung whose list has no row is a usage error. Two optional keys, both for the ATM-only row (section 27): `time_loop: false` writes the sequence without the `@<dt>` loop lines, and `component_attributes` adds lines to a component's attribute block (`ATM: [Diagnostic = 0]`) A row may also carry a `name` (section 28): a named row is taken only by a rung whose `driver:` names it, so a component list can have a second sequence beside its unnamed row; names and templates are unique. |
| `rungs.<name>.components` | the `EARTH_component_list`, in initialize order |
| `driver` | the name of the `drivers` row the rung runs on; left out for the unnamed row of its component list. The row's components must be the rung's |
| `prototype` | the run's name: the summary line, the driver component, the CTest pass expression (`--prototype` of staging overrides) |
| `category_defaults` | `tools/defaults/gen_configs.yaml` or `gen_configs_realistic.yaml` (`--defaults` of the generator overrides) |
| `catchem_base_config` | a CATChem science config to patch instead of writing the reduced one (`catchem_cece_control`: the production file) |
| `ccpp_suite` | the CCPP suite MET hosts (section 27). Required when a process is on the `ccpp` pathway and refused otherwise; two rungs that name one suite must run the same processes through it |
| `pathways` | process → `nuopc` (the process runs in CATChem's NUOPC cap), `ccpp` (it runs in the rung's `ccpp_suite`, hosted by MET; with `CHM` in the run this is still refused, issue #32) or `'off'`; it must name exactly the processes of the science config written. Keep `'off'` quoted: YAML 1.1 reads a bare `off` as false, and the model says so |
| `catchem_diagnostics` | CATChem's NetCDF diagnostics on (`met_catchem`); `--no-catchem-diagnostics` turns them off for the `local` variant |
| `cece.only`, `cece.nz` | CECE reads only these `<category>/<variable>` pairs, at this level count (`cece_met`: `anthro/NO`, 1) |
| `hosted_imports` | the CECE exports MET also consumes, as a list of `<category>/<variable>`, or `all` for every export of the set's `cece.yaml` (section 28; `--cece-omit` of the generator is then refused for a hosted pair as before); staging writes them as `met_hosted_imports::` |
| `fv3_like` | `true`: MET treats its coupler fields as UFSATM does (section 28): unconnected exports are removed and every import must be at phase1's time. Staging writes `met_fv3_like: true`. A rung with a `ccpp_suite` has it without the key |
| `checked_in` | the hard copy under `configs/wm/<rung>` (`catchem_cece_control` only: the other rungs run on mock data and are not destined for the weather model) |

Files a rung's set holds, no more and no fewer (`tools/tests/test_wm_configs.py` holds the table):

| Rung | Files |
| --- | --- |
| `met_catchem` | `CATChem_new_config.yml` (`extemis: {activate: false}`, no `emission_filename`), `CATChem_field_mapping.yml` (no `extemis/` entry), `ufs.configure.atmaero.IN` |
| `cece_met` | `cece.yaml`, `fd_extemis.yaml`, `ufs.configure.atm_cece.IN` |
| the three `ATM CHM CECE` rungs | `cece.yaml`, `CATChem_new_config.yml`, `CATChem_emission.yml`, `CATChem_field_mapping.yml`, `fd_extemis.yaml`, `ufs.configure.atmaero_cece.IN` |
| `met_catchem_removal` | `CATChem_new_config.yml` (the production file patched, no `emission_filename`), `CATChem_field_mapping.yml`, `ufs.configure.atmaero.IN` |
| `met_catchem_ccpp` | `CATChem_new_config.yml` (the same patch), `ufs.configure.atm.IN` |
| `cece_met_all` | `cece.yaml`, `fd_extemis.yaml`, `ufs.configure.atm_cece_first.IN` (the `ATM CECE` template with CECE first and its own `CECE -> ATM` line) |
| `cece_met_catchem_ccpp`, `catchem_ccpp_cece_control` | `cece.yaml`, `CATChem_new_config.yml`, `CATChem_emission.yml`, `fd_extemis.yaml`, `ufs.configure.atm_cece_first.IN`; no `CATChem_field_mapping.yml` (the cap's table) |

The generator writes a set into a scratch directory beside `--out` and moves the files in once every check has passed, so a generation that fails leaves the directory as it was. When CECE's validator rejects the emitted `cece.yaml`, that file is kept beside the set as `cece.yaml.rejected` (the error names it); the next generation that passes removes it.

A set directory holds exactly these files after a generation: generating another rung into a directory that has an earlier rung's set removes the generated files the new rung does not have (a file is the generator's when it starts with its `# Generated by tools/gen_configs.py` header) and logs each; any other file is left and named in a warning.

The three templates carry the weather model's atparse placeholders and `Verbosity = 0`. `ufs.configure.atmaero.IN` equals the weather model's file of that name (the fixture `tools/tests/fixtures/ufs.configure.atmaero.IN`) once the provenance header is dropped. For the other two the rule is read both ways: drop from the template the lines of the components the weather-model file lacks (`CECE`), and from the weather-model file the lines of the components the rung lacks (`CHM`, for `cece_met`); what is left of each is identical.

### Staging

`tools/stage_wm_run.py --rung <name> --set <dir> --out <run dir> --manifest <manifest>` writes the run directory:

| Option | Meaning |
| --- | --- |
| `--pets N` | PET count, a multiple of 6 (default 6): the `<label>_petlist_bounds` of the filled template |
| `--regdecomp NX NY` | `regdecomp_per_tile:` in the prototype's block (product = N / 6; default `1 x N/6`) |
| `--grid-source mosaic\|analytic` | `analytic` is the file-free debug grid of the `local` variant |
| `--hours N` | run N hours of the manifest's clock (`run_hours:`; section 27). Refused above the clock's length |
| `--ccpp-block-size N` | for a rung with a `ccpp_suite`: MET calls the suite's run phase once per block of N columns (`ccpp_block_size:`; section 30). Without it each group runs once over all of a PET's columns, which is the only way CATChem accepts; the option exists for the failure case |
| `--fault component_order\|phase_order\|unknown_suite\|run_hours\|late_provider\|unhosted_import` | a failure case: CECE listed before ATM, `ATM phase2` before `ATM phase1`, a `ccpp_suite:` no build holds (the rung's with `_unknown` appended), `run_hours:` one hour above the manifest's clock, `ATM phase1` moved ahead of the `CECE` that feeds it (a rung whose sequence starts with `CECE`; section 28), or the first export left out of MET's hosted imports (a rung with `extemis: ccpp`; section 30). Not combinable with `--verify` |
| `--extdata DIR` | another target for the `ExtData` link (default: `ExtData` beside the manifest). The run reads through the link, so the daily files are looked for under `DIR` and MET's hosted files are named under it |
| `--prototype`, `--data-root`, `--ladder`, `--log-level` | the run's name (default: the rung's), the directory the manifest's paths are relative to, another ladder, the log level |
| `--verify` | compare the directory with the set instead of staging: the YAML files byte for byte, `ufs.configure` starting with the filled template, `fd.yaml` equal to the base dictionary with the set's fragment, each link to its target |

The directory holds the rung's YAML files copied unmodified, `CATChem_species.yml` when the rung has a science config (`CHM`, or a process on the `ccpp` pathway), `fd.yaml` (the base dictionary plus `fd_extemis.yaml` when the set has one), one link per first path component of the data paths the set names (`inventories` or `ExtData`, to the directory of that name beside the manifest). The data paths are the streams of `cece.yaml` and, in the file-path run (`gen_configs --catchem-source-files`), the `source_file` of each category of the science config's `extemis`, and the optics tables of the science config's `mie:` section when `processes.settling` is on with `gocart.simple_scheme` (CATChem does not initialize without them, so staging stops with `optics table <path> does not exist` when one is missing); a set that names no file gets no link, and `ufs.configure`: the filled template, a delimiter line, then the keys only the prototype driver reads (`prototype:`, `manifest:`, `data_root:`, `field_dictionary:`, `grid_source:`, `regdecomp_per_tile:` when given, `catchem_field_mapping_file:` when the set has no mapping, `met_hosted_imports::` when the rung hosts imports, `ccpp_suite:` when the rung names one, and `run_hours:` with `--hours`).

**The hosted imports and the `CECE -> ATM` connector.** The templates have the weather model's run sequence, which has no `CECE -> ATM`: the weather model's ATM consumes nothing from CECE. MET does, for the conservation checks, so the driver adds the line. With rows in `met_hosted_imports::` and a CECE component, `proto_driver.F90` inserts `<CECE label> -> <ATM label>` before `<ATM label> phase2` in the run sequence it ingests and logs `driver: run sequence line "CECE -> ATM" added before "ATM phase2" (1 hosted import(s))`; a sequence that already has the line is left alone, and one without `ATM phase2` fails by name. `log_cece_met` and the two three-component log checks require the line. `catchem_cece_control` hosts nothing, so its sequence runs as written. A sequence that has the line already (the `atm_cece_first` row) is left as it is, and the driver logs `driver: run sequence already has "CECE -> ATM"`.

### Usage errors (exit 2)

| Command | Message |
| --- | --- |
| a ladder whose rung lists `CHM CECE` | `rung <name>: no driver template for the component list CHM CECE` |
| `--rung nosuch` | `no rung 'nosuch' in the ladder; it has met_catchem, cece_met, ...` |
| a pathway of `ccpp` | names the process and `benkozi/ufs-chem-coupling-protos#30` |
| `nuopc` on a rung without `CHM` | names the process |
| `extemis: nuopc` on a rung without `CECE` (and no `--catchem-source-files`) | `process extemis: the nuopc pathway needs CECE ...` |
| a pathway map that is not exactly the science config's processes | `missing: <process>` or `not a process of it: <process>` |
| a bare `off` in the ladder | says to write `'off'` in quotes |
| `cece.only` on a rung whose `extemis` pathway is `nuopc` (and no `--catchem-source-files`) | `cece.only narrows CECE's exports, and process extemis on the nuopc pathway imports every gridded variable of the manifest ...`: the science config, emission map and field mapping are written for every variable, so the rest of CATChem's imports would be unconnected |
| `gen_configs --layout absolute` | the absolute layout was removed; `--pets` and `--regdecomp` are staging options |
| `gen_configs --pets N`, `--regdecomp NX NY` | options of `tools/stage_wm_run.py` now |
| `stage_wm_run --pets 4`, `--regdecomp` with the wrong product, `--fault` with `--verify`, a fault the rung's components cannot have | the PET rule, the product, or the option |

Staging exits 1 (not 2) for what it finds in its inputs: a set that is not the rung's file list, a hosted import that is not a manifest variable or not an export of the set's `cece.yaml`, a missing daily file of a series the set reads (a daily series of the manifest that no file of the set names is not checked), an unreadable manifest, a directory it did not stage.

### Renamed and new tests

| Before | Now | Why |
| --- | --- | --- |
| `gen_configs_c48_np12` | retired; `stage_cece_met_catchem_np12` | one set serves both PET counts: the PET count is a staging option |
| (none) | `gen_configs_met_catchem_c48`, `gen_configs_met_catchem_c96` (`c96`), `gen_configs_met_catchem_c48_local` (`local`), `gen_configs_cece_met_c48`, `gen_configs_cece_met_c96` (`c96`) | rungs 1 and 2 are generated |
| (none) | `stage_<run>` for every prototype run and `verify_<run>` for every run without a fault | every run is staged |

Every other test keeps its name. The fixtures follow the run's name: `<run>_staged` (set up by `stage_<run>`) and `<run>_run` (by `proto_<run>`).

### Adding a rung

1. A `drivers:` row, if the component list is new (`ATM` alone: `components: [ATM]`, `template: ufs.configure.atm.IN`, `run_sequence: [ATM phase1, ATM phase2]`).
2. A `rungs:` row.
3. `protos_rung_set(...)` in `tests/genconfigs/CMakeLists.txt` and `protos_rung_run(...)` in a prototype directory (`cmake/rung.cmake` documents both).
4. A row in `RUNG_FILES` and `RUNG_PATHWAYS` of `tools/tests/test_wm_configs.py`, and one in the table above.
5. For a set to check in: `checked_in: configs/wm/<rung>` and one `protos_wm_config_set(RUNG <rung> ...)` call in the top-level `CMakeLists.txt`.

### Removed

`protos/met_catchem/esm.configure.in`, `protos/cece_met/esm.configure.in`, `configs/prescribed/cece_met/cece_anthro_no.yaml.in`, `configs/prescribed/met_catchem/CATChem_new_config.yml` and its `_nodiag` twin (`fd_protos.yaml` stays: it is the base dictionary); the generator's absolute layout with `esm.configure` and `gen_configs_manifest.yaml`; `--catchem-base-config` (the rung names it); the setting `PROTOS_GEN_DEFAULTS` (the rung names its category defaults; `PROTOS_LADDER` is new); the configure-time rendering of the step and the CECE clock in CMake.

### Measured (2026-12-21, cloud builder amd64 node unless noted)

| Run | Result |
| --- | --- |
| baseline before any edit: `tools/ci.sh test ci` at `516d2e0` | 58 of 58 in 338.8 s; conservation as printed 1.530e-06 (`cece_met` at 6 and 12 PETs, the analytic three-component run), 1.036e-15 (12 against 6 PETs), 1.513e-05 (`anthro1/SO2`), 1.791e-03 (`dust/sep`) |
| red: `proto_cece_met` on a staged directory, the driver without the connector insertion | fails at initialize as expected: `MET: hosted import extemis_anthro_NO is not connected: no component exports it` (`proto_met.F90:335`) |
| `tools/ci.sh test ci` | **79 of 79 in 328.0 s**: 57 of the 58 baseline names (all but the retired `gen_configs_c48_np12`) and the 22 new `gen_configs_`, `stage_` and `verify_` tests. The five conservation values are the baseline's digit for digit. `proto_cece_met`'s PET logs have `driver: run sequence line "CECE -> ATM" added before "ATM phase2" (1 hosted import(s))`: `NUOPC_FreeFormatAdd(line=)` inserts under ESMF 8.9.1 |
| run times against the baseline (s) | `met_catchem` 30.3 (32.9), 12 PETs 18.5 (22.8); `cece_met` 12.2 (13.0), 12 PETs 9.1 (11.1); `cece_met_catchem` 72.3 (74.1), 12 PETs 67.5 (69.2); realistic 74.4 (76.6) |
| memory per PET at end against the baseline (MB) | `met_catchem` 297 (296); `cece_met` **153 (314)**, 12 PETs 112 (273); `cece_met_catchem` 619 (619), 12 PETs 425 (423); realistic 823 (826). `cece_met` halves: its generated `cece.yaml` carries the AMIO pool sizes of the category defaults (`cece_amio`: two buffers of 4 MiB per file, no prefetch), where the hand-written file took CECE's own (section 13). The NUOPC verbosity also went from `high` to `0` in the same change; no run separates the two |
| `Verbosity = 0` on rungs 1 to 4 (was `high` on 1 and 2, `low` on 3 and 4) | every log check passes unchanged: no line a check requires depends on the NUOPC attribute |
| `tools/ci.sh test wm` | 9 of 9 in 343.8 s: the run 335.4 s, `completed 120 steps`, exit status 0, no `CATChem ERROR` in `wm_stdout.txt`, 1.35 GB per PET at the end (peak 1.50 GB), `verify_wm_catchem_cece_control` passes; its `ufs.configure` has no hosted table and its PET logs no added line |
| `tools/ci.sh test local` | 5 of 5: `proto_met_catchem_local` on the directory staged with `--grid-source analytic` from the set generated with `--no-catchem-diagnostics`, 120 steps in 30.3 s, no `catchem_diag` directory |
| Gaea C7 through ufs-chem-assay at `d069cec` (ESMF 9.0.0b17; `--override applications:ufs-chem-coupling-protos:ref=feature/one-ladder-for-config applications:ufs-chem-coupling-protos:update_source=true`; graph run `01MAD8R0369BVE0SDVPTQ7CBSF`) | `pytest` 364 passed, `ctest -L '^(ci\|c96)$'` 96 of 96 in 484.7 s, the four C96 model runs among them; the driver's connector line is present under ESMF 9. The row is in section 20's table |
| `uv run pytest tools/tests --cov` (this Mac) | 364 passed, 100 % |
| after the review of the pull request (2026-12-21; leftover generated files removed, links for a file-fed CATChem set, `--extdata` as the place the daily files are checked): `uv run pytest tools/tests --cov` and `pre-commit run --all-files` (this Mac) | 368 passed, 100 %; clean. The 40 analytic `gen_configs_`, `stage_`, `verify_` and `cece_config_valid` registrations pass in a stub configure on this Mac. No model run: the three changes are in the generator and the staging tool, and the files and run directories of the registered runs are unchanged |
| after the second review (2026-12-22; generation through a scratch directory, the `cece.only` rule, daily files checked for the series the set reads, `fd.yaml` in `--verify`, a checked `allocate` in the driver's `add_totals_connector`, `.gitmodules` naming CECE's `feature/test-date-tokens`) | this Mac: `uv run pytest tools/tests --cov` 373 passed, 100 %; `pre-commit run --all-files` clean; generate, stage and verify of the three analytic rungs at C48 and C96 pass; `catchem_cece_control` regenerates byte-identical to the checked-in set. Cloud builder: `tools/ci.sh test ci -R '^(proto_cece_met\|log_cece_met\|proto_cece_met_catchem\|log_cece_met_catchem\|proto_met_catchem)$'`, 12 of 12 with their fixtures (the driver compiles, both log checks find the added connector line) |
| `uv run pre-commit run --all-files` and the same on the four new files (this Mac) | clean |
| the generator on this Mac against the sets of `516d2e0` | realistic C48 and `catchem_cece_control` byte-identical; analytic C48 identical apart from the template it now also holds (`ufs.configure.atmaero_cece.IN`) |
| the `c96` registrations on this Mac's C96 mock data (a stub configure of the test registrations, no model run) | the three `gen_configs_*_c96` tests, the four `stage_*_c96*` and the four `verify_*_c96*` pass; `stage_cece_met_c96_np24` writes `regdecomp_per_tile: 2 2` and PET bounds `0 23` |

### Not run

- The `c96` label's model runs on the cloud builder (they ran on Gaea C7, above).
- The `profile` label (`proto_cece_met_catchem_profile` now runs a staged directory too): staged and verified on this Mac, not run.
- The by-hand command lines of sections 9, 10, 12 and 16 as rewritten in this task. Their generate and stage parts are the commands the CTest registrations ran; `esmApp` without an argument (its default is now `./ufs.configure`) was not run: every test passes the name.

## 25. CATChem through CCPP, step 1: the CATChem pin (issue #30, 2026-12-22)

Issue #30 brings CATChem's CCPP pathway into the prototypes in seven steps. This is the first: `extern/CATChem` moves to a branch that holds the prototypes' CATChem work and bbakernoaa's CCPP branch, merged here without waiting for his sync with `develop`. Nothing in the prototypes' own code changed, and no test was edited.

| | |
| --- | --- |
| Branch | `benkozi/CATChem@feature/cece-coupling-ccpp`, cut from `feature/cece-coupling-proto` at `9e8085c4` |
| Merge commit | `fdb6acc0` (parents `9e8085c4` and `bbakernoaa/CATChem@feat/catchem_ccpp` `a45a6478`) |
| Pinned commit | `0eb52fe0` (the merge plus one commit of build fixes); `7153c0fd` since section 29 (the shared emission step); `fa5ed318` since section 30 (the CCPP emission scheme) |
| What it brings | `drivers/ccpp` (the lifecycle scheme, one driver per process, `catchem_apply_tendency`, the context, layout, conversion and adapter modules, their `.meta` files), `src/api/CATChem_CCPP_Context.F90`, and the fork's changes to `drivers/nuopc` and the C++ core |
| MUSICA | `src/external/musica` at `31bd9aa0`, the pin of `ufs-community/CATChem@develop` and of the fork (the prototypes' branch had `9a5768c6`) |

### The merge

A plain merge has 115 conflicted files, because `develop` took the fork's earlier work as one squash commit (`b22dc160`, `ufs-community/CATChem#136`). A local graft that makes the squash descend from the pull request's head moves the merge base to `84532349` and leaves six. In `extern/CATChem`:

```bash
git remote add bbakernoaa https://github.com/bbakernoaa/CATChem.git
git remote add upstream https://github.com/ufs-community/CATChem.git
git fetch --no-tags --no-recurse-submodules bbakernoaa feat/catchem_ccpp
git fetch --no-tags --no-recurse-submodules upstream develop refs/pull/136/head:refs/remotes/upstream/pr136
git switch -c feature/cece-coupling-ccpp 9e8085c4f098d9930507f652353fa5a34b22d2a8
git replace --graft b22dc160ffb1562963fdf2bc50e9210346a6fd22 'b22dc160ffb1562963fdf2bc50e9210346a6fd22^' 9610f1b892e0af55a885df3ce5ae87cf97f900a7
git merge --no-ff --no-commit a45a64780c1786d99c4e70db6863fdcdda1a76e0
# resolve the six files (below), then:
git update-index --cacheinfo 160000,31bd9aa0f1936bcd52277e5885e631fb9f0d4e65,src/external/musica
git commit
git submodule update --init src/external/musica
git replace -d b22dc160ffb1562963fdf2bc50e9210346a6fd22
```

The graft is a local replacement ref; the merge commit records the true parents, and the last line removes it. git warns that the replacement drops the squash commit's GPG signature; the real commit is untouched. Cut the branch from the pinned commit, not from a local `feature/cece-coupling-proto`, which can be behind `origin`.

| Conflicted file | Resolution |
| --- | --- |
| `drivers/nuopc/catchem_emis_data_mod.F90` | the fork's literal length for `interpolation_method` and the prototypes' `import_data` and `from_import` members |
| `drivers/nuopc/catchem_emis_mod.F90` | the prototypes' restructured read path in `catchem_emis_update`, with the fork's change applied to it (no `ESMF_LogFoundError` return after an `ESMF_LogWrite`) |
| `src/core/catchem_config_manager.cpp` | the `processes/extemis/source` validation stays; the watch-species block goes, as the fork validates the watch list where it parses it |
| `src/process/gaschem/catchem_process_gaschem.cpp`, `.hpp`, `tests/test_catchem_gaschem.cpp` | the prototypes' side whole, which is `develop`'s batched MICM solver (#220). The fork's gas-phase edits (solver tolerances from the config, the photolysis product contract, a failure-injection hook, member renames) are **not carried** |

Without the `git update-index` line the merge keeps MUSICA at `9a5768c6` silently: only one side had moved it.

### Build fixes after the merge (`0eb52fe0`)

Three breaks outside the conflicted files, each where code that `develop` or the prototypes' branch added after the fork's base meets an edit of the fork:

- `src/core/catchem_config_manager.cpp`: the fork renamed `settings_node_` and `root_node_` (no trailing underscore); four uses still had the old names.
- `src/api/CATChem_API.F90`: three interface declarations of the fork are longer than 132 columns. The API library is not compiled with `-ffree-line-length-none` (only the NUOPC targets are), so gfortran stops on them in a build that does not pass the flag itself, as the weather model does. Wrapped.
- `drivers/nuopc/catchem_nuopc_interface.F90`, `catchem_nuopc_cap.F90`: four declarations used `NUOPC_LONG_NAME_LEN` and `NUOPC_PATH_LEN`; the fork replaced those constants with literals and dropped the import, so the four lines use 128 and 256 too.

A free way to find such breaks before a cloud build: compile CATChem in the local image with keep-going (compiling works under Rosetta; only the NetCDF runs do not, section 7).

```bash
docker compose run --rm -T ci sh -c 'cmake -S /repo/superbuild -B /tmp/sb -DPROTOS_SUPERBUILD_TARGETS=catchem -DPROTOS_CATCHEM_SOURCE_DIR=/repo/extern/CATChem -DCATCHEM_ROOT=/tmp/catchem -DKokkos_ROOT=/opt/kokkos && cmake --build /tmp/sb -j12 -- -k'
```

### Measured (2026-12-22)

| Check | Result |
| --- | --- |
| `tools/ci.sh test ci` on the cloud builder, `extern/CATChem` at the merge commit `fdb6acc0` | the image build stops in the `catchem` stage after 7 s on `catchem_config_manager.cpp` (the first break above) |
| the superbuild's `catchem` target in the local image (`ufs-chem-coupling-protos:dev`, GCC 13, Rosetta), `0eb52fe0` | `libcc_nuopc.a` and `src/api/libCATChem.a` build, no error |
| `tools/ci.sh test ci` on the cloud builder, `extern/CATChem` at `0eb52fe0` | **79 of 79 in 391.2 s**, the same 79 names as section 24, no test edited. ctest times: `proto_met_catchem` 46.9 s, `proto_cece_met` 12.3 s, `proto_cece_met_catchem` 88.1 s |
| `uv run pytest tools/tests` (this Mac) | 373 passed |
| conservation in that cloud run (max relative error) | 1.036e-15 (`cece_met`, 120 records), 1.530e-6 (analytic `anthro/SO2`), 1.513e-5 (`anthro1/SO2`), 1.791e-3 (`dust/sep`): all inside their unchanged tolerances |

### Not run

- The three gas-phase files and anything else behind `CATCHEM_BUILD_MUSICA`: MUSICA is off in the image, in the superbuild and in the weather model, so nothing here compiles them. With MUSICA back at `develop`'s pin, ufs-chem-assay's CATChem `--build musica` variant on Gaea C7 is expected to stop at the C++23 `<expected>` header again (the reason `fed646e9` had moved the pin).
- The CCPP drivers: `CATCHEM_BUILD_CCPP` stays off; they are first compiled in step 2, by the prototypes' own host library.
- CATChem's own test suite (`CATCHEM_BUILD_TESTING=OFF`), the `c96`, `wm` and `profile` labels, and Gaea C7.
- Nothing was pushed: `feature/cece-coupling-ccpp` exists only in this checkout's `extern/CATChem` until it is pushed to `benkozi/CATChem`, and a fresh clone cannot fetch the pinned commit before that.

## 26. CATChem through CCPP, step 2: capgen in the build (issue #30, 2026-12-22)

The prototypes' build now runs CCPP's capgen and compiles what it generates. `esmApp` links a host library, `proto_ccpp`, that holds the generated caps and CATChem's CCPP drivers. No run calls a scheme yet: that is step 3.

| | |
| --- | --- |
| Framework | `extern/ccpp-framework`, `bbakernoaa/ccpp-framework@b992db8` (branch `feat/catchem_ccpp`), 5.3 MB. Only `capgen/` is used: three scripts and four runtime Fortran files |
| CMake function | `protos_ccpp_capgen()` in `cmake/ccpp_capgen.cmake`: validator, capgen, then the source list from capgen's datatable; at configure time |
| Host library | `proto_ccpp` (`protos/ccpp/`): the caps, capgen's runtime files, CATChem's drivers, `machine.F90`, the host table `proto_ccpp_data`, `proto_ccpp_host.F90` |
| Suites | every `protos/ccpp/suites/suite_*.xml` is compiled in. In this step one, `proto_ccpp_build` (group `catchem1`: `catchem_ccpp`, then `catchem_seasalt_driver` and `catchem_apply_tendency`); section 27 replaced it with the ladder's `met_catchem_ccpp` |
| CATChem build | unchanged: `CATCHEM_BUILD_NUOPC=ON`, no `CATCHEM_BUILD_CCPP`. The host compiles the drivers, as UFSATM compiles `ccpp/physics` |

### How capgen runs

`protos_ccpp_capgen(HOST_NAME HOST_FILES SCHEME_FILES SUITES KINDS OUTPUT_ROOT OUT_SOURCES)` runs three scripts of `extern/ccpp-framework/capgen` with `find_package(Python3)`'s interpreter. They import the standard library only, so no uv environment is involved. Each stops the configure by name, with the script's output:

1. `ccpp_validator.py` compares each metadata file with the `.F90` of the same name beside it. A control table has no source.
2. `ccpp_capgen.py` writes the caps and `datatable.xml` to `OUTPUT_ROOT`. No transient flag (`--legacy-mode` and the like) is passed.
3. `ccpp_datafile.py --capgen-files`, `--scheme-files` and `--dependencies` give the Fortran to compile: the caps, capgen's runtime files, the schemes the suites name, and the files those schemes' metadata lists as dependencies.

The metadata and suite files are `CMAKE_CONFIGURE_DEPENDS`, so an edit regenerates at the next build. By hand, for the host library (the kinds are the ones CATChem's drivers use):

```bash
python3 extern/ccpp-framework/capgen/ccpp_capgen.py --host-name proto --host-files protos/ccpp/proto_ccpp_data.meta,protos/ccpp/proto_ccpp_driver.meta --scheme-files "$(ls extern/CATChem/drivers/ccpp/catchem_*.meta | paste -sd, -)" --suites protos/ccpp/suites/suite_met_catchem_ccpp.xml --output-root /tmp/capgen --kind-type kind_phys=REAL64 --kind-type c_int=iso_c_binding:c_int --kind-type c_int64_t=iso_c_binding:c_int64_t
```

Two rules of this capgen that differ from the CCPP documentation's older examples, both met while writing the probe:

- A scheme's dimensions are written with `horizontal_dimension`. `horizontal_loop_extent` as a dimension is refused, and as an argument's standard name it is not provided: the column count of a call is the argument with standard name `horizontal_dimension`, and the cap passes `ub - lb + 1` for it.
- A scheme may take `horizontal_loop_begin` as an argument. The cap passes the host's `lb`. A scheme needs it to index a host variable the cap does not slice (a derived type, below).

### The host library

`protos/ccpp/CMakeLists.txt` gives capgen all 11 per-process scheme tables of `extern/CATChem/drivers/ccpp` (`catchem_*.meta`); only the schemes a suite names are compiled. `ccpp_catchem_interface.meta`, the single-scheme interface beside them, is left out: this capgen refuses its `finalize` phase.

| File | What |
| --- | --- |
| `proto_ccpp_data.F90`, `.meta` | The host table: the 48 variables and four dimensions CATChem's schemes take from a host, by standard name. Arrays are pointers, null until step 3 associates them with MET's memory |
| `proto_ccpp_driver.meta` | The control table (suite and group name, the column range, thread numbers, the error pair) |
| `machine.F90` | `kind_phys`, which CATChem's drivers `use` from the host as every UFS scheme does |
| `proto_ccpp_host.F90` | The host code: `ccpp_host_print_suites`, behind `esmApp --ccpp-suites`, and since section 27 the lifecycle (`ccpp_host_init`, `ccpp_host_step`, `ccpp_host_final`) |
| `suites/suite_*.xml` | The suites. A suite is a build input: adding a file adds the suite to every `esmApp` |

CATChem's source tree is `PROTOS_CATCHEM_SOURCE_DIR`: `${CATCHEM_ROOT}/src` where the build tree has its source beside it (the image), else `extern/CATChem`. The superbuild passes the tree it built. It has to be the tree the CATChem build was made from, because the drivers are compiled against that build's modules (`catchem_api.mod`, `catchem_context_registry.mod`, `catchem_bridge_precision.mod`).

`protos_ccpp_refuse_module_clash()` stops the configure when CATChem's or CECE's module directory already holds a module the host library compiles (`machine`, `ccpp_*`, `catchem_ccpp*`, the drivers). That is what a CATChem tree built with `CATCHEM_BUILD_CCPP=ON` or with its test stubs would hold.

```bash
esmApp --ccpp-suites
```

```text
ccpp.n_suites=1
ccpp.suite=met_catchem_ccpp groups=catchem1,catchem2
```

### The pointer probe

`tests/ccpp_probe` answers with a compiled run the question the refinement could only answer from generated source: does a scheme behind capgen's caps get the host's memory, or a copy? It needs no ESMF, MPI or CATChem.

- The host's surface array is a pointer component of a host derived type (`state%sfc`), the shape of the GFS physics types.
- A second array reaches the scheme through a list type that the scheme defines and the host fills (`emis_list_t`, with an allocatable array of fields that each hold a pointer): the shape planned for the emission fields in step 6.
- The scheme adds the list's field to the surface array and records the address of the first element of each. The host compares the values and the addresses with its own arrays', for a call over all six columns and a call over columns 3 to 5.

Result: both are the host's memory, and the call over a range gets a section that starts at the host's column 3. The cap passes `state%sfc(lb:ub)` and the list whole, so a scheme offsets into a list's fields by `horizontal_loop_begin`.

### Tests

All in the `ci` label.

| Test | What |
| --- | --- |
| `ccpp_probe_shares_host_memory` | the probe: values and addresses match for both calls |
| `ccpp_probe_refuses_a_copy` | failure case: the host points the scheme at a copy; the probe reports `the scheme did not write the host's array` |
| `ccpp_probe_refuses_an_unknown_suite` | failure case: a suite that was not a build input is refused by the generated cap, by name |
| `ccpp_capgen_probe` | `cmake/ccpp_capgen.cmake` in a fresh configure without a compiler: the source list holds the caps, the runtime files and the scheme, and every entry exists |
| `ccpp_capgen_missing_host_variable` | failure case: the host table lacks a variable the scheme takes; capgen refuses |
| `ccpp_capgen_metadata_not_the_source` | failure case: metadata with an argument the source lacks; the validator refuses before capgen runs |
| `ccpp_capgen_no_framework` | failure case: no `capgen/` at `PROTOS_CCPP_FRAMEWORK_DIR`; the message names the submodule command |
| `ccpp_capgen_no_suite` | failure case: a call without `SUITES` |
| `ccpp_capgen_module_clash` | failure case: a module directory holding `machine.mod` is refused, one without is not |
| `esmapp_lists_ccpp_suites` | `esmApp --ccpp-suites` prints the build suite and its group, so the link carries the caps, CATChem's drivers and the CATChem archives behind them |
| `superbuild_*` (existing) | the superbuild's stand-in now also expects `PROTOS_CATCHEM_SOURCE_DIR` at the prototypes' configure |

The failure-case inputs of `ccpp_capgen_missing_host_variable` and `ccpp_capgen_metadata_not_the_source` are derived from the probe's own files when the stand-in configures, so they follow the probe.

### Compiling locally before a cloud run

Compiling works in the local image under Rosetta, and the probe and `esmApp --ccpp-suites` run there too (they read no NetCDF). The repository is mounted read-only and the build tree lives in a volume:

```bash
docker run --rm --platform linux/amd64 -v "$PWD":/repo:ro -v protos-step2-build:/build ufs-chem-coupling-protos:dev bash -c 'cmake -S /repo -B /build/protos && cmake --build /build/protos -j8 --target ccpp_probe proto_ccpp esmApp && cd /build/protos && ctest -R "ccpp|superbuild"'
```

The image has to hold the pinned CATChem (`tools/ci.sh build` after a pin move), because the drivers are compiled against `/opt/catchem/build`.

### Measured (2026-12-22)

| Check | Result |
| --- | --- |
| the six stand-in cases, this Mac (CMake 4.3.3, Python 3.13.9) | one passes with 11 sources, five stop with their named message |
| configure, then targets `ccpp_probe`, `proto_ccpp`, `esmApp` in the local image (GCC 13, Python 3.12.3, Rosetta) | built and linked, no error. capgen: 11 cap and runtime files, 3 scheme sources, 3 dependencies for the host library; 10 and 1 for the probe |
| `ctest -R "ccpp|superbuild"` in the local image | 13 of 13 |
| module names across `/opt/catchem/build/include`, `/opt/cece/build/modules`, `protos/ccpp/mod` and `protos/met_catchem/mod` | no name twice. One executable is kept; a second is not needed |
| `ccpp_validator.py` on all 11 scheme tables and the host table | exit 0, with 38 warnings of one kind: an optional Fortran argument of a driver that its metadata does not list, so the cap never passes it (`gvf`, `lai`, `z0` and others of `catchem_seasalt_driver_run`, for example). CATChem's to settle, recorded here because step 3 decides which optional inputs the processes get |
| `tools/ci.sh test ci` on the cloud builder | **89 of 89 in 406.3 s**: the 79 of section 25 and the ten new tests, no existing test edited. ctest times: `proto_met_catchem` 48.0 s, `proto_cece_met` 12.6 s, `proto_cece_met_catchem` 91.3 s |
| `uv run pytest tools/tests` (this Mac) | 373 passed |

### Not run

- No scheme is called by a run: the lifecycle (`ccpp_register` through `ccpp_final`), the constituents and the meteorology pointers are step 3. `esmApp --ccpp-suites` proves the link, not the science.
- An Intel build. `b992db8` is pinned for its kinds fix under Intel, and only GCC 13 compiled this.
- The `c96`, `wm` and `profile` labels and Gaea C7. ufs-chem-assay's adapter has to initialize the new submodule before it builds the prototypes.
- Nothing was pushed (section 25's note on `feature/cece-coupling-ccpp` still holds).

## 27. CATChem through CCPP, step 3: the first prototype (issue #30, 2026-12-22)

CATChem now runs through CCPP in a prototype. Rung `met_catchem_ccpp` has `ATM` alone in the run: MET is the CCPP host, as FV3 is in the weather model, and calls sea salt, wet deposition, settling and dry deposition through capgen's caps on its own arrays. Rung `met_catchem_removal` runs the same four processes through CATChem's NUOPC cap on the same meteorology, and the two runs' global tracer masses are compared after every step.

| | |
| --- | --- |
| Rungs | `met_catchem_ccpp` (`ATM`; the four processes `ccpp`; `ccpp_suite: met_catchem_ccpp`) and `met_catchem_removal` (`ATM CHM`; the four processes `nuopc`) |
| Science config | CATChem's production file `extern/CATChem/tests/Configs/Default/CATChem_new_config.yml` patched by the generator, for both: the reduced config the other analytic rungs write knows only sea salt and `extemis` |
| Data | `data/C48_realistic`: the meteorology and the clock are the analytic manifest's, and only this data set has the optics tables settling reads (`ExtData/monochromatic`) |
| Driver file | `ufs.configure.atm.IN`, the weather model's ATM-only file: no `runSeq` time loop, one bare `ATM` line |
| Suite | `protos/ccpp/suites/suite_met_catchem_ccpp.xml`, written from the ladder by `tools/ccpp_suite.py`; it replaces step 2's `proto_ccpp_build` |
| Comparison | `met_tracer_totals.yaml` of each run, compared by `tools/check_tracer_totals.py` |

### Generate, stage, run, compare

```bash
uv run python -m tools.gen_configs --rung met_catchem_ccpp --manifest data/C48_realistic/manifest.yaml --out build/gen/met_catchem_ccpp_C48
```

```bash
uv run python -m tools.stage_wm_run --rung met_catchem_ccpp --set build/gen/met_catchem_ccpp_C48 --out build/run_ccpp --manifest data/C48_realistic/manifest.yaml --pets 6
```

The same two commands with `met_catchem_removal` give the reference run. Each is run with `mpirun -np 6 <build>/protos/met_catchem/esmApp` in its directory, then:

```bash
uv run python -m tools.check_tracer_totals --expected build/run_removal --actual build/run_ccpp --rtol 1e-3
```

The CCPP run directory holds `CATChem_new_config.yml`, `CATChem_species.yml`, `fd.yaml`, the `ExtData` link and `ufs.configure`, whose prototype block ends with `ccpp_suite: met_catchem_ccpp`. It has no field mapping: that table is the cap's.

### The suite file

A suite is a build input under capgen, so the file is checked in and every `esmApp` holds it.

```bash
uv run python -m tools.ccpp_suite
```

```bash
uv run python -m tools.ccpp_suite --check
```

The first writes one `suite_<name>.xml` per `ccpp_suite` of the ladder into `protos/ccpp/suites` and removes a suite file no rung names; the second changes nothing and exits 1 naming each file that differs (CTest `ccpp_suites_in_sync`, and a pytest case). The layout is that of the CATChem groups in the fork's suite (`bbakernoaa/fv3atm@7ad423c`, `ccpp/suites/suite_CATChem_EmissionRemoval.xml`), and for these four processes the file's two groups equal that suite's two: group `catchem1` runs `catchem_ccpp` and then, in one subcycle, each process's driver followed by `catchem_apply_tendency`; group `catchem2` is for the chemistry processes and is written empty here. A rung's processes are listed in the ladder in suite order.

### MET as the CCPP host

`proto_driver.F90` reads two more keys of the prototype block, `ccpp_suite:` (default: none) and `catchem_config_file:`, and hands them to MET. With a suite named, MET:

- **Realize:** removes its unconnected exports (`NUOPC_IsConnected`, NUOPC_refdoc 3.9.18, then `ESMF_StateRemove`), all but the tracer export, whose storage is MET's tracer array. No component takes an export in this run, so 42 go and 1 stays.
- **DataInitialize:** allocates the host-only arrays, associates the host table's pointers and starts the suite (`ccpp_host_init`).
- **Run:** the default run phase, new in this step, runs `phase1` and then `phase2`, as UFSATM's `ModelAdvance` does. The suite runs at the end of `phase1`, where FV3 runs its physics. `phase2` records the tracer totals.
- **Finalize:** PET 0 writes the totals file; every PET stops the suite (`ccpp_host_final`).

The calls of `protos/ccpp/proto_ccpp_host.F90` are those of the fork's host, `bbakernoaa/fv3atm@7ad423c` `ccpp/CCPP_driver.F90`, in its order:

| When | Calls |
| --- | --- |
| start | CATChem's species manifest read from the science config; `ccpp_context_create`, `ccpp_context_bind_manifest`, `ccpp_context_initialize_model`; `ccpp_register`; `ccpp_register_constituents`, `ccpp_initialize_constituents`; `ccpp_init`; `ccpp_physics_init('all')` |
| each step | the interval's scalars in the host table (identifier and token, date, day of year, duration); `ccpp_physics_timestep_init('all')`; tracers into the constituent array; `ccpp_physics_run` for `catchem1` and then `catchem2` over columns 1 to n; constituents back into the tracers; `ccpp_physics_timestep_final('all')` |
| end | `ccpp_physics_final('all')`, `ccpp_deallocate_dynamic_constituents`, `ccpp_context_destroy`, `ccpp_final` |

One PET's block is one call over all its columns, numbered `i + (j - 1) * nx`. No array is flipped: index 1 is the surface in MET, in the cap and in the schemes.

**The meteorology is not copied.** The host table's arrays are pointers, and each is associated with a MET array by rank remapping (`prsl(1:n, 1:nz) => s%pmid`), so a scheme reads MET's memory. Layer pressure, interface pressure and height, temperature, humidity, cloud fraction, surface pressure and skin temperature are the arrays MET already fills for its exports. The 18 arrays only the host needs (radians, the wrapped longitude, the surface fractions, friction velocity, roughness, the 10 m wind and the like) are filled from the same recipes that fill the cap's imports, by the NUOPC field name, once at start or each step. Fields that are zero in the analytic meteorology (rain, the two precipitation fluxes, the lake fraction) share one zero array per rank.

**The tracers are copied, as in the fork.** The framework owns the constituent array (`ccpp_constituents_array()`), so the host copies its tracers in before the groups run and back after. Tracer and constituent are matched by name (the constituent's diagnostic name) and the copy converts units: MET's aerosols are `ug/kg` and every CATChem constituent is `kg kg-1`. 14 of MET's 15 tracers have a constituent (`sphum` has none), and 9 of the 23 constituents have no MET tracer: the host does not touch them. Values below zero are set to zero on the way in, a constituent that is not finite stops the run by name, and one above 1e-2 kg/kg is warned about on stderr.

### The totals file and the comparison

With CHM in the run or as the host, MET records the global mass of each tracer after every step: the mass ratio times the layer's pressure thickness over g times the cell area, summed over the grid (`ESMF_VMAllFullReduce`), in kg. PET 0 writes `met_tracer_totals.yaml` at finalize in the layout of `met_import_totals.yaml` (category `tracers`, one stamp and one record per step).

`tools/check_tracer_totals.py --expected <file or run directory> --actual <the same>` compares two such files tracer by tracer and stamp by stamp. A difference is relative to the expected total, and absolute (`--atol`, kg) where the expected total is zero. It logs the largest difference of each tracer and exits 1 naming the tracer, the stamp and both totals where one is above `--rtol` (default `PROTOS_TRACER_TOTALS_RTOL`, 1e-6). Exit 2 is a usage error: different tracers or stamps, a file without the category, totals that are zero everywhere in the expected file (a comparison of nothing).

### What differs between the two pathways

The schemes are the same CATChem processes behind both entries; the drivers in front of them are not the same code. From a reading of `extern/CATChem/drivers/ccpp` and `drivers/nuopc` at `0eb52fe0` (only the land rule's effect was measured on its own, below):

| | NUOPC cap | CCPP drivers |
| --- | --- | --- |
| Order of the four | the config's `run_phases`: sea salt, settling, dry deposition, wet deposition | the suite's: sea salt, wet deposition, settling, dry deposition |
| Tracer state | the host's tracer field, aerosols converted between `ug/kg` and `kg/kg` by the cap | the framework's constituent array; since section 32, one conversion to CATChem's units per suite group and one write by the group's closing `catchem_apply_tendency` (before it: one import and one tendency per process, each applied by `catchem_apply_tendency`) |
| Below zero | not clamped | clamped at zero on import |
| Land or water | land where the land fraction is at or above the manifest's threshold | land where the land fraction or the leaf area index is above zero; sea ice where the ice fraction is above 0.5 |
| Air density, relative humidity for settling | computed in the cap | computed in each driver, with gas constants that differ by about 2 parts in 10,000 and another formula for settling's relative humidity |
| Inputs | 15 more than the four CCPP drivers take (mid-layer height, the winds aloft, 2 m temperature and humidity, the aerodynamic conductance and others) | several optional arguments of the drivers are not in their metadata, so no host can pass them (section 26, the validator's 38 warnings) |

**The land rule was the one that mattered.** MET's analytic land fraction is a sum of exponentials and is nowhere exactly zero, and its leaf area index is not zero over water either. Given those as they are, the CCPP dry deposition treated every ocean column as land: it removed 2.3% of the sea salt per step where the cap's removed 1.1%, and the totals were 39% apart after a day. FV3 gives exact zeros over the sea, so the host now does too: land fraction and leaf area index are zero where the cap's mask says water. The cap's inputs are unchanged.

**What the totals do not test.** Settling runs in both pathways (720 invocations in the CCPP run, one per PET and step) and changes nothing here: sea salt is emitted into the lowest layer, nothing mixes it upward in the analytic meteorology, and CATChem's settling keeps the column's mass (its own budget line reports `BOUNDARY_FLUX_MASS=0`; the largest change of a constituent it made in the day is 2.8e-14). Wet deposition also changes nothing, because the analytic rain is zero. So the comparison is of sea salt emission and dry deposition, with the other two called on the same state. A rung with a vertical profile and rain would be needed to compare those two.

### A shorter run: `--hours`

The day-long pair costs 18 minutes on the cloud builder's node, so `ci` runs the first two hours of it. `stage_wm_run --hours N` writes `run_hours: N` into the prototype block, and the driver stops the clock after N hours of the manifest's (`driver: run length 2 h (run_hours:) of the manifest's 24 h`). The manifest, the set and the data are untouched. Staging refuses an N above the manifest's `clock.duration_hours` (exit 1), and the driver refuses the key itself outside 1 to that number. `protos_rung_run(... HOURS <n>)` passes it.

### Tests

| Test | Label | What |
| --- | --- | --- |
| `gen_configs_met_catchem_removal`, `gen_configs_met_catchem_ccpp` | `ci` | the two sets from `data/C48_realistic/manifest.yaml` |
| `stage_`/`proto_`/`verify_met_catchem_removal`, `stage_`/`proto_`/`verify_met_catchem_ccpp` | `ci` | both runs for two hours: `completed 10 steps` |
| `log_met_catchem_ccpp` | `ci` | the driver's host line; on each of 6 PETs the removed exports with 1 kept, the host's start line (2304 columns, 127 layers, 23 species, 19 of 20 tracers since section 30's dust bins) and its stop line; both run phases entered from the bare `ATM` line; `seas3` growing; the totals file with one record per step; no `ERROR` |
| `met_catchem_ccpp_totals_match_the_cap` | `ci` | the comparison at `PROTOS_CCPP_TOTALS_RTOL` (6e-5, one decade above the day's measured 5.9e-6); 5 of 19 tracers are non-zero (19 since section 30's dust bins; this rung has no dust inputs, so dust stays zero) |
| `met_catchem_ccpp_totals_differ_at_zero_tolerance` | `ci` | failure case on the same two files: `--rtol 0` names a tracer, a stamp and both totals |
| `stage_`/`proto_met_catchem_ccpp_unknown_suite_fails`, `log_met_catchem_ccpp_unknown_suite` | `ci` | failure case: `ccpp_suite: met_catchem_ccpp_unknown` (staged with `--fault unknown_suite`) stops MET's initialization with the cap's `unknown suite` message and `(esmApp --ccpp-suites lists the suites compiled in)` |
| `stage_`/`proto_met_catchem_ccpp_bad_run_hours_fails`, `log_met_catchem_ccpp_bad_run_hours` | `ci` | failure case: `run_hours: 25` on a 24-hour clock (staged with `--fault run_hours`) is refused by the driver by name |
| `ccpp_suites_in_sync` | `ci` | `tools.ccpp_suite --check` |
| `esmapp_lists_ccpp_suites` | `ci` | now expects `ccpp.suite=met_catchem_ccpp groups=catchem1,catchem2` |
| the same five run, log and totals tests with `_day` in the name | `ccpp` | the whole day, 120 steps: `tools/ci.sh test ccpp` |

Removed: the four `forbid MET: no default run phase` lines of the `cece_met` and `cece_met_catchem` log checks. MET has a default phase now, so the message they forbade no longer exists.

New pytest files: `tools/tests/test_ccpp_suite.py`, `tools/tests/test_check_tracer_totals.py`. The staging tests cover the suite key, the optics tables (linked, and refused by name when one is missing), `--hours` and the two new faults; the ladder tests cover `ccpp_suite` (required with a `ccpp` process, refused without one, one process list per suite) and the ATM-only driver row.

### Usage errors and failures added

| Command | Message |
| --- | --- |
| ladder | `ccpp_suite is required with a process on the ccpp pathway`; `ccpp_suite <s> needs a process on the ccpp pathway`; `suite <s>: rung <a> runs ... and rung <b> runs ...; a suite is one list of processes` |
| `stage_wm_run` (exit 1) | `optics table <path> does not exist (processes.settling reads the tables of the science config's mie section; make_mock_data --profile realistic writes them)`; `--hours 25 is longer than the manifest's clock (24 hours)` |
| `stage_wm_run` (exit 2) | `fault unknown_suite needs a rung with a ccpp_suite`; `fault run_hours sets the run length; it does not take --hours` |
| `check_tracer_totals` (exit 2) | different tracers or stamps in the two files; no `tracers` category; totals zero everywhere in the expected file; a negative tolerance |
| `esmApp` | `MET: CCPP host: ccpp_host_init: ccpp_physics_suite_part_list: unknown suite: <s> (esmApp --ccpp-suites lists the suites compiled in)`; `driver: run_hours: <n> is not from 1 to the manifest's clock.duration_hours, <m>` |

One generator fix came with the production config: it names `simulation.emission_filename` whether or not `extemis` is on, and CATChem opens that file at initialization. A rung without `extemis` has no emission map, so the generator now drops the key for it.

### Running locally

The CCPP rung compiles and runs in the local image under Rosetta on the analytic grid with settling switched off, which is how the land rule was found. The mosaic grid and settling's optics tables are NetCDF, which Rosetta cannot read through the image's HDF5, so the registered tests run on the cloud builder. Generation, staging and the two failure cases run locally too, with a scratch directory mounted over `data`:

```bash
docker run --rm --platform linux/amd64 -v "$PWD":/repo:ro -v /tmp/protos-data:/repo/data -v protos-step2-build:/build ufs-chem-coupling-protos:dev bash -c 'cmake -S /repo -B /build/protos && cmake --build /build/protos -j8 && cd /build/protos && ctest -R "unknown_suite|bad_run_hours|ccpp_suites_in_sync|ccpp_probe|ccpp_capgen|superbuild|esmapp"'
```

### Measured (2026-12-22)

Cloud builder amd64 node unless noted; 6 PETs, C48, 127 levels, 720 s steps.

| Check | Result |
| --- | --- |
| `tools/ci.sh test ci` | **107 of 107 in 543.8 s** (11 min 55 s with the image build): the 89 of section 26 and 18 new; the only edit to an existing test is the removal of the four `forbid` lines |
| two hours, in `ci` | `proto_met_catchem_removal` 25.4 s, `proto_met_catchem_ccpp` 72.6 s; largest relative difference of the totals **2.800e-06** |
| the day (120 steps; run before the pair was split, as the `ccpp` label now registers it) | cap run 286.8 s, CCPP run 805.1 s; largest relative difference **5.938e-06**, at 2021-03-22T16:36, the same for all five sea salt bins (`seas1`: 1.053164637e+06 kg through the cap, 1.053158383e+06 kg through CCPP). The other 9 tracers are zero in both |
| the day without settling, local image under Rosetta, analytic grid | 5.921e-06: the same difference, so settling adds nothing to it |
| before the land rule was matched (local, no settling) | 3.864e-01 after the day: the CCPP run lost 2.32% of the sea salt per step, the cap run 1.11% |
| resident memory per PET, two-hour run, after initialization | cap run 229 MB, CCPP run 435 MB |
| resident memory per PET at the end, two hours / the day | cap run 398 MB / 781 MB (peak 551 / 935), CCPP run 503 MB / 887 MB (peak 766 / 1150) |
| output of the day's run in CTest's log | cap run 31,315 lines, CCPP run 63,921 |
| `uv run pytest tools/tests --cov` (this Mac) | 410 passed, 100% |
| `pre-commit run --all-files` and on the two untracked files (this Mac) | clean |
| local image (GCC 13, Rosetta): configure, build, `ctest -R "unknown_suite\|bad_run_hours\|ccpp_suites_in_sync"` with its fixtures | 10 of 10; `ctest -R "ccpp_probe\|ccpp_capgen\|superbuild\|esmapp"` 13 of 13 |

What the numbers say about the CCPP pathway as it is at `0eb52fe0`:

- **Time: 2.8 times the cap's** for the same four processes. Not profiled. From reading the drivers, each process imports the state and the meteorology into CATChem's context and exports a tendency, where the cap does that once per step; `catchem_ccpp`'s `timestep_final` also writes every diagnostic to stdout on every PET at every step, which is the doubled output.
- **Memory: about 106 MB more per PET at the end, 206 MB more after initialization.** The framework allocates two arrays of (columns, layers, constituents), the constituents and their tendencies (`ccpp_constituent_prop_mod.F90`): 2 x 2304 x 127 x 23 x 8 bytes = 108 MB. That is the copy the low-memory rule counts: two layer-thick sets of 23 per PET that the cap pathway does not have.
- **Both runs end the day about 385 MB per PET above where a two-hour run ends**, the cap run as much as the CCPP run, so the growth is not the host's. Not looked into here.
- **The fork's host converts no units** between FV3's tracers and the constituents (`CCPP_driver.F90` copies by name). The prototype's host does, because MET's aerosols are `ug/kg`.
- **The difference that is left, 5.9e-06, is not attributed.** The candidates are the rows of the table above other than the land rule, the drivers' constants first.

### Not run

- `tools/ci.sh test ccpp` under that label. The day-long pair was measured in the cloud run before the split; since then the driver gained the `run_hours:` key and the tests their `_day` names.
- An Intel build, the `c96`, `wm`, `profile` and `local` labels, Gaea C7.
- Settling and wet deposition are called but not exercised (above). Dust, the chemistry group and the emission scheme are steps 5 to 7.
- `NUOPC_IsAtTime` on MET's imports: this rung has none. It came with CECE's exports in step 4 (section 28).
- Nothing was pushed.

## 28. CATChem through CCPP, step 4: CECE before the atmosphere, every export hosted (issue #30, 2026-12-22)

Rung `cece_met_all` is the import side of the CCPP host on its own. CECE runs before the atmosphere, MET hosts all 33 exports of the realistic set by reference, and MET treats its coupler fields as UFSATM does. No CATChem is in the run: step 7 adds the CCPP emission scheme that reads these fields.

| | |
| --- | --- |
| Rung | `cece_met_all`: `ATM CECE`, `driver: atm_cece_first`, `category_defaults: tools/defaults/gen_configs_realistic.yaml`, `pathways: {}`, `hosted_imports: all`, `fv3_like: true` |
| Driver row | `atm_cece_first`, the second row for `ATM CECE`: template `ufs.configure.atm_cece_first.IN`, run sequence `CECE`, `CECE -> ATM`, `ATM phase1`, `ATM phase2` |
| Data | `data/C48_realistic`: 18 gridded categories, 33 exports, each 127 levels deep |
| Checks | `protos/cece_met_catchem_ccpp/CMakeLists.txt` (the directory of the second CCPP prototype; step 7 adds its runs) |
| Unchanged | `protos/cece_met` and the `cece_met` rung and its driver row |

### Generate, stage, run, check

```bash
uv run python -m tools.gen_configs --rung cece_met_all --manifest data/C48_realistic/manifest.yaml --out build/gen/cece_met_all_C48
```

```bash
uv run python -m tools.stage_wm_run --rung cece_met_all --set build/gen/cece_met_all_C48 --out build/run_all --manifest data/C48_realistic/manifest.yaml --pets 6
```

```bash
uv run python -m tools.check_conservation --expected data/C48_realistic/inventories/totals.yaml --run-dir build/run_all --all --streams build/gen/cece_met_all_C48/cece.yaml --rules tools/defaults/conservation_realistic.yaml --rtol 4e-5
```

The run is `mpirun -np 6 <build>/protos/met_catchem/esmApp` in the staged directory. Its `ufs.configure` ends with `met_fv3_like: true` and 33 rows of `met_hosted_imports::`, in the manifest's order.

### A second driver row for one component list

`ATM CECE` already had a row: the weather model's order, `ATM phase1`, `CECE`, `ATM phase2`, which rung `cece_met` runs. A host whose phase1 reads the emissions needs them before phase1. So a `drivers` row may carry a `name`, and a rung takes a named row with `driver:`. A component list keeps at most one row without a name, which its other rungs take as before. The new row's sequence has its own `CECE -> ATM` line; the driver adds that line only to a sequence without one (section 24) and here logs `driver: run sequence already has "CECE -> ATM"`.

### `hosted_imports: all`

The key takes a list of `<category>/<variable>` or the word `all`. With `all`, staging hosts every manifest variable the set's `cece.yaml` exports, in the manifest's order, and the generator treats every exported pair as hosted (so a `--cece-omit` of one is refused, as for a listed pair).

### MET as UFSATM treats its coupler fields

`fv3_like: true` (staged as `met_fv3_like: true`; a rung with a `ccpp_suite` has it without the key) changes two things in MET.

**Unconnected exports leave the state.** MET realizes an export only when a component takes it (`NUOPC_IsConnected`), as the FV3 cap's `realizeConnectedCplFields` does. In this run nothing takes MET's meteorology, so 42 of 43 exports are removed. The tracer field stays, as in section 27; it has no consumer here, so it is the one `ShareStatusField=not shared` line of the run.

**The imports are checked at phase1's time.** The phases, clocks and ownership the check rests on:

| | |
| --- | --- |
| Run phases | `phase1` and `phase2`, entered through `NUOPC_CompSetEntryPoint` with `phaseLabelList`; the default phase runs both |
| Specialization | `label_CheckImport` for the default phase and for `phase1` is MET's `CheckImport`; for `phase2` it is a no-op. UFSATM does the same (`ufsatm_cap.F90` at `88bf5f9`: `ufsatm_checkimport` for the default phase and `phase1`, `NUOPC_NoOp` for `phase2`) |
| What it checks | `NUOPC_IsAtTime(importState, currTime, count=, fieldList=)` (NUOPC reference 3.9.16): every import field carries the model clock's current time, the time phase1 starts at. NUOPC's own default for `label_CheckImport` is that same rule (reference 7.3.4); MET's version names the first field that fails |
| Why the imports are at that time | CECE's cap stamps its exports at the step's start (`extern/CECE/src/driver/nuopc/cece_cap.F90`, `NUOPC_SetTimestamp(exportState, g_step_start_time)`), and the connector carries the stamp. With `CECE`, `CECE -> ATM` ahead of `ATM phase1`, the imports are this step's |
| Ownership | CECE allocates the 33 fields; MET's are references to them (`TransferOfferGeomObject="cannot provide"`, `SharePolicyField="share"`), so there is one set |
| When it is off | Without `fv3_like` the check is a no-op, as before: beside CATChem's cap MET hosts CATChem's exports, which are stamped at the step's end and not marked updated at initialization |

One line per PET records the first passing check: `MET: imports checked at phase1's time, 33 at 2021-03-22T06:00:00`.

The failure case is staged with `--fault late_provider`, which moves `ATM phase1` ahead of `CECE`. The run stops in its first step with `MET: import extemis_anthro1_BC is not at phase1's time 2021-03-22T06:00:00 (0 import(s) are): the provider must run before `ATM phase1` and stamp its exports at the step start`.

### Conservation over every export: `check_conservation --all`

Until now the checker compared one variable where a coupling step coincides with an inventory record. That reaches 19 of the 33 exports on one stamp each (the daily ones, at 2021-03-23T00Z) and the 14 monthly ones not at all: none of their records falls inside the day.

`--all` compares every variable of every stream of `--streams` (the set's `cece.yaml`) at every record of MET's totals: 33 fields x 120 steps. The expected total at a step is the inventory records' totals blended the way CECE blends the fields, which `RecordAxis` in `tools/check_conservation.py` restates from `extern/CECE/src/driver/cece_time_indexing.cpp` (`decode_axis`, `find_bracket_impl`):

| Input | Rule |
| --- | --- |
| `tintalgo` (from `cece.yaml`) | `linear`: the two records whose valid times bracket the step, weighted by time. `nearest`: the record whose interval holds the step; a tie goes to the later record |
| `taxmode` (from `cece.yaml`) | `cycle`: the step is read in the files' year and the last record wraps to the first. `extend`: the end record is held. `limit`: a step outside the records is a usage error |
| `time_label` (from `--rules`) | `center` (default): a record is valid at its stamp. `start`: the stamp opens its interval (the calendar month for first-of-month stamps, else up to the next stamp) and the record is valid at the interval's middle |

The realistic files carry no time bounds, as the real ones do not, so CECE's `time_label: auto` decides what a stamp means from the stamps. The rules file says the same thing explicitly, and `test_the_realistic_rules_follow_the_realistic_manifest` holds it to the manifest: first-of-month stamps (`fengsha`) and midnight daily stamps (`anthro1`, `anthro2`, `ship`, `bio`) open their interval.

A one-level inventory against a 127-level export is compared at level 1, and the levels above must be exactly zero. A three-dimensional one (`gmi`) is compared on every level. A total that is not a number fails the field; the one-field mode had passed NaN silently (NaN compares false with every tolerance) and now fails it too.

`tools/defaults/conservation_realistic.yaml` (`--rules`) holds, per stream, `time_label`, the stream's own `rtol` with its `reason`, and `fill_cells`: variables whose files are NaN where their category is masked. The area sum of such a field is not a number, so it is not compared, and the check fails if it turns out to be one.

Measured on the cloud builder (2026-12-22), the largest error over the 120 steps:

| Streams | Mapping | Largest relative error | Tolerance |
| --- | --- | --- | --- |
| the 9 aviation streams (monthly, linear, cycled from 2010) | `consd` | 1.827e-05 to 2.081e-05 | `--rtol 4e-5` |
| `anthro1`, `anthro2`, `ship` (daily, nearest) | `consd` | 1.164e-05 to 1.513e-05 | `--rtol 4e-5` |
| `fire`, `bio` (daily, linear) | `consd` | 1.482e-05 to 1.514e-05 | `--rtol 4e-5` |
| `gmi` (`oh`, `h2o2`, `no3`; 127 levels) | `consd` | 7.140e-04, 1.789e-03, 7.231e-03 | 1.5e-2 |
| `dms` | `consd` | 3.001e-03 | 6e-3 |
| `fengsha` (`PC`) | `nn` | 5.199e-04 | 1.1e-3 |
| `dust` (`sep`, `uthres`) | `nn` | 1.791e-03, 1.849e-04 | 4e-3 |
| `dust` (`clayfrac`, `sandfrac`) | `nn` | not compared: NaN over the ocean, as in the real file | |

Two things this table shows:

- **The time rule is right for all 18 streams.** With a wrong `time_label` the error is of the order of the difference between two records: `fengsha` read as centred is 8% off.
- **`gmi` and `dms` conserve 50 to 350 times worse than the other conservative streams.** They are the two streams on pole-centred grids (144 x 91 and 360 x 181, coarsened by the mock's grid factor of 10) read without cell bounds (`geometry_reconstruction: rectilinear_midpoint`). For `gmi` the error is the same on all 127 levels of a variable and differs between variables, so it is horizontal. Whether CECE's reconstructed polar cells or the generator's clipped polar half cells account for it is not established; the tolerances are the measured values doubled, and the reason is in the rules file.

### Memory

The 33 exports are each 127 levels deep: 33 x 127 x 2304 columns x 8 bytes = 77.2 MB per PET. There is one set of them. CECE allocates it and MET holds references (33 `ShareStatusField=shared` lines), so hosting every export adds no copy in MET.

Thirty of the 33 are surface fields carried 127 levels deep, level 1 with zeros above: 30 x 126 x 2304 x 8 bytes = 69.7 MB per PET of zeros. Only `gmi`'s three variables use the depth. A thin (one-level) CECE export for surface fields is the follow-up that removes it.

A PET holds 276 MB after initialization and 565 MB when the day ends (the peak is the same figure). What the other 289 MB of the day's growth is was not looked into; CECE's readers are the candidate. For comparison, `cece_met` (one export, one level, analytic inventories) ends at 154 MB and `cece_met_catchem_realistic` (the same 33 exports with CATChem consuming them) at 828 MB. The registered ceiling is 700,000 KB at the end.

### Tests

| Test | Label | What it holds |
| --- | --- | --- |
| `gen_configs_cece_met_all`, `gen_configs_cece_met_all_cece_valid` | `ci` | the set from `data/C48_realistic/manifest.yaml`; CECE's validator on its `cece.yaml` |
| `stage_`/`proto_`/`verify_cece_met_all` | `ci` | the run for the day: `completed 120 steps` |
| `log_cece_met_all` | `ci` | the sequence's own connector line and none added; 33 distinct `MET: hosted import ... ShareStatusField=shared` and none not shared; on each of 6 PETs the removed exports with 1 kept and the import check with 33 at 2021-03-22T06:00:00; both phases entered at that time; resident memory per PET at the end under 700,000 KB plus the build's headroom; no `ERROR` |
| `log_cece_met_all_wrong_count_fails` | `ci` | failure case of the count rule on the same logs: `count 32` is refused with `33 distinct matches, expected 32` |
| `conservation_cece_met_all` | `ci` | `--all` at `PROTOS_CECE_MET_ALL_RTOL` (4e-5): `33 fields of 18 streams, 3960 records, 2 not compared (fill cells), all within tolerance` |
| `conservation_cece_met_all_tight_tolerance_fails` | `ci` | failure case on the same files: `--rtol 1e-9` names the 24 fields of the 13 streams without their own tolerance |
| `stage_`/`proto_cece_met_all_late_provider_fails`, `log_cece_met_all_late_provider` | `ci` | failure case of the time check (above) |

pytest (`tools/tests`): named drivers and `driver:`, `hosted_imports: all`, `fv3_like`, the template, staging of the rung and of the fault, `RecordAxis`, `--all` with its rules, usage errors and fill cells.

### Usage errors and failures added

| Where | Message |
| --- | --- |
| ladder | `drivers lists the components ATM CECE more than once without a name; name all but one row and let a rung pick it with \`driver:\`` |
| ladder | `drivers name atm_cece_first more than once` |
| ladder | `rung r: no driver named atm_first (drivers names atm_cece_first)` |
| ladder | `rung r: driver atm_cece_first is for the components ATM CECE, the rung has ATM CHM CECE` |
| ladder | `fv3_like needs ATM in components [...] (it is MET's switch)` |
| staging | `fault late_provider needs a run sequence that starts with CECE, not [...]` |
| driver | `driver: met_fv3_like: <word> is not true or false` |
| MET | `MET: import <name> is not at phase1's time <time> (<n> import(s) are): the provider must run before \`ATM phase1\` and stamp its exports at the step start` |
| `check_conservation --all` | `<cece.yaml>: no stream <name> (it has ...)`; `<totals> has no <category>/<variable>: every variable of every stream is checked`; `the rules name the streams ..., which <cece.yaml> does not have`; `the rules list <category>/<variable> under fill_cells, which is not a variable of the stream`; `<category>/<variable>: <n> expected levels but <m> actual levels`; `<time> is outside the records (...) of a stream with taxmode limit`; a rule with `rtol` and no `reason` |
| `check_conservation --all` (exit 1) | `<category>/<variable>: level <k> is not zero at <time>`; `<category>/<variable>: the total is not a number at <time> level <k>`; `<category>/<variable>: the rules list it under fill_cells, but its total is a number at <time>` |

### Measured (2026-12-22)

Cloud builder amd64 node unless noted; 6 PETs, C48, 127 levels, 720 s steps.

| Check | Result |
| --- | --- |
| `tools/ci.sh test ci` | **118 of 119 in 612.7 s** (12 min 59 s with the image build): the 107 of section 27 and 12 new. The one failure was the new `conservation_cece_met_all_tight_tolerance_fails`, whose expected count I had written as 23; the run names 24 fields (33 less the 9 of the streams with their own tolerance) |
| `tools/ci.sh test ci -R cece_met_all`, after correcting that count | **13 of 13 in 111.5 s** (2 min 19 s with the image build). The whole label was not rerun after this one-line change |
| `proto_cece_met_all` | 64.2 s for the day (64.2 to 65.1 s over four runs) |
| `conservation_cece_met_all` | `33 fields of 18 streams, 3960 records, 2 not compared (fill cells), all within tolerance`; 18 s, most of it reading the two YAML files |
| imports at phase1 | 33 of 33 at 2021-03-22T06:00:00 on each of 6 PETs |
| exports MET removed | 42 of 43 on each PET |
| `proto_cece_met_all_late_provider_fails` | stops in the first step, 1.1 s |
| resident memory per PET | 276 MB after initialization, 565 MB at the end, peak 565 MB (561,896 to 565,172 KB over four runs); virtual 2.18 GB |
| `uv run pytest tools/tests --cov` (this Mac) | 449 passed, 100% |
| `pre-commit run --all-files` and on the untracked files (this Mac) | clean |
| local image (GCC 13, Rosetta): configure, build, `ctest -R "gen_configs_cece_met_all\|stage_cece_met_all\|ccpp_suites_in_sync\|esmapp"` | 7 of 7 |
| cloud builder time used by this step | four runs, 19 minutes |

### Not run

- An Intel build, the `c96`, `wm`, `profile`, `ccpp` and `local` labels, Gaea C7.
- The run itself in the local image: the realistic inventories are NetCDF, which Rosetta cannot read through the image's HDF5. Generation, staging and the build were run there.
- The cause of the `gmi` and `dms` errors (above).
- Nothing was pushed.

## 29. CATChem through CCPP, step 5: the shared emission step (issue #30, 2026-12-22)

CATChem's emission step no longer lives in the NUOPC cap. It is one module of plain arrays that the cap calls now and the CCPP emission scheme of step 6 will call, and the cap reads an emission import where CECE wrote it instead of keeping its own copy. No prototype input, rung or tolerance changes: this step is a CATChem change (`extern/CATChem`, branch `feature/cece-coupling-ccpp`, commit `7153c0fd`) and the pin that follows it.

| | |
| --- | --- |
| Module | `extern/CATChem/drivers/shared/catchem_emis_apply_mod.F90` (module `catchem_emis_apply_mod`): no ESMF, no CCPP, no C binding |
| Built into | `catchem_utilities` (`src/external/CMakeLists.txt`), beside `catchem_emis_time_mod`, the other pure emission helper; `cc_nuopc`, `NUOPC_CATChem_cap`, CATChem's CCPP interface and the prototypes' `proto_ccpp` already link it |
| Unit test | `extern/CATChem/tests/test_emis_apply.f90` (`add_fortran_test(test_emis_apply)`) |
| Cap | `drivers/nuopc/catchem_emis_mod.F90`: `catchem_emis_apply` is the glue, `catchem_emis_copy_imports`, `distribute_emissions_vertical` and `apply_biomass_diurnal` are gone from it |
| Unchanged | every prototype file, rung, generated input and tolerance |

### The entry point

```fortran
call catchem_emis_apply_field(rule, ntarget, targets, ncol, nz, nlev, flux, delp, airden, dt, &
   hour, minute, second, ntrac, chem, work, rc, msg, pblh, lon, lat, rh, bb_factor)
```

| Argument | What it is |
| --- | --- |
| `rule` (`catchem_emis_rule_t`) | how the field is applied: `units`, `vertical_dist`, `apply_method`, `category_scale`, `global_scale`, `surface_only`, `reverse_vertical`, `diurnal_bb`, `use_oc_fbb`; `category` and `field` are for the messages |
| `targets(ntarget)` (`catchem_emis_target_t`) | the tracers the field maps to: `index` into `chem`'s last dimension, `scale`, `is_gas`, `mw`, `mie_name`, `name` |
| `flux(ncol, nlev)`, `intent(in)` | the field, read in place; `nlev` is the field's own level count, 1 or `nz` |
| `delp(ncol, nz)`, `airden(ncol, nz)`, `intent(in)` | layer pressure thickness and dry air density |
| `dt`; `hour`, `minute`, `second` | the step and the time of day as integers (the diurnal cycle) |
| `chem(ncol, nz, ntrac)`, `intent(inout)` | the tracers |
| `work(ncol, nz)` | the caller's scratch: the scaled, distributed flux of the field in hand |
| `rc`, `msg` | `CC_FAILURE` and the reason, with nothing written; or `CC_SUCCESS` and a warning the caller logs |
| `pblh`, `lon`, `lat`, `rh` (optional) | what a vertical distribution, the diurnal cycle and the limiter need; absent, that part is skipped as before |
| `bb_factor` (optional procedure) | the biomass-burning limiter, interface `catchem_emis_bb_factor_i` |

Level 1 is the surface for every array. Every real is `catchem_emis_kind` (8 bytes): the kind of the core's buffers, of an `ESMF_KIND_R8` import and of `kind_phys`.

What it does, in order: scale the flux into `work`; apply the diurnal cycle to the surface level; distribute a surface flux in the vertical; then, per target, clear the tracer for a `replace` rule and add (or set) the flux in the target's units. `catchem_emis_distribute_vertical` and `catchem_emis_biomass_diurnal` are public too and take the same plain arrays.

A field of one level and a surface category in an `nz`-level field give the same tracers bit for bit (the unit test compares them with `==`). The levels a surface flux never reaches are not visited: without a vertical distribution the conversion loop runs over level 1 only, where the cap looped over all `nz` levels of zeros for every mapped species.

### Three choices that differ from the task document

- **Explicit-shape arrays, not `flux(:,:)`.** The dummies are `flux(ncol, nlev)`, `chem(ncol, nz, ntrac)` and so on. A caller then passes a rank-3 block (`emission_data(:,:,:,1)`, an `nx` x `ny` x `nlev` import) as columns by sequence association, and no remapping pointer is needed inside the module.
- **The biomass-burning limiter stays in the cap, behind a procedure argument.** `compute_bb_emission_factor` calls the C++ core's optics tables (`run_emission_mie_factor`) and owns the cap's Mie handle. The module is in `catchem_utilities`, which CATChem's libraries link after the C++ core, so a call from it back into the core would depend on link order. The cap passes its routine as `bb_factor`; that routine now receives columns by levels, the layout the core reads, and no longer repacks the flux and the humidity.
- **The module is built into `catchem_utilities`, not into each driver.** One compile, one `.mod`, and the prototypes' host library (which compiles CATChem's CCPP drivers beside `cc_nuopc`) cannot get a second copy of the module.

### The cap reads imports in place

| Before | Now |
| --- | --- |
| `catchem_emis_init` allocates `emission_data(nx, ny, nz, 1)` for every field | the same, and `catchem_emis_bind_import` releases it for a field it binds |
| every step `catchem_emis_copy_imports` copies each import into `emission_data` (level 1 and zeros above for a surface category) | no copy: `import_cols`, the import's own memory as `nx*ny` by levels, is the `flux` argument |
| `catchem_emis_apply` copies `emission_data` into `emission_flux(nx, ny, nz)` and works there | `work(ncol, nz)` holds the scaled flux; for a surface field without a vertical distribution only its level 1 is written |
| the meteorology is converted with `real(f_airden, fp)` at each call | the state manager's buffers are passed as they are |
| one tracer pointer fetched per field and species | the tracer buffer (`ncol` x `nz` x species, one host array in the core) fetched once per category |
| an import must have `nz` levels | one level or `nz` |

An import-fed field has no `emission_data`. The two other readers of that array follow: the diagnostics writer (`catchem_emis_write_diagnostics`) writes an import-fed field from the import, and the dust static fields (`bind_static_field_data`, the `MET_CLAYFRAC`, `MET_SANDFRAC`, `MET_SSM`, `MET_RDRAG` and `MET_USTAR_THRESHOLD` targets) take the import's surface level. A file-fed category is untouched up to the call: its `emission_data` is the `flux` argument, with `surface_only` and `reverse_vertical` off because the readers have already done both.

`import_cols` is made at bind time with `c_f_pointer(c_loc(fptr(first element)), ..., [nx*ny, nl])`, after `is_contiguous(fptr)` is checked; an import that is not contiguous in memory is refused by name rather than copied.

### Memory and copies

What a levels-deep array per emission field costs on one PET at C48, 6 PETs, 127 levels: 2304 x 127 x 8 bytes = 2.3 MB.

| Per import-fed field | Before | Now |
| --- | --- | --- |
| for the whole run | `emission_data(nx, ny, nz, 1)`, allocated at initialization: one levels-deep copy | nothing: the import's own memory is read |
| per step, while its category is applied | `emission_flux(nx, ny, nz)`, a second levels-deep array, allocated and freed per field | `work(ncol, nz)`, allocated once per category and reused by its fields |
| copies of the field per step | two (import to `emission_data`, `emission_data` to `emission_flux`) | none; the scaled flux is written to `work`, level 1 only for a surface field without a vertical distribution |

The copy that lasted was the one made at initialization, not the per-step copy: `catchem_emis_init` sizes `emission_data` for every configured field before it is known which are imports. `catchem_emis_bind_import` now releases it (with `emission_data_model` and the two interpolation buffers) for a field it binds. Expected saving: 20 fields x 2.3 MB = 45,720 KB on the analytic set, 33 fields = 75,437 KB on the realistic set, half of each at 12 PETs. Measured below: 45,392 KB, 81,236 KB and 21,492 KB.

The memory ceiling of `cece_met_catchem` and its realistic run stays at 1,200,000 KB. The tracers are still CATChem's own copy of MET's (the cap's `chem_buffer`), and a file-fed category still holds its `emission_data`: neither is this step's subject.

### Tests

| Test | Where | What it holds |
| --- | --- | --- |
| `test_emis_apply` | CATChem, `add_fortran_test` | 11 groups on 3 columns and 4 levels of 50 m, hand-computed: a one-level field; the two scales; a surface category in an `nz`-level field equal to the one-level field bit for bit; a 3-D field and `reverse_vertical`; a gas and an aerosol target; `replace`; `mol/mol`, `1/cm3`, the DMS and fill-value guards, unknown units; `P100`, `P500`, `Ppbl`, `aviation_lto`, a missing PBLH, an unknown option; the diurnal cycle (flat above 50 degrees, afternoon peak in the tropics, daily mean kept); the limiter (applied to `oc`, not to `bc`; a failing one retains the emission); a field with 2 of 4 levels and a target outside the tracer array refused with nothing written |
| `nuopc_contract_valid` (`tests/nuopc_contract_harness.F90`) | CATChem | changed: an import with one level is accepted and read as one level; an import-fed field has no `emission_data`, and a value written through the ESMF pointer is seen through `import_cols`; `nz + 1` levels are still refused |
| the three prototypes | `tools/ci.sh test ci` | unchanged tests at unchanged tolerances |

### Messages

| Where | Message |
| --- | --- |
| cap, bind | `CATChem: emission import <name> has <n> levels on <nx>x<ny>, expected 1 or <nlev> on <nx>x<ny>` (was `expected <nlev>`) |
| cap, bind | `CATChem: emission import <name> is not contiguous in memory, so it cannot be read in place` |
| shared step (error) | `emission field <category>/<field> has <n> levels, expected 1 or <nz>` |
| shared step (error) | `emission target <species> of <category>/<field> has tracer index <i>, outside 1 to <ntrac>` |
| shared step (warning) | `Missing PBLH for vertical distribution`; `Unrecognized vertical_dist option: <option>; skipping vertical distribution`; `Unrecognized emission field units: <units>` (once per field, where the cap logged it per cell); `Mie fire limiter unavailable for target <species> (emission retained)` |

The cap logs an error or a warning of the shared step with the prefix `catchem_emis_apply: `.

### Measured (2026-12-22)

Cloud builder amd64 node unless noted; 6 PETs, C48, 127 levels, 720 s steps, the day (120 steps). "Step 4 pin" is the same checkout with `extern/CATChem` at `0eb52fe0` and nothing else changed, built and run for this comparison.

| Check | Result |
| --- | --- |
| `tools/ci.sh test ci`, step 5 before the bind-time release | **119 of 119 in 585.5 s** (13 min 5 s with the image build). No test, input or tolerance was edited. Also the first whole-label pass since section 28's one-line count fix |
| `tools/ci.sh test ci -R met_catchem`, the final tree | **55 of 55 in 448.8 s** (10 min 24 s with the image build) |
| `tools/ci.sh test ci -R met_catchem`, step 4 pin | 55 of 55 in 470.7 s |
| tracer totals, final tree against step 4 pin | `met_tracer_totals.yaml` **byte-identical in all 7 runs** (`cmp`): `met_catchem` at 6 and 12 PETs, its two-hour `removal` and `ccpp` runs, `cece_met_catchem` at 6 and 12 PETs and on the realistic set. 14 tracers, 120 output times (10 for the two-hour runs), 17 significant digits; all 14 are nonzero in the `cece_met_catchem` runs. The run before the bind-time release is byte-identical too |
| resident memory per PET at the end, `cece_met_catchem` realistic | step 4 pin 826,548 KB, now **745,312 KB** (-81,236); peak 879,040 to 797,892 KB |
| the same, analytic set | 617,928 to **572,536 KB** (-45,392); peak 681,696 to 634,156 KB; after initialization 327,592 to 283,148 KB |
| the same, analytic set, 12 PETs | 427,468 to 405,976 KB (-21,492) |
| the same, `met_catchem` (file-fed, no import) | 298,204 and 298,604 KB: unchanged |
| the same, step 5 before the bind-time release, realistic | 825,004 KB: the per-step copy alone saved nothing that lasts |
| run time, `proto_cece_met_catchem` | step 4 pin 90.9 s; step 5 84.3 and 84.0 s (two runs) |
| run time, `proto_cece_met_catchem_realistic` | 93.0 s; 82.7 and 82.9 s |
| run time, `proto_cece_met_catchem_np12` | 77.3 s; 71.6 and 71.6 s |
| run time, the runs without imports | `proto_met_catchem` 49.0 s and 48.9 s; `proto_met_catchem_ccpp` 67.6 s and 67.7 s: unchanged, so the builder's timing is steady enough to read the three lines above |
| CATChem's own tests, local image (GCC 13, Rosetta), CATChem configured with `CATCHEM_BUILD_TESTING=ON` | `ctest -R "test_emis_apply\|test_emis_time\|nuopc_contract\|nuopc_emis_source\|nuopc_diag\|nuopc_transform"` **14 of 14** |
| CATChem build, local image | exit 0 with `CATCHEM_WARNINGS_AS_ERRORS=ON`; `libcc_nuopc.a` has no `catchem_emis_copy_imports`, `libcatchem_utilities.a` has `catchem_emis_apply_field` |
| `test_emis_apply` alone, `gfortran -Wall -Wextra -fcheck=all` | red before the module existed (does not compile), then `All shared emission step tests passed!` |
| CATChem's pre-commit hooks on the 8 files (`uvx pre-commit run --files`) | clean, no file modified |
| `uv run pytest tools/tests --cov` (this Mac) | 449 passed, 100% |
| `pre-commit run --all-files` (this Mac) | clean |
| cloud builder time used by this step | three runs and three builds that failed within a minute, 36 minutes |

The realistic run's saving is 5.8 MB more than the 33 arrays; the rest is not attributed (the per-field `emission_flux` no longer allocated is the candidate).

To repeat the comparison: copy the checkout with `extern/CATChem` at the older commit, run the same `tools/ci.sh test ci -R met_catchem` there, and `cmp` the `met_tracer_totals.yaml` files under `build/ci-out/ci/build/protos/`. The image's CATChem build tree is a cache keyed on the toolchain, and `make` goes by file times: sources restored with their old times (`git archive | tar`) are not recompiled over a newer build, so `touch` the files that differ. A `git checkout` sets new times and has no such trouble.

### Not run

- **Run B on Gaea C7** (the assay's `baseline-comparison.csv` for `catchem_control`, this commit against step 1's): not runnable from here. The comparison above is its stand-in on the prototypes' own runs.
- CATChem's whole test suite: the 14 tests above are the ones that reach the emission code. The image builds CATChem with `CATCHEM_BUILD_TESTING=OFF`.
- An Intel build; `USE_REAL4` (the `#ifdef` branch of the cap's file-fed call compiles only there); the `c96`, `wm`, `profile`, `ccpp` and `local` labels.
- A point-source category (`catchem_emis_apply_points`): it is file-fed, was not moved, and no prototype has one.
- A profile: the run-time difference is read from CTest's wall times only.
- Nothing was pushed. `extern/CATChem` points at a commit that exists only in this checkout until `feature/cece-coupling-ccpp` is pushed to the fork.

## 30. CATChem through CCPP, steps 6 and 7: the emission scheme and the second prototype (issue #30, 2026-12-22)

CECE's emissions now reach CATChem with no CHM component. CATChem has a CCPP emission scheme that takes one argument from the host: a list of the emission fields another component provides. MET hosts CECE's exports by reference (section 28), fills the list once at initialization with a name, a level count and a pointer per export, and runs the suite; the scheme reads each field where CECE wrote it. Two rungs run this: `cece_met_catchem_ccpp` on the analytic inventories, compared with the cap's `cece_met_catchem`, and `catchem_ccpp_cece_control`, the production science config with all eight processes, checked in under `configs/wm`.

| | |
| --- | --- |
| CATChem commit | `fa5ed318` on `feature/cece-coupling-ccpp` (on GitHub since 2026-12-28) |
| Rungs | `cece_met_catchem_ccpp`, `catchem_ccpp_cece_control`: `ATM CECE`, driver row `atm_cece_first`, `hosted_imports: all` |
| Suites | `protos/ccpp/suites/suite_cece_met_catchem_ccpp.xml`, `suite_catchem_ccpp_cece_control.xml` (written by `python -m tools.ccpp_suite`) |
| Checked-in set | `configs/wm/catchem_ccpp_cece_control` (5 files; `update_wm_configs_catchem_ccpp_cece_control` refreshes it) |
| Tests | `protos/cece_met_catchem_ccpp/CMakeLists.txt` |

### Generate, stage, run, compare

```sh
uv run python -m tools.gen_configs --rung cece_met_catchem_ccpp --manifest data/C48/manifest.yaml --out build/gen/cece_met_catchem_ccpp_C48 --layout run-dir
uv run python -m tools.stage_wm_run --rung cece_met_catchem_ccpp --set build/gen/cece_met_catchem_ccpp_C48 --out run_ccpp --manifest data/C48/manifest.yaml --pets 6 --hours 2
(cd run_ccpp && mpirun -np 6 <build>/protos/met_catchem/esmApp ufs.configure)
uv run python -m tools.check_tracer_totals --expected run_cap --actual run_ccpp --rtol 2e-4
```

`run_cap` is rung `cece_met_catchem` staged the same way from `build/gen/C48`. The control rung is staged from its checked-in set: `--rung catchem_ccpp_cece_control --set configs/wm/catchem_ccpp_cece_control --manifest data/C48_realistic/manifest.yaml`.

```sh
tools/ci.sh test ci -R "cece_met_catchem_c[ac]p|catchem_ccpp_cece_control"   # both rungs, two hours each
tools/ci.sh test ccpp -R cece_met_catchem                                    # the analytic pair, the day
tools/ci.sh test wm -R catchem_ccpp_cece_control                             # the control rung, the day
```

### The list type and the scheme (CATChem)

```fortran
type catchem_emis_field_t
   character(len=64) :: name = ''                    ! extemis_<category>_<field>
   integer :: nlev = 0                               ! the field's own level count: 1, or the model's
   real(kind_phys), pointer :: data(:, :) => null()  ! the host's memory, columns by levels, level 1 the surface
end type
type catchem_emis_list_t                             ! CCPP type table: drivers/ccpp/catchem_emis_list.meta
   integer :: nfields = 0
   type(catchem_emis_field_t), allocatable :: fields(:)
end type
```

| File (`extern/CATChem/drivers/`) | What |
| --- | --- |
| `ccpp/catchem_emis_list.F90`, `.meta` | the two types, `catchem_emis_list_add` (the host's call: refuses an empty name, a duplicate, a null or empty pointer, memory that is not contiguous), `catchem_emis_list_find`, and `catchem_emis_list_apply_field`, which finds one configured field by name and passes the block's columns to step 5's `catchem_emis_apply_field` |
| `ccpp/catchem_emis_driver.F90`, `.meta` | scheme `catchem_emis_driver` (`_register`, `_init`, `_run`, `_final`). `_run` takes the constituents, layer pressure, temperature, humidity, interface pressure, boundary layer height, longitude, latitude, the clock as three integers, the block's first column and the list. It walks the emission map's active categories, applies each field to a staging copy of the constituents and stages the result as a tendency under the name `extemis`, which `catchem_apply_tendency` applies |
| `ccpp/catchem_emis_met.F90` | `catchem_emis_bind_met_targets`: a field the emission map sends to a meteorology target (`MET_CLAYFRAC`, `MET_SANDFRAC`, `MET_SSM`, `MET_RDRAG`, `MET_USTAR_THRESHOLD`) is bound to the dust process from the list, in place. The dust scheme calls it |
| `shared/catchem_emis_core_mod.F90` | what both drivers need from the C++ core for an emission step, moved out of the cap: the active categories and their rules, a field's target tracers, and the biomass-burning limiter with its optics tables. Built into the `CATChem` API library; the cap uses it too, so there is one copy |

How the host declares the argument (`protos/ccpp/proto_ccpp_data.meta`); the scheme's entry is the same with `intent = in`:

```ini
[ catchem_emis_fields ]
  standard_name = catchem_emission_field_list
  units = none
  dimensions = ()
  type = catchem_emis_list_t
```

The suite of the control rung, in order: group `catchem1` is `catchem_ccpp`, then the emission scheme, sea salt, dust, wet deposition, settling and dry deposition, then `catchem_apply_tendency`; group `catchem2` is `so4chem` and `carbchem`, then `catchem_apply_tendency`. (Until section 32 the closing scheme followed every process.) `tools/ccpp_suite.py` writes the scheme name `catchem_emis_driver` for the ladder's `extemis`.

What capgen (`b992db8`) required, found by running it: the type's table may sit in its own `.meta` file among the scheme files, and an argument of that type is passed like any other; every argument of a scheme must be in the host's metadata, the optional ones too; host and scheme must name each dimension alike. The type and argument tables follow the CCPP documentation's metadata rules ([`ccpp-table-properties` and `ccpp-arg-table`](https://github.com/NCAR/ccpp-doc/blob/a2f65334fda991fb7aa6a37716c003533529370e/CCPPtechnical/source/CompliantPhysicsParams.rst#L134-L376)), read from the rolling `main` snapshot and checked against the framework that is built.

### Changes to the other schemes

| Scheme | Change | Why |
| --- | --- | --- |
| dust | two arguments, `first_column` and the list; five inputs bound from the list | its clay and sand fractions, sediment supply, drag partition and threshold velocity are CECE exports |
| dust | its table gains `vegetation_area_fraction`, `leaf_area_index`, `surface_friction_velocity` and `surface_roughness_length` (cm, converted to m as the dry deposition scheme does) | the Fortran had these as optional arguments the table did not pass, so no host could: FENGSHA, the production dust scheme, stopped with `Process dust missing required field GVF` |
| dry deposition | `instantaneous_3d_cloud_fraction` on `adjusted_vertical_layer_dimension_for_radiation` | `so4chem`, `gaschem` and `photolysis` declare it so and the fork's `GFS_typedefs.meta` does too; with two names no host could serve one suite holding both |
| `so4chem`, `carbchem` | none | the task document planned the list argument for them. Their oxidants (`oh`, `h2o2`, `no3`) are tracers the emission scheme writes, so they read nothing from the list |

### MET as the host of the list

- `proto_ccpp_host` has `ccpp_host_add_emission_field(name, data, failure)` and `ccpp_host_emission_field_count()`. A field must cover the PET's columns and have one level or the model's.
- `proto_met` adds every hosted import in `DataInitialize`, after it has checked the field's share status: the field's own array is remapped to columns by levels with `c_f_pointer` (no copy) and must be one contiguous block of the PET's cells. One line per PET follows: `MET: CCPP emission list holds <n> fields, each the provider's storage (filled once; no copy in a step)`. The run phases never touch the list.
- Host variables added: `sea_land_ice_mask` (0 sea, 1 land, 2 sea ice where the sea part has any ice; dust and `so4chem` take it), `vegetation_area_fraction`, the dimension `adjusted_vertical_layer_dimension_for_radiation` (equal to the layer count) and the list. The host table has 51 variables and 5 dimensions.
- The ladder refuses `extemis: ccpp` without `CECE` in the components or without `hosted_imports: all`.

### Copies per step

At C48 on 6 PETs a PET has 2304 columns, 127 levels and 23 CATChem species: one levels-deep field is 2.3 MB, the whole tracer state 54 MB.

| | NUOPC cap (`cece_met_catchem`) | CCPP (`cece_met_catchem_ccpp`) |
| --- | --- | --- |
| An emission field | read where CECE wrote it (section 29) | read where CECE wrote it, through the list |
| Emission scratch | one `work(ncol, nz)` per category | the same |
| Tracers | the cap's own copy of MET's tracers for the whole run (`chem_buffer`) | per scheme and step, a staging copy of the constituents and a tendency of the same size, as every CATChem CCPP scheme makes; the emission scheme adds one such pair |
| Levels-deep emission arrays held | CECE's own, once | CECE's own, once |

The thin CECE export (one level for a surface field) is still a follow-up: the list and both drivers accept one level already.

### What differs between the two pathways' totals

The emission arithmetic is one routine behind both drivers, and the five aerosol tracers the emissions feed agree to rounding (largest relative difference 8e-16 over two hours, 7e-15 over the day). The gases do not, by two constants the drivers disagree on:

| Constant | Cap | CCPP conversion (`catchem_ccpp_conversion.F90`) | Effect |
| --- | --- | --- | --- |
| molar mass of dry air, between the host's kg/kg and CATChem's ppm | 28.9644 g/mol (`AIRMW`) | 28.9647 g/mol | 1.036e-5 on every gas an emission adds to: `so2`, `no3`, `h2o2` |
| gas constant of dry air, behind the dry density a number-concentration field (`1/cm3`) is converted with | 287.0 J/kg/K | 287.05 J/kg/K | 1.74e-4, less the line above: 1.640e-4 on `oh` (category `gmi`, `apply_method: replace`) |

Sea salt differs by 2.4e-7 over the two hours (section 27's pair, with dry deposition as well: 2.8e-6). The differences are constant factors: the day's are the two hours' to four digits. The registered tolerance is `PROTOS_CCPP_CECE_TOTALS_RTOL` = 2e-4: the two constants bound the difference at 1.75e-4. Both constants are CATChem's; aligning them is a CATChem change that would move every CCPP result.

### What the control rung does and does not test

- All eight processes run every step on every PET (60 invocations each in two hours), none reports an error on stdout, and the fire limiter's optics tables load through the scheme (`CATCHEM_EMISSION catchem_emis_init_mie: loaded 6 Mie optics tables for the BB emission limiter`, once per PET).
- Conservation holds over all 33 hosted imports at every step: the arrays the scheme reads are the ones MET totals.
- **Dust emits, and the two pathways agree on it.** The dust scheme changes its constituents in 50 of the 60 step lines (`dust_constituent_max_abs_delta` up to 149, a line the schemes write only with `CATCHEM_CCPP_DEBUG=1` since section 32; the 10 zero lines are PETs and steps without an emitting column), MET's `dust1` total grows, and the five bins agree with the cap's within 1.783e-4. This tests the numbers of the five inputs the scheme binds from the list (clay and sand fractions, sediment supply, drag partition, threshold velocity). It holds only because the mock was changed so the scheme can emit (section 15: the threshold velocity, the drag partition and the soil moisture are chosen values); before that change the flux was zero at every step and the run proved only that the inputs arrived. The amounts are not physical: every land cell with valid soil fractions erodes.
- **The totals are compared with the cap's control run**, tracer by tracer at every step (`wm_catchem_ccpp_cece_control_totals_match_the_cap`): the same science config, inventories and meteorology through `catchem_cece_control` and through this rung. 19 of 19 tracers are non-zero and within 3e-4. This is the only comparison that reaches dust, wet deposition and the two chemistry schemes. An earlier version of this section said the cap's control rung writes no totals file; that was wrong (MET writes the file in every run where CATChem runs; a stale output directory had been read).
- **What the differences are made of** (two hours): dust 1.783e-4, `so2` 9.094e-5, `so4` 6.412e-5, `no3` and `oh` 1.036e-5, `h2o2` 1.028e-5, sea salt and the carbon tracers 2.8e-6 to 2.9e-6. Three probe runs on the cloud builder (not registered, their edits reverted) took them apart:
  - **Two constants are the main cause.** CATChem's drivers disagree on dry air's gas constant (287.0 in `src/core/catchem_constants.hpp` and `src/process/catchem_bridge_utilities.F90`, 287.05 in `drivers/ccpp/catchem_ccpp_conversion.F90`) and its molar mass (28.9644 against 28.9647). With both set to the core's values in the CCPP conversion module: dust 3.075e-6, `so4` 3.285e-6, `no3` 0, `oh` 2.8e-16, `h2o2` 7.5e-9, sea salt 2.36e-7, carbon at most 1.8e-7, `so2` 3.482e-5. The analytic pair with the same two constants: every tracer at 1e-15 except `oh` 1.403e-6 and sea salt 2.446e-7 (unchanged).
  - **The `so2` and `so4` differences are one effect in the first step.** With the constants as they are, the first step turns 21 kt less SO2 into SO4 through CCPP (`so2` +21,240, `so4` -32,710, equal as sulfur within 3%), a relative 6.4e-5 of a conversion that is larger than what remains of `so2`; with the constants equal it is gone (`so4` 9e-7 in step 1).
  - **Process order is not the cause.** The pathways order the processes differently (the cap follows the config's `run_phases`: seasalt, dust, carbchem, settling, drydep, so4chem, wetdep; the suite runs seasalt, dust, wetdep, settling, drydep, so4chem, carbchem). The cap's set run in the suite's order changed `so2`, `so4`, dust, sea salt and the gases in no digit shown; only `oc2` (2.948e-6 to 3.118e-6) and `bc2` (2.777e-6 to 2.874e-6) moved.
  - **The water-vapour gas constant is not a pathway difference.** The CCPP conversion uses 461.5 and the core's constants file 461.0, but the cap's unit conversion (`src/core/catchem_unit_conversion.hpp`) uses 461.5 as well; setting the CCPP one to 461.0 made dust (1.435e-5) and the analytic `oh` (6.483e-6) worse.
  - **The moist-density factor is the dust remainder (probe of 2026-12-28).** The core's moist air density is `P/(Rd T (1 + (AIR_MW/H2O_MW - 1) q))` with 28.9644 and 18.016 (`src/core/catchem_state_manager.hpp`, factor 0.607704); the CCPP conversion's (`catchem_gfs_density_state`) is the same expression with `Rv/Rd - 1`, 0.607734 as it is and 0.608014 once only `Rd` is 287.0. With `Rv = Rd * 28.9644/18.016` as well, the control pair's dust is 2.3e-8, `h2o2` 1.5e-9, carbon at most 1.4e-7, and the analytic pair agrees to 1.2e-15 on every tracer but sea salt (2.446e-7) and `oh` (1.5e-9). `so2` (3.445e-5) and `so4` (3.5e-6) do not move.
  - **The `so2` remainder is in two processes.** With the three constants consistent, `so2` is higher through CCPP by 6.5e-6 after one step and 3.4e-5 after ten. Without `so4chem` in both pathways it is 1.862e-5 (and `so4` -5.0e-7, `h2o2` at rounding); without `so4chem` and `drydep` it is 9.5e-16. So about half comes from each, and nothing else touches `so2` differently. Without wet deposition nothing changes in any digit: MET's precipitation is zero on both pathways.
  - **Not found:** what differs inside those two processes. MET gives both pathways the same host values, so it is in CATChem's preparation of them. One candidate, read and not tested: the CCPP dry deposition driver derives its own surface mask (`drivers/ccpp/catchem_drydep.F90`: sea ice above one half, else land where there is land fraction or leaf area) where the cap takes the host's mask, and they differ on cells with a little sea ice. Also open: sea salt's 2.4e-7 (both pairs, there from the first step), `so4`'s 5e-7 without sulfate chemistry, and the carbon tracers' 1.4e-7.
- **The day's comparison (label `wm`, run 2026-12-28) holds at the two-hour tolerance**: largest 2.223e-4 (`so2`, at step 40), against `--rtol` 3e-4. `so2`'s relative difference is not monotonic: its burden swings between 2.0e9 and 1.1e10 kg over the day and the difference in kg grows steadily (2.1e4 to 1.2e6), so the ratio peaks where the burden is low (2.2e-4 at step 40, 2.0e-4 at step 120). Dust drifts from 1.75e-4 to 1.89e-4, the carbon tracers grow to 1.3e-5 to 1.6e-5, sea salt to 5.9e-6; `so4` (6.412e-5) and the oxidants (1.04e-5) have their largest value in the first step.

### More than one block per PET: refused by CATChem

The fork's host runs the CATChem groups once over all of an MPI task's columns (`ccpp/CCPP_driver.F90` of `bbakernoaa/fv3atm`, `e9ac760`: `lb=1, ub=GFS_control%ncols` for `catchem1` and `catchem2`, beside physics groups it runs chunk by chunk with `chunk_begin(nb)`, `chunk_end(nb)`), after rebuilding its interstitial "for the full domain". MET does the same. A blocked run shows it is a requirement: staged with `--ccpp-block-size 500`, MET calls each group's run phase once per block (`lb` and `ub` are the generated cap's `horizontal_loop_begin` and `horizontal_loop_end`, and the cap slices every argument `lb:ub`), and the run stops in step 1 on the first block:

```text
MET: CCPP host runs each group in 5 blocks of at most 500 columns
MET: CCPP host, step 1: ccpp_physics_run group catchem1, columns 1 to 500: CATChem's group exchange needs all of the context's columns in one call: the host passed 500 columns by 127 levels and the context holds 2304 by 127.
```

CATChem's CCPP context is created for all of a task's columns, and a suite group's exchange holds one state for all of them: `catchem_ccpp_group_state` (`extern/CATChem/drivers/ccpp/catchem_ccpp_adapter.F90`) refuses a host constituent array of another extent before it opens anything (section 32; before it the refusal came one call later, from `ccpp_context_stage_tendency`, as "CATChem context rejected the token-bound host tendency contribution"). So the `first_column` argument of the emission and dust schemes, which indexes the host's whole-PET list from a block's first column, is always 1 in a run; it is exercised only by CATChem's `test_emis_list`. Sources: the CCPP technical documentation on `lb` and `ub` and on blocking only the run phase (https://github.com/NCAR/ccpp-doc/blob/a2f65334fda991fb7aa6a37716c003533529370e/CCPPtechnical/source/HostSideCoding.rst#L319-L472, https://github.com/NCAR/ccpp-doc/blob/a2f65334fda991fb7aa6a37716c003533529370e/CCPPtechnical/source/CompliantPhysicsParams.rst#L696-L760).

### Tests

| Test | Label | What it holds |
| --- | --- | --- |
| `test_emis_list` (CATChem, with `CATCHEM_CCPP_TEST_STUBS=ON`) | CATChem's | on 3 columns and 4 levels: a one-level field and a field on every level each give the shared step's tracers bit for bit; the list points at the host's memory and does not write it; a block that starts at a later column gives its columns of the whole call; a duplicate name, a null pointer, memory that is not contiguous, a blank name, a field the host did not list and a block past the field's columns are refused by name |
| `gen_configs_cece_met_catchem_ccpp` | `ci` | the analytic set of the rung |
| `wm_configs_catchem_ccpp_cece_control_in_sync`, `_stale_copy_fails` | `ci` | the checked-in set is what the generator writes |
| `proto_cece_met_catchem_cap`, `proto_cece_met_catchem_ccpp` (each with `stage_`, `verify_`) | `ci` | the pair, two hours |
| `log_cece_met_catchem_ccpp` | `ci` | the driver hosts the suite; the template's own `CECE -> ATM`; 20 imports `ShareStatusField=shared`, none `not shared`; 6 list lines with 20 fields (one per PET, written only at initialization); 6 host start and stop lines; the imports at phase1's time; `so2` grows; no `ERROR`; memory under the ceiling |
| `stdout_cece_met_catchem_ccpp` | `ci` | no `CATChem ERROR`, no `CATCHEM_EMISSION warning` |
| `cece_met_catchem_ccpp_totals_match_the_cap`, `_totals_differ_at_zero_tolerance` | `ci` | 14 of 14 tracers non-zero and within 2e-4; at zero tolerance a tracer, a stamp and both totals are named |
| `proto_cece_met_catchem_ccpp_unhosted_import_fails`, `log_..._unhosted_import` | `ci` | the list's failure case: staged with `--fault unhosted_import`, the list holds 19 fields and the run stops in step 1 with `CATChem emission list has no field extemis_anthro_NO, which the emission configuration applies` |
| the pair with `_day`, `conservation_cece_met_catchem_ccpp_day` | `ccpp` | the day; `anthro/SO2` conserved at the hourly stamps |
| `proto_wm_catchem_ccpp_cece_control` with `stage_`, `verify_`, `exit_`, `stdout_`, `log_`, `conservation_` | `ci` | the control rung, two hours: exit status 0; 33 imports shared; 6 list lines with 33 fields; conservation of 33 fields of 18 streams; memory under the ceiling |
| the same with `_day` | `wm` | the day |
| `proto_wm_catchem_cece_control_cap` with `stage_`, `verify_`, `stdout_` | `ci` | the cap's control set (`configs/wm/catchem_cece_control`) for the same two hours, the expected side of the comparison |
| `wm_catchem_ccpp_cece_control_totals_match_the_cap`, `_totals_differ_at_zero_tolerance` | `ci` | 19 of 19 tracers non-zero and within `PROTOS_CCPP_CONTROL_TOTALS_RTOL` (3e-4); at zero tolerance the difference is named |
| the same two with `_day` | `wm` | the day, against `protos/cece_met_catchem`'s day run of the cap's set; **not run** |
| `log_wm_catchem_ccpp_cece_control` (extended) | `ci` | also: totals of 19 tracers, and `dust1` grows |
| `proto_cece_met_catchem_ccpp_blocks_fails` with `stage_`, `verify_`; `log_cece_met_catchem_ccpp_blocks` | `ci` | failure case: staged with `--ccpp-block-size 500`, each PET reports 5 blocks and the run stops in step 1 on columns 1 to 500 with CATChem's refusal; no later step is reached |
| `tools/tests` | pytest | 462 tests, 100% coverage: the two rungs, their set files and suites, the ladder's two refusals, the `unhosted_import` fault |

### Messages added

| Where | Message |
| --- | --- |
| ladder | `extemis on the ccpp pathway needs CECE in components [...]`; `extemis on the ccpp pathway needs hosted_imports: all` |
| staging | `fault unhosted_import needs a rung with extemis on the ccpp pathway`; `--ccpp-block-size needs a rung with a ccpp_suite` |
| driver | `driver: ccpp_block_size: <n> is negative, or no ccpp_suite: names a suite to block` |
| MET | `MET: CCPP host runs each group in <n> blocks of at most <b> columns` (only with `ccpp_block_size:`) |
| MET | `MET: hosted import <name> is not one contiguous block of <nx> x <ny> cells, so the CCPP host cannot read it in place` |
| host | `ccpp_host_add_emission_field: <name> has <n> columns, the host has <m>`; `... has <n> levels; expected 1 or <nlev>`; `... no suite is started on this process` |
| list | `CATChem emission list has no field <name>, which the emission configuration applies` (or `maps to <MET_...>`); `CATChem emission list: field <name> has <n> levels, expected 1 or <nz>`; `... is already in the list`; `... is not contiguous in memory, so it cannot be read in place` |
| scheme, stdout | `CATCHEM_EMISSION warning: <the shared step's warning>` (the first 20); `CATCHEM_EMISSION catchem_emis_init_mie: ...` |

A scheme's error reaches the PET log as `MET: CCPP host, step <n>: ccpp_physics_run group <group>, columns <lb> to <ub>: <message>` and stops the run.

### Measured (2026-12-22)

Cloud builder amd64 node unless noted; 6 PETs, C48, 127 levels, 720 s steps.

| Check | Result |
| --- | --- |
| `tools/ci.sh test ci`, the final tree | **142 of 142 in 791.2 s** (15 min 48 s with the image build): the 119 of section 29 and 23 new. No existing test's tolerance or input was edited. `met_tracer_totals.yaml` is byte-identical to section 29's in all 7 runs that existed then (`cmp`), so the cap's move to `catchem_emis_core_mod` and the dry deposition table's dimension changed no number |
| `tools/ci.sh test ci -R "cece_met_catchem_c[ac]p\|catchem_ccpp_cece_control"` | **26 of 26 in 208.5 s** (4 min 5 s with the image build) |
| the analytic pair, two hours (`ci`) | cap 9.2 s, CCPP 29.9 s; largest relative difference of the totals **1.640e-04** (`oh`, at 2021-03-22T07:36: 4.047446384e-02 through the cap, 4.048110134e-02 through CCPP); `so2`, `no3`, `h2o2` 1.036e-05; sea salt 2.446e-07; `so4`, `oc1`, `oc2`, `bc1`, `bc2` at most 8e-16; 14 of 14 tracers non-zero |
| the analytic pair, the day (`tools/ci.sh test ccpp -R cece_met_catchem`) | **14 of 14 in 465.0 s** (8 min 14 s with the image build): cap 86.4 s, CCPP 352.7 s; the same four differences to four digits (1.640e-04, 1.036e-05, 2.446e-07); the aerosols at most 7.1e-15; `anthro/SO2` conserved at the hourly stamps within 2e-6 |
| the control rung, two hours (`ci`) | 141.4 s; 60 invocations of each of the seven process schemes and 480 host updates (8 per PET and step); conservation of 33 fields of 18 streams, 330 records |
| the control rung, the day (`tools/ci.sh test wm -R catchem_ccpp_cece_control`) | **8 of 8 in 1748.2 s** (29 min 38 s with the image build): the run 1720.7 s, exit status 0; the cap's control run takes 336 s (section 16) |
| resident memory per PET, analytic rung | after initialization 482,296 KB; at the end 675,556 KB (two hours) and **678,084 KB** (the day); peak 906,488 KB. The cap's pair run: 281,440, **575,040** and 636,480 KB |
| the same, control rung | after initialization 647,644 KB; at the end 990,044 KB (two hours) and **1,397,396 KB** (the day); peak 1,655,480 KB. The cap's control run ends at 1.44 GB (section 16) |
| ceilings registered | 800,000 KB (analytic rung, both lengths); 1,150,000 KB (control, two hours); 1,700,000 KB (control, the day) |
| the list's failure case | the run stops in step 1 after 3.6 s; each PET's list holds 19 fields |
| the first run of the control rung, before the dust table had the FENGSHA inputs | stopped in step 1: `MET: CCPP host, step 1: ccpp_physics_run group catchem1: core_run_process [dust]: Process dust missing required field GVF` |
| capgen and the build, local image (GCC 13, Rosetta) | configure and build exit 0 with 3 suites: 22 cap and runtime files, 10 scheme sources, 6 dependencies; `esmApp --ccpp-suites` lists the three; the 13 suite, capgen, probe and set-sync tests pass |
| CATChem's own tests, local image, CATChem configured with `CATCHEM_BUILD_TESTING=ON`, `CATCHEM_CCPP_TEST_STUBS=ON` | `test_emis_list`, `test_emis_apply`, `test_emis_time_weight`, the NUOPC contract, source, transform and diagnostics tests: **15 of 15** (before the dust table's four inputs were added; that change is covered by the cloud runs) |
| CATChem's pre-commit hooks on the changed files | clean |
| `uv run pytest tools/tests --cov` (this Mac) | 462 passed, 100% |
| `pre-commit run --all-files` (this Mac) | clean |
| cloud builder time used by these two steps | five runs, 60 minutes (2, 4, 30, 8 and 16) |
| **after the control comparison and the dust change** | |
| the control pair before the mock change, two hours | 16 of 16; 14 of 14 tracers non-zero, largest difference 9.094e-05 (`so2`); `so4` 6.412e-05, `no3` and `oh` 1.036e-05, `h2o2` 1.028e-05, sea salt, `oc`, `bc` 2.8e-06 to 2.9e-06 |
| the same with the threshold and drag partition changed, soil moisture still 0.25 | dust zero in both pathways (`dust_constituent_max_abs_delta` 0 in all 60 lines): the moisture correction alone keeps every cell below its threshold |
| the same with soil moisture 0.05 (the final mock) | **16 of 16**; 19 of 19 tracers non-zero, largest difference **1.783e-04** (the five dust bins, identical to four digits); the other fourteen tracers unchanged to four digits. `dust1` after two hours: 1.295773e9 through the cap, 1.295542e9 through CCPP (MET's area-weighted sum) |
| `tools/ci.sh test ci`, the final tree | **148 of 148 in 859.3 s** (17 min 2 s with the image build): the 142 above and 6 new. Two existing specs were edited for the tracer count (`log_met_catchem_ccpp`: 19 of 20 host tracers, 19 totalled; `met_catchem_ccpp_totals_match_the_cap`: 5 of 19); no tolerance was edited |
| run times, two hours | the cap's control set 43.5 s; the CCPP control rung 144.6 s |
| resident memory per PET, control rung, two hours | at the end 1,003,972 KB (990,044 before the five dust tracers), peak 1,262,344 KB; under the 1,150,000 KB ceiling. The cap's set: 909,976 KB at the end, peak 1,067,564 KB |
| FENGSHA's condition emulated on the mock inputs (this Mac, Python) | at soil moisture 0.25 none of 50,609 cells with valid soil fractions emits; at 0.15, 8,790; at 0.10, 24,103; at 0.07, 45,635; at 0.05, all |
| `uv run pytest tools/tests --cov`, `pre-commit run --all-files` (this Mac), final tree | 462 passed, 100%; clean |
| cloud builder time used by the comparison and the dust change | four runs, 29 minutes (4, 4, 4 and 17) |
| **attribution probes and the blocked run (same day, later)** | |
| probe: the cap's control set in the suite's process order | 16 of 16; `so2` 9.094e-05, `so4` 6.412e-05, dust 1.783e-04, sea salt 2.800e-06 unchanged; `oc2` 3.118e-06, `bc2` 2.874e-06 |
| probe: molar mass and gas constant of dry air equal in `catchem_ccpp_conversion.F90` | control pair: largest 3.482e-05 (`so2`); dust 3.075e-06, `so4` 3.285e-06, `no3` 0, `oh` 2.8e-16. Analytic pair: largest 1.403e-06 (`oh`); sea salt 2.446e-07; the rest at most 1.0e-15 |
| probe: the water-vapour gas constant also 461.0 | control: dust 1.435e-05, `so2` 3.275e-05; analytic `oh` 6.483e-06: worse, so not a pathway difference |
| the blocked failure case, in the third probe's run (`tools/ci.sh test ci -R "catchem_cece_control_cap\|catchem_ccpp_cece_control\|cece_met_catchem_c[ac]p"`) | **36 of 36**, including `proto_cece_met_catchem_ccpp_blocks_fails` and its log check. That tree had the probe's three constants; the host, staging and test code were the committed ones |
| probe: both pathways without wet deposition | **did not start**: `session cannot start: prepaid build minutes limit of 873 reached` |
| local image (GCC 13, Rosetta), final tree | configure and build exit 0; the 15 suite, capgen, probe and set-sync tests pass; 152 tests under `ci` |
| `uv run pytest tools/tests --cov`, `pre-commit run --all-files` (this Mac), final tree | 463 passed, 100%; clean |
| cloud builder time used here | four runs, 19 minutes (4, 5, 5, 5), then the cap |
| **the labels on `55731c8`, cloud builder, 2026-12-28** | |
| `tools/ci.sh test ci` | **152 of 152 in 821.2 s** (16:27 with the image build); longest `proto_wm_catchem_ccpp_cece_control` 136.3 s |
| `tools/ci.sh test ccpp` | **26 of 26 in 1550.1 s** (26:17): `proto_met_catchem_ccpp_day` 801.7 s, `proto_cece_met_catchem_ccpp_day` 341.3 s, `proto_met_catchem_removal_day` 287.4 s, `proto_cece_met_catchem_cap_day` 84.4 s |
| the analytic pair over the day (in that run) | 14 of 14 non-zero, largest 1.640e-04 (`oh`); `so2`, `no3`, `h2o2` 1.036e-05; sea salt 2.446e-07; `so4`, `oc`, `bc` at most 7.1e-15; under `--rtol` 2e-4 |
| `tools/ci.sh test wm` | **18 of 18 in 2167.9 s** (36:38): the cap's day 480.0 s (336 s before the CATChem merge, the dust tracers and emitting dust; section 31 separates the merge's share), this rung's day 1657.7 s, its conservation check 18.2 s |
| the control pair over the day (in that run) | **19 of 19 non-zero, largest 2.223e-04** (`so2`); dust 1.891e-04; `so4` 6.412e-05; `oc2` 1.629e-05, `oc1` 1.459e-05, `bc2` 1.400e-05, `bc1` 1.293e-05; `no3`, `oh` 1.036e-05, `h2o2` 1.028e-05; sea salt 5.938e-06; under `--rtol` 3e-4 |
| resident memory per PET over the day | this rung: 1,413,772 KB at the end, peak 1,672,144 KB; the cap's set: 1,312,812 KB at the end, peak 1,470,332 KB |
| **attribution probes, 2026-12-28** (each `tools/ci.sh test ci -R ...` on temporary edits, reverted) | |
| two constants equal, no wet deposition in either pathway | 16 of 16; every difference as with wet deposition (`so2` 3.482e-05, `so4` 3.285e-06, dust 3.075e-06) |
| three constants consistent (`Rv = Rd * 28.9644/18.016`), both pairs | 36 of 36. Control: `so2` 3.445e-05, `so4` 3.526e-06, sea salt 2.456e-07, `oc1` 1.369e-07, dust 2.261e-08, `h2o2` 1.5e-09, `no3` 0, `oh` 2.8e-16. Analytic: sea salt 2.446e-07, `oh` 1.5e-09, the rest at most 1.2e-15 |
| the same, without `so4chem` in either pathway | 16 of 16; `so2` 1.862e-05, `so4` 5.0e-07, `h2o2` 3.4e-16, the rest unchanged |
| the same, without `so4chem` and `drydep` | 16 of 16; `so2` 9.5e-16, `so4` 5.0e-07, sea salt 2.446e-07, dust 2.041e-08 |
| cloud builder time used on 2026-12-28 | seven runs, 93 minutes (16, 26, 37, then probes of 3, 5, 3, 3) |

The control rung's day grows from 0.65 GB after initialization to 1.40 GB, as the cap's does (0.52 to 1.44 GB, measured 2026-11-10, before section 29's saving of 81 MB); the analytic rung does not grow after its second hour. The CCPP analytic run holds 103 MB more than the cap's at the end and peaks 270 MB higher. The staging copies of the copies-per-step table are the candidate; the difference was not attributed.

### Not run

- **An Intel build**, and Gaea C7 through ufs-chem-assay: the user's. The harness's adapter must initialize `extern/ccpp-framework`.
- CATChem's own CCPP library target with the test stubs (`CCPP_CATChem_interface`): it does not build upstream (`ccpp_host_constituents.mod` is missing); the new sources compile in it to objects and in the prototypes whole.
- A CATChem unit test of the scheme itself: `test_emis_list` covers the list module; the scheme is exercised by the prototypes' runs.
- The `c96`, `profile` and `local` labels.
- **What separates the pathways inside `so4chem` and `drydep`** (the `so2` remainder), and sea salt's 2.4e-7. Both are inside CATChem; the tolerances carry them.
- The registered tests have not run on a tree later than `55731c8`; the commit after it changes this runbook and a CMake comment only.
- Nothing was pushed. `extern/CATChem` points at `fa5ed318`, which exists only in this checkout until `feature/cece-coupling-ccpp` is pushed to the fork; the cloud image builds from the working tree, so the runs above do not need the push.

## 31. The step cost the merged CATChem added, and its fix (issue #30, 2026-12-28)

The runs through CATChem's NUOPC cap slowed at the commit that merged `bbakernoaa/CATChem@feat/catchem_ccpp` (section 25): `proto_met_catchem` from 30.3 s to 46.9 s on the cloud builder and from 13.2 s to 31.0 s on Gaea C7, with `proto_cece_met` (no CATChem) unchanged. The merge brought 366 commits, none on `ufs-community/CATChem` `develop`. No CCPP code runs in those rungs, so this is CATChem's core and any host that builds it pays: the weather model's `catchem_control` would, from the first commit that pins the merged CATChem (`feature/cece-nuopc` pins `9e8085c4`, before the merge).

| | |
| --- | --- |
| CATChem commits | `2dbe7e9a` (the fingerprints) and `9efd688c` (the CCPP drivers' loop order, below) on `feature/cece-coupling-ccpp` (local; not pushed) |
| Files | `src/core/catchem_execution_plan.{hpp,cpp}`, `src/core/catchem_core.cpp`, `tests/test_execution_plan.cpp`; `drivers/ccpp/catchem_ccpp_adapter.F90`, `drivers/ccpp/catchem_wetdep.F90` |

### The cause

`Core::execute_process` (`extern/CATChem/src/core/catchem_core.cpp`) ended every process of every step with `publish_products(..., input_fingerprint(index, state), input_field_fingerprints(index, state))`. Both arguments read every byte of every field the process declares as an input, with a byte-at-a-time FNV-1a loop (`hash_bytes` in `catchem_execution_plan.cpp`), and `input_fingerprint` calls `input_field_fingerprints` itself, so the inputs were read twice. `publish_products` stores the result only on the products a process declares. One process declares a product: photolysis (`photolysis_rate_*`). For every other process the two passes were thrown away. Sea salt, dry and wet deposition and the emission step declare the whole concentration array as an input: 32.8 MB per PET at C48 on six PETs with 14 tracers.

### The fix

`ExecutionPlan::publish_products(index, mechanism_identity, interval, import_generation, state)` is a new overload. It returns before reading anything when the process declares no product. Otherwise it reads the inputs once and combines the process fingerprint from the per-field ones (`input_fingerprint(index, fields)`, the second half of the old `input_fingerprint`). What is stored on a product is unchanged, so `product_is_current` and the consumer's check before a process runs behave as before. `Core::execute_process` calls the overload. `input_fingerprint_passes()` counts the passes, for the test.

No result changes: the fingerprints are bookkeeping. The `ci` label's comparisons of totals (cap against CCPP, restart against one run, PET counts) passed unchanged.

### Tests

| Test | Where | What it holds |
| --- | --- | --- |
| `test_execution_plan` (CATChem, `catchem_add_architecture_test`) | `extern/CATChem/tests/test_execution_plan.cpp` | publishing for a process without a product reads no input; for a process with one it reads them once; the stored per-field and combined fingerprints equal `input_field_fingerprints` and `input_fingerprint`; the product is current, and stale after an input changes. It reports through its exit status and not `assert`, which CATChem's `RelWithDebInfo` build removes (`-DNDEBUG`) |

Red first: with the overload written as the old call (always, twice) the test failed on the two pass counts and nothing else.

### Measured (2026-12-28)

| Check | Where | Result |
| --- | --- | --- |
| `test_execution_plan` before the fix | local image (GCC 13, Rosetta), CATChem built with `CATCHEM_BUILD_TESTING=ON` | exit 1: `a process without products reads no input to publish`, `a process with a product reads its inputs once, not twice` |
| `test_execution_plan` after | the same | exit 0 |
| CATChem's whole suite, `ctest` in `/opt/catchem/build` | the same | all but two pass. `test_ccpp_context` opens `context_init_failure.yml` for writing in the source tree, which is mounted read-only here. `test_fetch_deps` fails on `test_musica_rows_are_the_pins_of_the_musica_submodule`: the MUSICA pin table against the submodule's pins (section 25; the pin is `develop`'s by decision). Neither touches this change |
| CATChem's pre-commit hooks on the four files (clang-format, codespell, whitespace) | local | pass |
| `tools/ci.sh test ci` with the fix | cloud builder (GCC 13) | **152 of 152 in 740.7 s** (15:30 with the image build); 821.2 s before |

Run times on the cloud builder, seconds, one run each (the spread between runs is not measured):

| Test | before the merge | merged (`55731c8`) | with the fix |
| --- | --- | --- | --- |
| `proto_met_catchem` (sea salt, 6 PETs) | 30.3 | 49.1 | 34.7 |
| `proto_met_catchem_np12` | | 28.6 | 21.1 |
| `proto_met_catchem_removal` | | 24.7 | 18.5 |
| `proto_cece_met_catchem` | 72.3 | 84.2 | 69.5 |
| `proto_cece_met_catchem_np12` | | 71.7 | 64.3 |
| `proto_cece_met_catchem_realistic` | | 85.3 | 69.8 |
| `proto_wm_catchem_cece_control_cap` (eight processes, the cap) | | 42.4 | 32.2 |
| `proto_wm_catchem_ccpp_cece_control` (the same through CCPP) | | 136.3 | 128.5 |
| `proto_met_catchem_ccpp` | | 67.4 | 63.6 |
| `proto_cece_met_catchem_ccpp` | | 28.3 | 28.0 |
| `proto_cece_met` (no CATChem) | 12.2 | 12.1 | 12.6 |

The fix returns 14 of the 19 s the merge added to `proto_met_catchem`. The 4 s left are not attributed; the derived-field routines' per-cell validation with a host/device sync each (`catchem_state_manager.hpp`), also new in the merge, is the candidate.

### CCPP against the cap: the profile

The CCPP control rung was four times the cap's after the fingerprint fix (128.5 s against 32.2 s) for the same eight processes. A `gprof` profile of the two pathways says where: not in the science, and not in the prototype host.

The pair profiled is `met_catchem_removal` (cap) and `met_catchem_ccpp`, without settling (its optics tables are NetCDF), on the analytic grid, 40 steps, 6 PETs, in the local image under Rosetta. CPU seconds summed over the six PETs:

| | Cap | CCPP | CCPP with `9efd688c` |
| --- | --- | --- | --- |
| the processes themselves (`Core::execute_process`) | 110.9 | 110.6 | 110.0 |
| `catchem_ccpp_stage_tendency`: convert every constituent back to host units (`catchem_ccpp_convert_to_host`), difference it into a tendency, hand it to the context | | 99.5 | 54.7 |
| `catchem_ccpp_gather`: convert every constituent of every cell to CATChem's units | | 48.1 | 41.2 |
| `catchem_apply_tendency_run`: the second scheme, which validates the tendency and adds it | | 44.8 | 45.8 |
| the wet deposition driver's `interpolate_flux_to_interfaces` | | 15.5 | 7.0 |
| the rest (the cap's field transforms; the drivers' own code, the context's staging copy, the density state) | about 15 | about 22 | about 22 |
| total in the model's advance | 125.7 | 340.8 | 281.5 |
| wall time of the run | 27 s | 79 s | 65 s |

Each scheme call converts all mapped constituents (23 here) in every cell to CATChem's units, runs one process, converts all of them back, takes the difference as a tendency, and a second scheme adds it. The conversions call a module procedure per cell and constituent (4.8e9 calls in this run), and each stage checks every value and copies the arrays: `ccpp_context_apply_tendency` alone passes over the tendency seven times. The cap converts once per step for all processes together.

`gprof` names two of these wrongly, because the routines have local symbols: its `catchem_wetdep_driver_MOD_bind_2d` is `interpolate_flux_to_interfaces`, and its `catchem_wetdep_driver_register` is the adapter's `convert_dry_mass_ratio_to_host` (`nm -n` on the executable shows the neighbours).

### What `9efd688c` changes

Memory order only, so no value changes:

- `catchem_ccpp_gather`, `catchem_ccpp_convert_to_host` and `catchem_ccpp_stage_tendency` looped over levels inside columns. The arrays are (column, level, constituent), so each step of the inner loop was one whole level apart in memory. The three loops are interchanged; each cell is still converted on its own.
- `interpolate_flux_to_interfaces` searched a column's levels once per interface in the host's arrays, with the same stride. It copies one column into contiguous storage and runs the same search and arithmetic on it.

| Check | Where | Result |
| --- | --- | --- |
| `met_tracer_totals.yaml` of the profiled run, before and after | local image | identical byte for byte (`cmp`) |
| the interpolation before and after on 2304 random columns of 127 levels: increasing, reversed, centres on interfaces, non-monotonic | local image, a scratch program (not a registered test: the routine is private to the driver, and MET's precipitation is zero, so no registered run exercises it with a flux) | every value and flag equal bit for bit; 35 ms to 14 ms a call |
| `tools/ci.sh test ci -R "met_catchem_ccpp\|met_catchem_removal\|cece_met_catchem_c[ac]p\|catchem_ccpp_cece_control\|catchem_cece_control"` | cloud builder (GCC 13) | **55 of 55 in 288.2 s** (5:45 with the image build), the three comparisons of totals among them |

Run times on the cloud builder, seconds, one run each:

| Test | with `2dbe7e9a` | with `9efd688c` |
| --- | --- | --- |
| `proto_met_catchem_removal` (cap) | 18.5 | 18.5 |
| `proto_met_catchem_ccpp` | 63.6 | 54.9 |
| `proto_cece_met_catchem_ccpp` | 28.0 | 23.8 |
| `proto_wm_catchem_cece_control_cap` (cap) | 32.2 | 31.5 |
| `proto_wm_catchem_ccpp_cece_control` | 128.5 | 112.3 |

The control rung through CCPP is still 3.6 times the cap's. What is left is the design of the round trip, per process: three conversions of every constituent, the per-cell procedure calls, and the validation passes. Converting once per group of schemes and not once per scheme would divide that by the number of processes, and would change rounding (each process's result is clamped and rounded to host units before the next one today), so it is a change for CATChem's CCPP authors and not made here. (It was made after all, by a decision of 2026-12-28: section 32.)

### Profiling locally

The image has `gprof`. A second build tree with `-pg` in a volume of its own leaves the working trees alone; CATChem's archives are static, so its code is sampled, and each rank writes `gmon.<pid>` with `GMON_OUT_PREFIX`:

```bash
docker run --rm --platform linux/amd64 -v "$PWD":/repo:ro -v protos-prof:/prof -e CATCHEM_ROOT=/prof/catchem ufs-chem-coupling-protos:dev bash -c 'cmake -S /repo/extern/CATChem -B /prof/catchem/build -G "Unix Makefiles" -DCMAKE_BUILD_TYPE=RelWithDebInfo -DCATCHEM_BUILD_NUOPC=ON -DCATCHEM_BUILD_TESTING=OFF -DCATCHEM_ENABLE_KOKKOS=ON -DCATCHEM_BUILD_MUSICA=OFF -DCATCHEM_USE_SYSTEM_YAML_CPP=ON -DCMAKE_CXX_FLAGS=-pg -DCMAKE_C_FLAGS=-pg -DCMAKE_Fortran_FLAGS=-pg && cmake --build /prof/catchem/build -j12 && cmake -S /repo -B /prof/protos -DCATCHEM_ROOT=/prof/catchem -DPROTOS_CATCHEM_SOURCE_DIR=/repo/extern/CATChem -DCMAKE_BUILD_TYPE=RelWithDebInfo -DCMAKE_CXX_FLAGS=-pg -DCMAKE_C_FLAGS=-pg -DCMAKE_Fortran_FLAGS=-pg -DCMAKE_EXE_LINKER_FLAGS=-pg && cmake --build /prof/protos -j12'
```

Then, in the same container layout: `make_mock_data --resolution C48 --out /prof/data/C48`, `gen_configs` and `stage_wm_run --grid-source analytic --hours 8` for the two rungs with a copy of the ladder whose `settling` is `'off'` (`--ladder`), `GMON_OUT_PREFIX=gmon mpiexec -n 6 -x GMON_OUT_PREFIX /prof/protos/protos/met_catchem/esmApp ufs.configure` in each run directory, and `gprof -b -q /prof/protos/protos/met_catchem/esmApp gmon.*`. Time spent in shared libraries (libc's `memcpy`, ESMF) is not sampled. The volume `protos-prof` is left on this machine.

### Not run

- Gaea C7 with either commit, and the `wm` and `ccpp` labels' day runs (the cap's day was 480.0 s with the merged CATChem, the CCPP day 1657.7 s).
- The whole `ci` label with `9efd688c` (55 of its 152 tests ran).
- A profile on the cloud builder or with Intel; the shares above are Rosetta's.
- The weather model with any merged CATChem.

## 32. CATChem through CCPP: one unit conversion per suite group (issue #30, 2026-12-28)

Section 31 left the eight-process control rung through CCPP at 3.6 times the cap's time and named the cause: every scheme converted every constituent to CATChem's units and back, differenced the result into a tendency, and a second scheme added it. The decision of 2026-12-28 was to restructure CATChem's CCPP drivers on `benkozi/CATChem` `feature/cece-coupling-ccpp`, and that bit-for-bit agreement with the earlier CCPP results is not required. This section is what was done.

| | |
| --- | --- |
| CATChem commit | `d2ac06e1` on `feature/cece-coupling-ccpp` (local; not pushed), on top of section 31's `9efd688c` |
| Prototype commit | the one that carries this section (local; not pushed) |
| CATChem files | `docs/developer-guide/integration/ccpp.md`, `src/api/CATChem_CCPP_Context.F90` (the group's state in the registry), `drivers/ccpp/catchem_ccpp_context.F90`, `catchem_ccpp_adapter.F90`, `catchem_ccpp_conversion.F90` (one constant made public), `catchem_ccpp_lifecycle.F90`, `catchem_apply_tendency.F90`, `catchem_emis_driver.F90`, `catchem_photolysis.F90`, the eight process drivers, `tests/test_ccpp_group_exchange.F90` (new), `tests/test_ccpp_context.F90`, `tests/CMakeLists.txt`, `tests/ccpp-scm/run_case.py`, `tests/ccpp-scm/README.md` |
| Prototype files | `tools/ccpp_suite.py`, `tools/tests/test_ccpp_suite.py`, the three `protos/ccpp/suites/suite_*.xml`, `protos/cece_met_catchem_ccpp/CMakeLists.txt` (the block refusal's message), `tools/defaults/ladder.yaml` (a comment), this file |

### The exchange, before and now

| | Before (section 31) | Now |
| --- | --- | --- |
| Host units to CATChem's | every process scheme, all mapped constituents in every cell | the first process scheme of a suite group, once |
| What a process runs on | its own converted copy | the group's state in CATChem's context, as the processes before it left it |
| CATChem's units back to the host's | every process scheme, all constituents in every cell, then differenced into a tendency and staged in the context | the group's closing scheme, once, and only the cells a process changed |
| Writing the host | `catchem_apply_tendency` after every process: validate the staged tendency, add it | `catchem_apply_tendency` once at the end of the group: write the converted value, add the increment to the host's tendency array |
| Levels-deep copies of the tracer state per scheme | four (the staging array, its copy for the difference, the converted candidate, the context's tendency) | none; per group one (the baseline the closing scheme compares against) and the four densities |
| Rounding | each process's result clamped at zero and rounded to host units before the next process | once per group |

This mirrors the cap, which converts once per step for all processes together.

The routines are `catchem_ccpp_group_state` and `catchem_ccpp_group_publish` in `drivers/ccpp/catchem_ccpp_adapter.F90`. The first is called by every process scheme where `catchem_ccpp_gather` was. In a group's first call it gathers the host's mapped constituents into the context's working buffer, copies that to the baseline, keeps the four air densities the conversion used and a 64-bit checksum of the mapped host values, and returns a pointer to the working buffer. In every later call of the group it returns the same pointer and gathers nothing. The second is called by the closing scheme. It refuses a host whose checksum changed, converts every cell whose working value differs from the baseline into a spare buffer of the context while checking it (finite, not negative, convertible, representable in the host's kind, and so is the tendency it adds to), and only when every cell has passed writes the host: the cell gets the converted value and the host's tendency array gains the difference. A cell no process changed is not written and keeps its bits, which a round trip through CATChem's units would not give. The registry (`src/api/CATChem_CCPP_Context.F90`) holds whether a group is open, for which interval token, the checksum and the densities: `ccpp_context_group_begin`, `_group_end`, `_group_is_open`, `_group_buffers`.

`catchem_ccpp_stage_tendency`, `catchem_ccpp_apply_tendency` and `catchem_ccpp_cancel_tendency` are gone from the adapter. The registry's exchange and tendency routines they called are kept (`test_ccpp_context` exercises them); no driver calls them now.

### The suites

No scheme was added, removed or renamed, and no `.meta` file changed. What changed is where `catchem_apply_tendency` stands: once, as the last scheme of each group that holds a process, and not after every process. `tools/ccpp_suite.py` writes that (`CLOSING_SCHEME`; a group without a process gets none), and the three checked-in suites are regenerated:

```
catchem1: catchem_ccpp, catchem_emis_driver, catchem_seasalt_driver, catchem_dust_driver, catchem_wetdep_driver, catchem_settling_driver, catchem_drydep_driver, catchem_apply_tendency
catchem2: catchem_so4chem_driver, catchem_carbchem_driver, catchem_apply_tendency
```

(the control suite; `suite_met_catchem_ccpp.xml` and `suite_cece_met_catchem_ccpp.xml` are the same shape with fewer processes).

**A suite in the old layout still runs.** With `catchem_apply_tendency` after every process, each closing call ends the group the process before it opened, and the next process opens another: one conversion each way per process, the changed cells only. That is the layout of the fork's fv3atm suites (`bbakernoaa/fv3atm@e9ac760`, `ccpp/suites/suite_CATChem_EmissionRemoval.xml` and `suite_CATChem_EmissionChemistryRemoval.xml`) and of CATChem's own `tests/ccpp/suites/*.xml`, which are not edited here. They need no change to keep working, and get the larger saving when their closing scheme is moved to the end of each group. A closing scheme that finds no group open does nothing.

**Nothing else may write the tracers inside a CATChem group.** Read for this change: the groups `catchem1` and `catchem2` hold only CATChem schemes in the three prototype suites (the generator writes nothing else into them) and in the fork's two fv3atm suites at `e9ac760` (read through the GitHub API, 2026-12-28). It is also enforced and not only read: the closing scheme refuses a host whose mapped constituents changed since the group's first scheme, and publishes nothing.

### One deviation from the decision's wording

The decision has the group's opening `catchem_ccpp` scheme gather the constituents. `catchem_ccpp` has no run phase (its entry points are `timestep_init` and `timestep_final`) and stands in `catchem1` only, so it cannot open `catchem2`'s exchange, and the densities the conversion needs are arguments of the process schemes, not of `catchem_ccpp`. The group therefore opens in the first process scheme that runs in it. The effect is the one decided: one conversion per group.

### What is refused, by name

| Case | Message (start) | Where |
| --- | --- | --- |
| the host hands a group a block of the context's columns | `CATChem's group exchange needs all of the context's columns in one call: the host passed N columns by M levels and the context holds ...` | `catchem_ccpp_group_state`, before anything opens. Registered: `proto_cece_met_catchem_ccpp_blocks_fails`, `log_cece_met_catchem_ccpp_blocks` (section 30) |
| the mapped host constituents changed between a group's first scheme and its closing scheme | `CATChem's host constituents changed between the group's first scheme and its closing scheme; ... Nothing was published.` | `catchem_ccpp_group_publish`; the group is discarded. `test_ccpp_group_exchange` |
| a process left a negative or nonfinite value, or one that does not convert or fit the host's kind | `CATChem output contains a negative value: <species>` and its neighbours | `catchem_ccpp_group_publish`, first pass; the host is untouched. `test_ccpp_group_exchange` |
| a group ran process schemes and the suite has no closing scheme after them | `CATChem could not close the host interval: a suite group ran process schemes without catchem_apply_tendency after them ...` | `catchem_ccpp_timestep_final`; the registry refuses to close an interval over an open group. The registry's refusal is in `test_ccpp_context` and `test_ccpp_group_exchange`; no registered run reaches the lifecycle scheme's message |
| a group opened outside an interval, or with another interval's token | `CATChem cannot open a group exchange: ...` | `catchem_ccpp_group_state`. `test_ccpp_group_exchange`, `test_ccpp_context` |

Photolysis changes no constituent, so it never opens a group (`join_only`): inside an open group it reads the group's state, otherwise it gathers into an array of its own, as before. `suite_CATChem_Photolysis.xml` has no closing scheme and needs none.

### What changes for a host

- **Results, at rounding level.** There is no clamp at zero and no rounding to host units between the processes of a group. Measured below: 2.1e-15 on the totals of the profiled run.
- **A negative mapped host value no longer stops the run.** `catchem_ccpp_stage_tendency` aborted with "CATChem before-state contains a negative mapped concentration". The gather takes a negative host value as zero, as it always did (FV3's transport leaves small negatives), and now a cell no process changes keeps its host value, negative or not; a cell a process changes is written from the clamped state. A negative or nonfinite result of a process still fails the publication. This is a default the user may overturn.
- **The host's tendency array** gains one increment per group and not one per process; with the old layout, one per process as before.
- **stdout.** `CATCHEM_HOST_UPDATE` and `CATCHEM_HOST_STATE_APPLIED MAXABS_INCREMENT=` are written once per publication, so once per group. The per-process lines `CATCHEM_SIGNAL name=<process>_constituent_max_abs_delta` are written only with the debug switch. Sections 29 and 30 quote them from runs before this change.

### The debug switch

`CATCHEM_CCPP_DEBUG=1` in the environment (read once; `catchem_ccpp_debug()`), off by default, turns on what costs a pass or a copy per process: the scan of a process's whole result for nonfinite values, naming the process (without it the closing scheme finds the value and names the species); the checksum of the host at every scheme of a group and not only at its closing; and the `<process>_constituent_max_abs_delta` signal, which needs a copy of the state. CATChem's single-column harness reads those signals, so `tests/ccpp-scm/run_case.py` sets the switch. The host field checks at binding (`catchem_ccpp_bind_met_*`) are always on and are one pass each where they were two.

### The gather's conversion in the loop

After the restructure the gather was still the largest piece of the exchange in the profile (12.7 of 144.6 CPU seconds), 7.3 of it in calls of a module procedure per cell and constituent. `catchem_ccpp_host_to_dry` converts one constituent in one loop with the species' branch taken once, in the order of operations of `catchem_gas_mass_ratio_to_dry_ppmv`, `catchem_host_ppmv_to_dry` and `catchem_aerosol_mass_ratio_to_dry_ug_kg`, so a converted layer has their bits. It reports nothing about a value that does not convert: it declines the whole constituent, and the gather then converts it one value at a time, as before, to name the value. `M_DRY_AIR_KG_MOL` in `catchem_ccpp_conversion.F90` is public for it. The publication's conversion is not inlined: it runs on changed cells only (2.6e6 calls in the profiled run, 2.5 CPU seconds).

### Tests

| Test | Where | What it holds |
| --- | --- | --- |
| `test_ccpp_group_exchange` (new; labels `ccpp`, `context`, `dataflow`) | `extern/CATChem/tests/test_ccpp_group_exchange.F90`, built with `CATCHEM_CCPP_TEST_STUBS=ON` from the test and the adapter's three sources | no group outside an interval; a closing call without a group does nothing; a block of the columns is refused by name and opens nothing; the first call's state is `catchem_ccpp_gather`'s bit for bit; the second call returns the same storage and does not gather again; the interval does not close over an open group; the publication writes changed cells equal to `catchem_ccpp_convert_to_host`, the tendency gains the increment, and every other cell keeps its bits (a negative one and an unmapped tracer among them); a host changed inside the group is refused and not written, and the group is discarded; a negative result fails the whole publication; the interval closes afterwards. For the in-loop conversion: the bits of the checked per-value conversion for gases and aerosols, mass ratio and mole fraction, dry, moist and total-condensate bases; and a constituent with an overflowing or infinite value, a zero or negative density, a zero molar mass or an unknown basis or amount type is declined. It reports through its exit status |
| `test_ccpp_context` (cases added) | `extern/CATChem/tests/test_ccpp_context.F90` | the registry's group lifecycle: begin outside an interval and with a wrong token are pending; open, join, is-open; the buffers' shape; the interval does not close over an open group; end with another token is pending; a second group in one interval; a stale handle |
| `tools/tests/test_ccpp_suite.py` | prototypes | a group's process schemes are followed by one closing scheme, last; a group without a process has none; the generated text of the removal suite |
| `ccpp_suites_in_sync`, `log_cece_met_catchem_ccpp_blocks`, the three `*_totals_match_the_cap` and `*_differ_at_zero_tolerance` | prototypes, CTest | the checked-in suites are the generator's; the block refusal's new message is in the PET log; the totals against the cap at the tolerances of sections 27 and 30 |

Red first: `test_ccpp_group_exchange` did not compile before the routines existed (`catchem_ccpp_group_state`, then `catchem_ccpp_host_to_dry`, not found in the module), and `test_ccpp_suite.py` failed four cases before the generator changed. The registry's cases were written after its code; they and the rest were checked by breaking the code in a scratch copy, one fault at a time:

| Fault | Fails with |
| --- | --- |
| the publication writes every cell | `cells no process changed keep their bits`, `and their tendency` |
| no checksum refusal | `a host changed inside the group is refused`, `and is not written` |
| every call gathers | `and without gathering again` |
| the registry closes an interval over an open group | `the interval does not close over an open group` (`test_ccpp_context`) |
| the gas factor of the in-loop conversion computed once (`M_dry/M*1e6`) | `the loop gives the bits of the checked conversion` |
| the in-loop conversion does not notice an overflow | `a layer with a value that does not convert is refused` |
| it does not check the densities | the same, on the negative density (a case added because the first version of the test passed this fault) |
| it does not take negative host values as zero | `the loop gives the bits of the checked conversion` |

### Measured (2026-12-28)

| Check | Where | Result |
| --- | --- | --- |
| `test_ccpp_group_exchange`, `test_ccpp_context` | local image (GCC 13, Rosetta), a copy of the CATChem tree built with `CATCHEM_BUILD_TESTING=ON CATCHEM_BUILD_CCPP=ON CATCHEM_CCPP_TEST_STUBS=ON` | pass |
| CATChem `ctest -R "ccpp\|context\|emis"` in that build | the same | 18 of 22 pass; 4 not run: `test_ccpp_restart_capability`, `test_ccpp_layout`, `test_ccpp_property_mapping`, `test_ccpp_integration` link `CCPP_CATChem_interface`, which does not build with the test stubs upstream of this change (`ccpp_host_constituents.mod` is not provided, and the stubs' `const_index` is a function where the scheme calls a subroutine). `test_ccpp_property_mapping` built from the adapter's sources in a scratch copy passes |
| CATChem's whole suite in that build, before the in-loop conversion | the same | all pass but those four and `test_fetch_deps` (the MUSICA pin table, section 31) |
| CATChem's pre-commit hooks on the changed files (whitespace, end of file, `findent`, `gersemi`, codespell) | local | pass |
| `uv run pytest -q` | local | 464 passed, coverage gate 100% |
| the profiled run with `CATCHEM_CCPP_DEBUG=1` | local image | 720 `<process>_constituent_max_abs_delta` lines (240 each for sea salt, dry and wet deposition), none without the switch; `met_tracer_totals.yaml` byte for byte the run's without it; 35 s against 29 s |
| `met_tracer_totals.yaml` of the profiled run against section 31's | local image | largest relative difference 2.1e-15 (`seas4`); against the cap's 4.096e-6 (`seas2`), as before |
| the same, before and after the in-loop conversion | local image | identical byte for byte (`cmp`) |
| `tools/ci.sh test ci` | cloud builder (GCC 13) | **152 of 152 in 597.1 s** (12:55 with the image build); 740.7 s in section 31 |
| `tools/ci.sh test wm` (the control pair over the day, 120 steps) | cloud builder | **18 of 18 in 933.0 s** (16:05 with the image build); 2168 s in section 30's run. `proto_wm_catchem_ccpp_cece_control_day` **544.9 s** (1657.7 s then), the cap's `proto_wm_catchem_cece_control` 357.4 s (480.0 s then, before section 31's fingerprint fix): 1.52 times the cap's, from 3.5. The day's totals against the cap: largest 2.223e-04 (`so2`), dust 1.891e-04, `so4` 6.412e-05, as in section 30. Resident memory at the end 1,417,556 KB on PET 0 (1,397,396 then; ceiling 1,700,000), the cap's 1,311,616 KB |
| `tools/ci.sh test ci -R "cece_met_catchem_ccpp\|ccpp_suite"`, after the block refusal's message was moved to a buffer of its own | cloud builder | 21 of 21, `log_cece_met_catchem_ccpp_blocks` among them; the image layers were cached, so the `wm` run above was built from the same CATChem sources |

Run times on the cloud builder, seconds, one run each (two hours, 10 steps):

| Test | section 31 (`9efd688c`) | now | the cap, now |
| --- | --- | --- | --- |
| `proto_met_catchem_ccpp` (four processes) | 54.9 | **23.5** | 18.4 (`proto_met_catchem_removal`) |
| `proto_cece_met_catchem_ccpp` (emissions and sea salt) | 23.8 | **10.1** | 7.7 (`proto_cece_met_catchem_cap`) |
| `proto_wm_catchem_ccpp_cece_control` (eight processes) | 112.3 | **43.3** | 32.0 (`proto_wm_catchem_cece_control_cap`) |

The control rung through CCPP is 1.36 times the cap's, from 3.6 times. The decision's rough estimate was 45 s.

**The comparisons against the cap did not move.** The decision expected the differences to shrink. Over the two hours they are, to the four digits printed, what sections 27 and 30 measured: 2.800e-06 (sea salt, `met_catchem_ccpp`), 1.640e-04 (`oh`, `cece_met_catchem_ccpp`), 1.783e-04 (dust, the control pair; `so2` 9.094e-05, `so4` 6.412e-05). So the per-process rounding was never a visible part of them, which agrees with section 30's attribution to the three dry-air definitions, and the tolerances stay where they were (`PROTOS_CCPP_TOTALS_RTOL` 6e-5, `PROTOS_CCPP_CECE_TOTALS_RTOL` 2e-4, `PROTOS_CCPP_CONTROL_TOTALS_RTOL` 3e-4).

### Gaea C7 (Intel oneAPI 2025.3.1), 2026-12-28

ufs-chem-assay, graph run `01MAZ7GP3YJBCASARZR6NX01JK` (prototypes `94f2972`, a fresh root and clone; test job 269351426), against graph run `01MAYXDTKF6VMX92DFZ1K3KFYZ` (`fe32ef4`, before sections 31 and 32). `pytest` 464 passed, `ctest -L '^(ci|c96)$'` 169 of 169 in 845.6 s. Seconds, one run each:

| Test | `fe32ef4` | `94f2972` | the cap, `94f2972` |
| --- | --- | --- | --- |
| `proto_met_catchem_ccpp` | 35.5 | **10.8** | 10.0 (`proto_met_catchem_removal`) |
| `proto_cece_met_catchem_ccpp` | 16.8 | **8.2** | 7.2 (`proto_cece_met_catchem_cap`) |
| `proto_wm_catchem_ccpp_cece_control` | 68.5 | **25.3** | 21.8 (`proto_wm_catchem_cece_control_cap`) |

The control rung through CCPP is 1.16 times the cap's with Intel (1.36 with GCC on the cloud builder), from 2.5. The totals against the cap are the earlier C7 run's digit for digit. The CCPP rungs end with about 210 MB less resident memory per PET (1,085,212 KB and 764,232 KB largest). Section 20's table has the row.

### The profile after it

Section 31's pair and method (`met_catchem_ccpp` without settling, the analytic grid, 40 steps, 6 PETs, the local image under Rosetta), CPU seconds summed over the six PETs:

| | Cap | CCPP, section 31 | group exchange | and the in-loop gather |
| --- | --- | --- | --- | --- |
| the processes themselves (`Core::execute_process`) | 110.9 | 110.0 | 109.0 | 105.6 |
| host units to CATChem's (`catchem_ccpp_gather`; now inside `catchem_ccpp_group_state`, with the baseline copy and the checksum) | | 41.2 | 12.7 | 3.1 |
| back to host units and the tendency (`catchem_ccpp_stage_tendency`) | | 54.7 | | |
| the closing scheme (`catchem_apply_tendency_run`; now the conversion of changed cells and the write) | | 45.8 | 6.0 | 6.1 |
| the wet deposition driver's `interpolate_flux_to_interfaces` | | 7.0 | 6.8 | 6.7 |
| total in the model's advance | 125.7 | 281.5 | 144.6 | 128.8 |
| wall time of the run | 27 s | 65 s | 33 s | 29 s |

Conversion calls per run: 4.8e9 before, 1.6e9 after the restructure (240 gathers), 2.6e6 with the in-loop gather (the publication's changed cells). `gprof` shows the adapter's `canonical_to_host_value` as `write_met_ledger_end`, a neighbouring local symbol.

### What is left of the gap

On the cloud builder the control rung through CCPP takes 4.4 s a step against the cap's 3.0 s (PET 0's log timestamps, steps 1 to 10, the run before the in-loop gather). The local profile has 23 CPU seconds outside the processes where the cap has 15. The named pieces: the wet deposition driver's flux interpolation (6.7), the closing scheme (6.1), the group's opening (3.1, of it 1.7 the baseline copy and the checksum), `catchem_ccpp_timestep_final` (2.3), and `catchem_gfs_density_state` (1.3), which every process scheme computes and only a group's first one uses. Not measured: the CCPP run's stdout (every process writes its diagnostics per PET and step), the framework's own constituent copies, and the control rung's dust and chemistry schemes, which the profiled pair does not run.

### Not run

- The `ccpp` label's day run of the analytic pair with this change, and the `ccpp` and `wm` labels on Gaea C7. (Gaea C7 with Intel ran `ci` and `c96` afterwards: below.)
- Any run after two comment-and-documentation edits made last (`catchem_emis_driver.F90`'s header, `docs/developer-guide/integration/ccpp.md`); the hooks ran on them.
- CATChem's single-column harness (`tests/ccpp-scm`, needs CCPP-SCM): `run_case.py` and its README are edited and not executed. Its suites keep the old layout, which the tests above cover through the adapter and not through a suite.
- The fork's fv3atm host with this CATChem. Its suites were read, not run.
- A registered run that reaches the lifecycle scheme's message for a group without a closing scheme, or the closing scheme's refusals through a suite.
- A profile of the control pair: it reads NetCDF, so it needs the cloud builder, where `esmApp` is not exported.
