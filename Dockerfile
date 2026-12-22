# syntax=docker/dockerfile:1
# One image for everything: the spack base (ESMF 8.9.1, OpenMPI, netCDF, yaml-cpp), the Python tooling,
# a shared Kokkos, ESMF-enabled CECE and CATChem built from the submodules, and the prototype sources.
# Stages form a DAG: python, kokkos, cece and catchem all derive from base (the two models take the shared
# Kokkos from the kokkos stage) and only final depends on all of them, so a change to one piece rebuilds
# that piece alone. The two models are built by the superbuild (superbuild/CMakeLists.txt), one target per
# stage: an edit to it is an edit to their recipe and rebuilds both. CI and tools/ci.sh bind-mount the live
# checkout at /repo and run there; /opt/protos/src is a convenience copy.
#
#   BUILDX_BUILDER=cloud-bkrlps-cece-builder docker compose build
#   docker compose run --rm ci sh -c 'cmake -S . -B build && cmake --build build && ctest --test-dir build -L ci'
ARG BASE_IMAGE=noaaepic/ufschem-spack-base-ubuntu-gcc-13-dev:latest
ARG UV_VERSION=0.10.7
ARG KOKKOS_VERSION=5.1.1

FROM ghcr.io/astral-sh/uv:${UV_VERSION} AS uv

# ---------------------------------------------------------------------------------------------------
FROM ${BASE_IMAGE} AS base
SHELL ["/bin/bash", "-o", "pipefail", "-c"]

# The spack environment view. The base image activates it only in interactive shells (~/.bashrc);
# every CI command runs non-interactively, so the paths are set here, explicitly.
ENV SPACK_VIEW=/opt/ufschem/spack-stack/spack/var/spack/environments/ufschem/.spack-env/view
ENV ESMFMKFILE=${SPACK_VIEW}/lib/esmf.mk \
    PATH=${SPACK_VIEW}/bin:${PATH} \
    CMAKE_PREFIX_PATH=${SPACK_VIEW} \
    PKG_CONFIG_PATH=${SPACK_VIEW}/lib/pkgconfig \
    LD_LIBRARY_PATH=${SPACK_VIEW}/lib

# MPI as root, oversubscribed: for every mpirun in the container (CECE's own tests, ad-hoc runs) ...
ENV OMPI_ALLOW_RUN_AS_ROOT=1 \
    OMPI_ALLOW_RUN_AS_ROOT_CONFIRM=1 \
    OMPI_MCA_rmaps_base_oversubscribe=1
# ... and for CTest: the top-level CMakeLists.txt copies this into MPIEXEC_PREFLAGS when that is empty,
# so `cmake -S . -B build` needs no flags inside the container and stays clean on a host without it.
ENV PROTOS_MPIEXEC_PREFLAGS="--allow-run-as-root;--oversubscribe"

# uv, with the venv outside any bind mount. UV_PYTHON pins the image's interpreter (3.12.3), so no
# managed-interpreter download; PRE_COMMIT_HOME keeps the isolated hook environments in the image.
COPY --from=uv /uv /uvx /usr/local/bin/
ENV UV_PROJECT_ENVIRONMENT=/opt/venv \
    PRE_COMMIT_HOME=/opt/pre-commit \
    UV_LINK_MODE=copy \
    UV_PYTHON=/usr/bin/python3

# ---------------------------------------------------------------------------------------------------
# Python tooling: keyed on the three files only. The throwaway `git init` satisfies pre-commit's
# in-a-repo requirement while the hook environments (pre-commit-hooks, conventional-pre-commit) bake.
FROM base AS python
WORKDIR /opt/protos-tooling
COPY pyproject.toml uv.lock .pre-commit-config.yaml ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-install-project
RUN --mount=type=cache,target=/root/.cache/uv \
    git init -q . \
    && uv run --no-sync pre-commit install-hooks \
    && rm -rf .git

