#!/usr/bin/env bash
# Run a CI job locally, inside the same image CI uses, with the checkout bind-mounted at /repo:
#   tools/ci.sh build        build the image with the Docker Build Cloud builder (docker compose build)
#   tools/ci.sh pre-commit   every hook on every file
#   tools/ci.sh pytest       the Python tooling suite with coverage
#   tools/ci.sh ctest        configure, build and run the `ci`-labelled CTest tests
#   tools/ci.sh test [label] [ctest args]
#                            the same on the cloud builder's native amd64 node, as the Dockerfile's `test`
#                            stage (needed on Apple silicon, where Rosetta cannot run the image's HDF5);
#                            the run outputs land in build/ci-out/<label>/, the exit status is ctest's;
#                            the `profile` label builds the image with Kokkos Tools (KOKKOS_TOOLS=on)
#                            labels: ci (default), c96, profile, local, wm (the checked-in weather-model
#                            set run as it is: about 5.6 minutes and 1.44 GB per PET, kept out of ci) and
#                            ccpp (the day-long comparison of CATChem through its cap and through CCPP:
#                            about 18 minutes; ci runs its first two hours)
#                            CECE_LOG_LEVEL=debug in the environment reaches the tests: CECE then writes
#                            its debug records, [MEM] ones included, on every rank (CECE#202);
#                            PROTOS_TEST_CMAKE_ARGS adds arguments to the prototypes' configure, e.g.
#                            "-DPROTOS_REALISTIC_GRID_FACTOR=1 -DPROTOS_WM_TIMEOUT=5400" for the weather-model
#                            set on the inventories' real grid sizes
#                            PROTOS_TEST_ENV exports NAME=VALUE pairs (space-separated) for the tests only
#   tools/ci.sh test cece-test [ctest args]
#                            CECE's own unit tests (extern/CECE/tests, not part of the prototypes' ctest),
#                            built against the image's ESMF and Kokkos as the Dockerfile's `cece-test`
#                            stage. CECE_TEST_TARGETS names the test targets to build (default: the
#                            stage's; `all` for the whole suite), the ctest arguments pick what runs
#   tools/ci.sh test amio-test [ctest args]
#                            AMIO's own unit tests (extern/CECE/extern/helm/libs/amio/tests/unit; AMIO is the
#                            library CECE reads its input files with), from a configure of AMIO by itself, as
#                            the Dockerfile's `amio-test` stage. AMIO_TEST_TARGETS names the test targets to
#                            build (default: the stage's), the ctest arguments pick what runs
# The three command strings are the ones .github/workflows/ci.yaml runs; keep them identical.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

export BUILDX_BUILDER="${BUILDX_BUILDER:-cloud-bkrlps-cece-builder}"

# One cloud build at a time (template.md): overlapping builds share the builder's cores, each one's time counts
# against the build minutes, and two mock-data fixtures race on the shared data cache mount. A second
# `build` or `test` waits for the first; the lock is a directory (macOS has no flock) removed on exit. A lock
# left by a killed run: rmdir build/.ci-build.lock.
cloud_build_lock() {
  mkdir -p build
  until mkdir build/.ci-build.lock 2>/dev/null; do
    echo "ci.sh: another cloud build is running (build/.ci-build.lock); waiting" >&2
    sleep 30
  done
  trap 'rmdir build/.ci-build.lock 2>/dev/null || true' EXIT
}

readonly PRE_COMMIT_CMD='git config --global --add safe.directory /repo && uv sync --frozen && uv run pre-commit run --all-files'
readonly PYTEST_CMD='git config --global --add safe.directory /repo && uv sync --frozen && uv run pytest tools/tests --cov --cov-report=term --cov-report=html:coverage-html'
readonly CTEST_CMD='git config --global --add safe.directory /repo && uv sync --frozen && cmake -S . -B build && cmake --build build && ctest --test-dir build --output-on-failure -L ci'

run_in_image() {
  docker compose run --rm ci sh -c "$1"
}

case "${1:-}" in
  build)
    cloud_build_lock
    docker compose build
    ;;
  pre-commit) run_in_image "$PRE_COMMIT_CMD" ;;
  pytest) run_in_image "$PYTEST_CMD" ;;
  ctest) run_in_image "$CTEST_CMD" ;;
  test)
    label="${2:-ci}"
    shift $(( $# > 1 ? 2 : $# ))
    # The test stage records ctest's status instead of failing; test-out exports it with the run outputs
    # (PET logs, totals, CATChem diagnostics, the generated configs, LastTest.log) to build/ci-out/<label>/.
    cloud_build_lock
    out="build/ci-out/${label}"
    rm -rf "$out"
    mkdir -p "$out"
    tools="off"
    [ "$label" = profile ] && tools="on"
    if [ "$label" = cece-test ]; then
      # CECE's own suite: another stage, its defaults unless the caller names targets or ctest arguments.
      stage="cece-test"
      args=()
      [ -n "${CECE_TEST_TARGETS:-}" ] && args+=(--build-arg "CECE_TEST_TARGETS=${CECE_TEST_TARGETS}")
      [ $# -gt 0 ] && args+=(--build-arg "CTEST_ARGS=$*")
    elif [ "$label" = amio-test ]; then
      # AMIO's own unit tests: the same shape as cece-test.
      stage="amio-test"
      args=()
      [ -n "${AMIO_TEST_TARGETS:-}" ] && args+=(--build-arg "AMIO_TEST_TARGETS=${AMIO_TEST_TARGETS}")
      [ $# -gt 0 ] && args+=(--build-arg "CTEST_ARGS=$*")
    else
      stage="test"
      args=(--build-arg "CTEST_LABEL=${label}" --build-arg "CTEST_ARGS=$*" --build-arg "KOKKOS_TOOLS=${tools}"
        --build-arg "CECE_LOG_LEVEL=${CECE_LOG_LEVEL:-}" --build-arg "PROTOS_TEST_CMAKE_ARGS=${PROTOS_TEST_CMAKE_ARGS:-}"
        --build-arg "PROTOS_TEST_ENV=${PROTOS_TEST_ENV:-}")
    fi
    docker buildx build --builder "$BUILDX_BUILDER" --platform linux/amd64 --target "${stage}-out" \
      ${args[@]+"${args[@]}"} \
      --no-cache-filter "$stage" --progress=plain --output "type=local,dest=${out}" . 2>&1 \
      | grep -v -E '^#[0-9]+ (DONE|CACHED|\[internal\]|transferring|sha256:|extracting|resolve )' || true
    if [ ! -f "$out/ctest.status" ]; then
      echo "ci.sh test: no ctest status in $out (the image build failed before ctest ran)" >&2
      exit 1
    fi
    status="$(cat "$out/ctest.status")"
    echo "ci.sh test: ctest -L ${label} exit status ${status}; run outputs in ${out}/"
    exit "$status"
    ;;
  *)
    echo "usage: $0 {build|pre-commit|pytest|ctest|test [label] [ctest args]}" >&2
    exit 2
    ;;
esac