# ---------------------------------------------------------------------------------------------------
# One Kokkos for both models (the base image ships none). CECE would otherwise FetchContent its own on
# every rebuild, and CATChem, once CATCHEM_ENABLE_KOKKOS is turned on, must link the same Kokkos as CECE.
# Shared libraries, so that it is one Kokkos per process as well: with archives, CECE's shared libraries each
# embedded a copy and esmApp pulled another through CATChem's link set, Kokkos's globals were destroyed twice and
# every prototype run aborted at process exit (2026-11-30 to 2026-12-08; runbook).
FROM base AS kokkos
ARG KOKKOS_VERSION
RUN curl -fsSL "https://github.com/kokkos/kokkos/releases/download/${KOKKOS_VERSION}/kokkos-${KOKKOS_VERSION}.tar.gz" \
      | tar -xz -C /tmp \
    && cmake -S "/tmp/kokkos-${KOKKOS_VERSION}" -B /tmp/kokkos-build -G Ninja \
      -DCMAKE_BUILD_TYPE=Release \
      -DCMAKE_INSTALL_PREFIX=/opt/kokkos \
      -DCMAKE_CXX_STANDARD=20 \
      -DCMAKE_POSITION_INDEPENDENT_CODE=ON \
      -DBUILD_SHARED_LIBS=ON \
      -DKokkos_ENABLE_SERIAL=ON \
      -DKokkos_ENABLE_OPENMP=ON \
    && cmake --build /tmp/kokkos-build -j"$(nproc)" \
    && cmake --install /tmp/kokkos-build \
    && rm -rf /tmp/kokkos-*

# ---------------------------------------------------------------------------------------------------
# Kokkos Tools (the space-time-stack and kernel-timer connectors) for the `profile` label: built only with
# --build-arg KOKKOS_TOOLS=on (tools/ci.sh test profile passes it), otherwise /opt/kokkos-tools/lib is empty
# and the image is unchanged. Nothing links them: Kokkos loads a tool at run time from KOKKOS_TOOLS_LIBS.
FROM base AS kokkos-tools
ARG KOKKOS_TOOLS=off
ARG KOKKOS_TOOLS_VERSION=5.2.0
COPY --from=kokkos /opt/kokkos /opt/kokkos
RUN mkdir -p /opt/kokkos-tools/lib \
    && if [ "${KOKKOS_TOOLS}" = on ]; then \
         curl -fsSL "https://github.com/kokkos/kokkos-tools/archive/refs/tags/${KOKKOS_TOOLS_VERSION}.tar.gz" \
           | tar -xz -C /tmp \
         && cmake -S "/tmp/kokkos-tools-${KOKKOS_TOOLS_VERSION}" -B /tmp/kokkos-tools-build -G Ninja \
           -DCMAKE_BUILD_TYPE=Release -DKokkos_ROOT=/opt/kokkos \
         && cmake --build /tmp/kokkos-tools-build -j"$(nproc)" --target kp_space_time_stack kp_kernel_timer \
         && find /tmp/kokkos-tools-build -name 'libkp_*.so' -exec cp {} /opt/kokkos-tools/lib/ \; \
         && rm -rf /tmp/kokkos-tools-*; \
       fi

# ---------------------------------------------------------------------------------------------------
# CECE through the superbuild's `cece` target (superbuild/CMakeLists.txt holds the recipe; runbook section
# 20): cece_nuopc_cap (static) and cece_nuopc_app, ENABLE_ESMF=ON. The test suite stays off (GTest and
# RapidCheck are not in the base image; the submodule's own CI runs it). The build tree is kept: CECE
# exports no CMake package, so the prototype driver links the cap and its .mod files from the tree.
# configure.log keeps the "CECE dependency" summary (Kokkos, yaml-cpp, ESMF, netCDF provenance).
# netCDF: spack's netcdf-c (4.9.3, the one ESMF links) installs no CMake package file, and apt's 4.9.2
# under /usr does, so CECE's find_package(netCDF CONFIG) would pick apt's. The config lookup is disabled
# and CECE's fallback uses the netCDF root FindESMF derives from esmf.mk; HELM's AXIS uses pkg-config,
# which PKG_CONFIG_PATH (base stage) points at the view.
#
# Incremental: the build tree lives in a BuildKit cache mount at its final path, so a source edit recompiles
# the changed files only (COPY keeps the context's mtimes; Ninja compares them). The tree is copied out of
# the mount and moved back in a second step, because a mount's contents never reach the image; the paths,
# rpaths and .mod files stay /opt/cece/build. A stamp (compilers, esmf.mk, Kokkos, the superbuild and the
# arguments below) wipes the cached tree when the base image, Kokkos or the recipe changes: a tree
# reconfigured in place keeps what the old recipe built (a vendored archive, a fetched package), and the
# prototypes' link sets go by what is in the tree. sharing=locked serializes builds of the same tree.
# Hosted CI starts with an empty mount and builds from scratch, as before.
FROM base AS cece
COPY --from=kokkos /opt/kokkos /opt/kokkos
COPY extern/CECE /opt/cece/src
COPY superbuild /opt/protos-superbuild
RUN --mount=type=cache,id=protos-cece-build,target=/opt/cece/build,sharing=locked \
    args='-DPROTOS_SUPERBUILD_TARGETS=cece -DPROTOS_CECE_SOURCE_DIR=/opt/cece/src -DCECE_ROOT=/opt/cece -DPROTOS_CECE_GENERATOR=Ninja -DKokkos_ROOT=/opt/kokkos -DPROTOS_CECE_CMAKE_ARGS=-DCECE_MPIEXEC_CONTAINER_FLAGS=ON;-DCMAKE_DISABLE_FIND_PACKAGE_netCDF=ON;-DCMAKE_INSTALL_PREFIX=/opt/cece/install' \
    && stamp="$(g++ --version | head -1; gfortran --version | head -1; md5sum "${ESMFMKFILE}"; \
             md5sum /opt/kokkos/lib/cmake/Kokkos/KokkosConfigVersion.cmake; \
             cat /opt/kokkos/lib/cmake/Kokkos/KokkosTargets*.cmake | md5sum; \
             md5sum /opt/protos-superbuild/CMakeLists.txt; echo "${args}")" \
    && if [ "$(cat /opt/cece/build/.toolchain 2>/dev/null)" != "${stamp}" ]; then \
         echo "cece: new toolchain or recipe, clean build tree"; find /opt/cece/build -mindepth 1 -delete; \
       fi \
    && echo "${stamp}" > /opt/cece/build/.toolchain \
    && cmake -S /opt/protos-superbuild -B /tmp/superbuild ${args} \
    && cmake --build /tmp/superbuild -j"$(nproc)" \
    && cp /tmp/superbuild/logs/cece-configure.log /opt/cece/configure.log \
    && grep "CECE dependency" /opt/cece/configure.log \
    && cmake --install /opt/cece/build \
    && rm -rf /tmp/superbuild \
    && cp -a /opt/cece/build /opt/cece/build.out
RUN rm -rf /opt/cece/build && mv /opt/cece/build.out /opt/cece/build

# ---------------------------------------------------------------------------------------------------
# CATChem through the superbuild's `catchem` target, its recipe there: the self-contained cc_nuopc archive
# plus NUOPC_CATChem_cap (CATCHEM_BUILD_NUOPC=ON), Kokkos on against the image's one Kokkos (/opt/kokkos,
# the one CECE links), MUSICA off, and the spack view's yaml-cpp instead of the vendored copy
# (CATCHEM_USE_SYSTEM_YAML_CPP=ON): the build a module environment gives, so the image tests what an HPC
# build links. The superbuild keeps CATChem on Makefiles, not Ninja: NUOPC_CATChem_cap and cc_nuopc compile
# the same sources and both emit their .mod files into build/include, which Ninja rejects as duplicate
# outputs (make tolerates it).
# Incremental the same way as CECE (cache mount at /opt/catchem/build, stamp, copy out and move back); make
# compares mtimes, and CMake's Fortran dependency scanning recompiles the modules that use a changed one.
FROM base AS catchem
COPY --from=kokkos /opt/kokkos /opt/kokkos
COPY extern/CATChem /opt/catchem/src
COPY superbuild /opt/protos-superbuild
RUN --mount=type=cache,id=protos-catchem-build,target=/opt/catchem/build,sharing=locked \
    args='-DPROTOS_SUPERBUILD_TARGETS=catchem -DPROTOS_CATCHEM_SOURCE_DIR=/opt/catchem/src -DCATCHEM_ROOT=/opt/catchem -DKokkos_ROOT=/opt/kokkos -DPROTOS_CATCHEM_CMAKE_ARGS=-DCMAKE_INSTALL_PREFIX=/opt/catchem/install' \
    && stamp="$(g++ --version | head -1; gfortran --version | head -1; md5sum "${ESMFMKFILE}"; \
             md5sum /opt/kokkos/lib/cmake/Kokkos/KokkosConfigVersion.cmake; \
             cat /opt/kokkos/lib/cmake/Kokkos/KokkosTargets*.cmake | md5sum; \
             md5sum /opt/protos-superbuild/CMakeLists.txt; echo "${args}")" \
    && if [ "$(cat /opt/catchem/build/.toolchain 2>/dev/null)" != "${stamp}" ]; then \
         echo "catchem: new toolchain or recipe, clean build tree"; find /opt/catchem/build -mindepth 1 -delete; \
       fi \
    && echo "${stamp}" > /opt/catchem/build/.toolchain \
    && cmake -S /opt/protos-superbuild -B /tmp/superbuild ${args} \
    && cmake --build /tmp/superbuild -j"$(nproc)" \
    && cp /tmp/superbuild/logs/catchem-configure.log /opt/catchem/configure.log \
    && grep "Using system Kokkos" /opt/catchem/configure.log \
    && ! grep "yaml-cpp not found on system" /opt/catchem/configure.log \
    && cmake --install /opt/catchem/build \
    && rm -rf /tmp/superbuild \
    && cp -a /opt/catchem/build /opt/catchem/build.out
RUN rm -rf /opt/catchem/build && mv /opt/catchem/build.out /opt/catchem/build

# ---------------------------------------------------------------------------------------------------
FROM base AS final
COPY --from=python /opt/venv /opt/venv
COPY --from=python /opt/pre-commit /opt/pre-commit
COPY --from=kokkos /opt/kokkos /opt/kokkos
COPY --from=kokkos-tools /opt/kokkos-tools /opt/kokkos-tools
COPY --from=cece /opt/cece /opt/cece
COPY --from=catchem /opt/catchem /opt/catchem
# The shared Kokkos is found through the rpaths CMake writes into what links it; the loader cache is the backstop
# for anything run outside a build tree.
RUN echo /opt/kokkos/lib > /etc/ld.so.conf.d/kokkos.conf && ldconfig
ENV KOKKOS_ROOT=/opt/kokkos \
    CECE_ROOT=/opt/cece \
    CATCHEM_ROOT=/opt/catchem
# One OpenMP thread per process unless something says otherwise, unbound (with several ranks per node and no
# rank binding, OpenMP binding would put every rank's thread on the same core). A backstop only: CECE's cap
# takes Kokkos's thread count from the PEs ESMF gives its PET, whatever this says. Set here, not in base:
# an edit to base invalidates every stage.
ENV OMP_NUM_THREADS=1 \
    OMP_PROC_BIND=false
# The prototype sources, last: the only layer a prototype edit invalidates.
COPY . /opt/protos/src
WORKDIR /repo
CMD ["/bin/bash"]

# ---------------------------------------------------------------------------------------------------
# Tests as a build step, for a native amd64 run on the Docker Build Cloud builder (an Apple-silicon host
# cannot run the image's HDF5 under Rosetta: no x87). Not an image anyone uses: `tools/ci.sh test [label]`
# builds `test-out` with --no-cache-filter test so the RUN always executes, and the ctest output is the
# build log.
#   CTEST_LABEL  the CTest label to run (ci, local, c96, profile, wm, ccpp)
#   CTEST_ARGS   extra ctest arguments (e.g. "-R proto_met_catchem$")
#   PROTOS_TEST_CMAKE_ARGS  more arguments for the prototypes' configure, space-separated (e.g.
#                "-DPROTOS_REALISTIC_GRID_FACTOR=1 -DPROTOS_WM_TIMEOUT=5400" for the weather-model set on the
#                inventories' real grid sizes)
#   CECE_LOG_LEVEL  CECE's log level for the tests (debug: its debug and [MEM] records on every rank, in the
#                tests' stdout); empty leaves the variable unset, which is CECE's default output
#   PROTOS_TEST_ENV  NAME=VALUE pairs, space-separated, exported for the tests only (e.g.
#                "MALLOC_MMAP_THRESHOLD_=131072" to see what glibc's allocator keeps and what is in use)
# /out/inventory-storage.txt records how the inventories of the weather-model set are stored (chunk sizes,
# deflate), which is what netCDF's chunk caches are sized from.
# /out/builder.txt records the node the tests ran on (cores, memory): what a memory figure was measured on.
# The fix files land in a build cache mount, so the EMC download happens once per builder node; the
# inventories and manifests are regenerated by the mockdata fixture every run.
# A red ctest does not fail this stage: its exit status goes to /out/ctest.status next to the run
# outputs (PET logs, totals, CATChem diagnostics, the generated configs, LastTest.log), which `test-out`
# exports and tools/ci.sh copies to build/ci-out/<label>/ before exiting with that status. Anything that
# builds `test` directly must read /out/ctest.status; a configure or build error still fails the stage.
# The reporting and the copy are sequenced with `;` and `|| true`: the stage's shell runs with pipefail, and a
# grep without a match must not skip the export.
FROM final AS test
ARG CTEST_LABEL=ci
ARG CTEST_ARGS=""
ARG CECE_LOG_LEVEL=""
ARG PROTOS_TEST_CMAKE_ARGS=""
ARG PROTOS_TEST_ENV=""
WORKDIR /repo
COPY . /repo
RUN --mount=type=cache,target=/repo/data,id=protos-data \
    uv sync --frozen \
    && cmake -S . -B build ${PROTOS_TEST_CMAKE_ARGS} \
    && cmake --build build -j"$(nproc)" \
    && mkdir -p /out \
    && { echo "cores: $(nproc)"; grep -E "^(MemTotal|MemAvailable):" /proc/meminfo; } > /out/builder.txt \
    && cat /out/builder.txt \
    && { echo "Kokkos OpenMPInternal::all_instances is defined in (must be one object, the shared Kokkos):"; \
         for f in build/protos/met_catchem/esmApp /opt/cece/build/libcece_core.so /opt/cece/build/libcece_driver.so /opt/kokkos/lib/libkokkoscore.so; do \
           if { nm --defined-only "$f"; nm -D --defined-only "$f"; } 2>/dev/null | grep -c _ZN6Kokkos4Impl14OpenMPInternal13all_instancesE > /dev/null; then echo "  $f"; fi; \
         done; } > /out/kokkos-once.txt \
    && cat /out/kokkos-once.txt \
    && if [ -n "${CECE_LOG_LEVEL}" ]; then export CECE_LOG_LEVEL; echo "CECE_LOG_LEVEL=${CECE_LOG_LEVEL}"; else unset CECE_LOG_LEVEL; fi \
    && for kv in ${PROTOS_TEST_ENV}; do export "$kv"; echo "test environment: $kv"; done \
    && status=0 \
    && { ctest --test-dir build --output-on-failure -L "${CTEST_LABEL}" ${CTEST_ARGS} || status=$?; } \
    && echo "$status" > /out/ctest.status \
    && runs="build/protos/met_catchem/run_*/ build/protos/cece_met/run_*/ build/protos/cece_met_catchem/run_*/ build/protos/cece_met_catchem_ccpp/run_*/ build/tests/grid_probe/run_*/" \
    && if [ "$status" -eq 0 ]; then \
         echo "ctest -L ${CTEST_LABEL}: passed"; \
         for d in $runs; do \
           [ -f "$d/PET0.ESMF_LogFile" ] || [ -f "$d/PET00.ESMF_LogFile" ] || continue; \
           echo "== $d: $(ls "$d"/catchem_diag 2>/dev/null | wc -l) diagnostic files"; \
           grep -h "driver: grid \|reference-shared\|global cell area\|MET: step 120\|Parent grid: tileCount\|host-block destination\|Realized export field\|hosted import\|MET: totals 2021-03-23T05:48\|MET: tracer so2\|ShareStatusField=\|read from NUOPC imports\|RealizeAccepted removed" "$d"/PET0*.ESMF_LogFile | cut -c38- | sort -u || true; \
         done; \
         grep -h "check_conservation:\|completed 120 steps\|memory per PET\|memory peak per PET" build/Testing/Temporary/LastTest.log 2>/dev/null | sort -u || true; \
         echo "== esmApp yaml-cpp symbols: $(nm -C build/protos/met_catchem/esmApp | grep -c 'catchem_yaml::') catchem_yaml::, $(nm -C build/protos/met_catchem/esmApp | grep -c ' YAML::') YAML:: defined; shared: $(ldd build/protos/met_catchem/esmApp | grep -c yaml-cpp) libyaml-cpp"; \
       else \
         echo "ctest -L ${CTEST_LABEL}: FAILED (status $status); ESMF log errors follow"; \
         for d in $runs; do grep -h "ERROR" "$d"/PET0*.ESMF_LogFile 2>/dev/null || true; done | tail -40; \
       fi; \
    for d in $runs; do if [ -d "$d" ]; then mkdir -p "/out/$d" && cp -r "$d". "/out/$d"; fi; done; \
    mkdir -p /out/build/Testing && cp -r build/gen /out/build/ 2>/dev/null; \
    cp build/Testing/Temporary/LastTest.log /out/build/Testing/ 2>/dev/null; \
    { command -v ncdump > /dev/null && for f in $(find -L build/protos/cece_met_catchem -path "*run_wm*" -name "*.nc*" -size +1M 2>/dev/null | sort); do \
        echo "== $f"; ncdump -hs "$f" | grep -E "^[[:space:]]+(float|double|short|int|byte) |_ChunkSizes|_DeflateLevel|_Storage|UNLIMITED"; \
      done; } > /out/inventory-storage.txt 2>&1 || true; \
    test -f /out/ctest.status

# The test stage's outputs, for `docker buildx build --target test-out --output type=local,dest=...`.
FROM scratch AS test-out
COPY --from=test /out /

# ---------------------------------------------------------------------------------------------------
# CECE's own unit tests on the builder (`tools/ci.sh test cece-test`), against the image's ESMF and Kokkos:
# the toolchain the prototypes link, not CECE CI's. A second tree of extern/CECE, configured with its test
# stack on (GTest and RapidCheck are not in the base image: CECE's configure fetches them, and the C96 grid
# files its regridding tests read), so the image's own CECE tree (the `cece` stage, tests off) is untouched.
#   CECE_TEST_TARGETS  the targets to build, space-separated: test executables, or `all` for the whole suite
#   CTEST_ARGS         what to run of them; a discovered GoogleTest case is named <Suite>.<Case>
# Incremental like the `cece` stage: the build tree is a cache mount, wiped when the toolchain or the
# arguments change; the fetched grid files are kept in a second mount and copied in before the configure.
# A red ctest does not fail the stage: its status goes to /out/ctest.status, its output to /out/ctest.log.
FROM base AS cece-test
ARG CECE_TEST_TARGETS="test_log_level_switch test_memory_probe test_shared_regrid_plan test_netcdf_chunk_cache test_amio_read_memory_settings test_window_relative_plan test_source_window_mesh"
ARG CTEST_ARGS="-R ^(LogLevelSwitchTest|MemoryProbeTest|SharedRegridPlanTest|NetcdfChunkCacheTest|AmioReadMemorySettingsTest|WindowRelativePlanTest|SourceWindowMeshTest|WindowRegridEqualsGlobalTest)[.]"
COPY --from=kokkos /opt/kokkos /opt/kokkos
COPY extern/CECE /opt/cece-test/src
RUN --mount=type=cache,id=protos-cece-test-build,target=/opt/cece-test/build,sharing=locked \
    --mount=type=cache,id=protos-cece-test-c96,target=/opt/cece-test/c96,sharing=locked \
    args='-G Ninja -DCMAKE_BUILD_TYPE=RelWithDebInfo -DENABLE_ESMF=ON -DCECE_BUILD_TESTING=ON -DCECE_MPIEXEC_CONTAINER_FLAGS=ON -DCMAKE_DISABLE_FIND_PACKAGE_netCDF=ON -DKokkos_ROOT=/opt/kokkos' \
    && stamp="$(g++ --version | head -1; gfortran --version | head -1; md5sum "${ESMFMKFILE}"; \
             md5sum /opt/kokkos/lib/cmake/Kokkos/KokkosConfigVersion.cmake; \
             cat /opt/kokkos/lib/cmake/Kokkos/KokkosTargets*.cmake | md5sum; echo "${args}")" \
    && if [ "$(cat /opt/cece-test/build/.toolchain 2>/dev/null)" != "${stamp}" ]; then \
         echo "cece-test: new toolchain or arguments, clean build tree"; find /opt/cece-test/build -mindepth 1 -delete; \
       fi \
    && echo "${stamp}" > /opt/cece-test/build/.toolchain \
    && mkdir -p /opt/cece-test/src/data \
    && { cp -n /opt/cece-test/c96/C96_*.nc /opt/cece-test/src/data/ 2>/dev/null || true; } \
    && cmake -S /opt/cece-test/src -B /opt/cece-test/build ${args} > /tmp/cece-test-configure.log 2>&1 \
       || { cat /tmp/cece-test-configure.log; exit 1; } \
    && grep "CECE dependency" /tmp/cece-test-configure.log \
    && { cp -n /opt/cece-test/src/data/C96_*.nc /opt/cece-test/c96/ 2>/dev/null || true; } \
    && cmake --build /opt/cece-test/build -j"$(nproc)" --target ${CECE_TEST_TARGETS} \
    && mkdir -p /out \
    && status=0 \
    && { ctest --test-dir /opt/cece-test/build --output-on-failure ${CTEST_ARGS} > /out/ctest.log 2>&1 || status=$?; } \
    && cat /out/ctest.log \
    && echo "$status" > /out/ctest.status \
    && echo "ctest ${CTEST_ARGS}: exit status $status (targets: ${CECE_TEST_TARGETS})"; \
    cp /opt/cece-test/build/Testing/Temporary/LastTest.log /out/ 2>/dev/null; \
    test -f /out/ctest.status

# The cece-test stage's outputs, as test-out.
FROM scratch AS cece-test-out
COPY --from=cece-test /out /

# AMIO's own unit tests on the builder (`tools/ci.sh test amio-test`). AMIO is the HELM library CECE reads its
# input files with (extern/CECE/extern/helm/libs/amio); CECE builds it with its tests off, and AMIO's unit tests
# are written for a configure of AMIO by itself, so this stage configures AMIO alone with AMIO_BUILD_TESTING=ON
# and builds only the targets named. The same outputs as the cece-test stage: /out/ctest.log, /out/ctest.status.
FROM base AS amio-test
ARG AMIO_TEST_TARGETS="test_read_prefetch test_staging_pool test_config_loader"
ARG CTEST_ARGS="-R ^unit[.](read_prefetch|staging_pool|config_loader)$"
COPY --from=kokkos /opt/kokkos /opt/kokkos
COPY extern/CECE/extern/helm /opt/amio-test/src
RUN --mount=type=cache,id=protos-amio-test-build,target=/opt/amio-test/build,sharing=locked \
    args='-G Ninja -DCMAKE_BUILD_TYPE=RelWithDebInfo -DAMIO_BUILD_TESTING=ON -DKokkos_ROOT=/opt/kokkos' \
    && stamp="$(g++ --version | head -1; md5sum /opt/kokkos/lib/cmake/Kokkos/KokkosConfigVersion.cmake; echo "${args}")" \
    && if [ "$(cat /opt/amio-test/build/.toolchain 2>/dev/null)" != "${stamp}" ]; then \
         echo "amio-test: new toolchain or arguments, clean build tree"; find /opt/amio-test/build -mindepth 1 -delete; \
       fi \
    && echo "${stamp}" > /opt/amio-test/build/.toolchain \
    && cmake -S /opt/amio-test/src/libs/amio -B /opt/amio-test/build ${args} > /tmp/amio-test-configure.log 2>&1 \
       || { cat /tmp/amio-test-configure.log; exit 1; } \
    && cmake --build /opt/amio-test/build -j"$(nproc)" --target ${AMIO_TEST_TARGETS} \
    && mkdir -p /out \
    && status=0 \
    && { ctest --test-dir /opt/amio-test/build --output-on-failure ${CTEST_ARGS} > /out/ctest.log 2>&1 || status=$?; } \
    && cat /out/ctest.log \
    && echo "$status" > /out/ctest.status \
    && echo "ctest ${CTEST_ARGS}: exit status $status (targets: ${AMIO_TEST_TARGETS})"; \
    cp /opt/amio-test/build/Testing/Temporary/LastTest.log /out/ 2>/dev/null; \
    test -f /out/ctest.status

# The amio-test stage's outputs, as test-out.
FROM scratch AS amio-test-out
COPY --from=amio-test /out /
