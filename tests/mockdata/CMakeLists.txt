# The mock data step as CTest fixtures. `make_mock_data` (label ci) generates the C48 set the prototypes need
# (FIXTURES_SETUP mockdata; a prototype test declares FIXTURES_REQUIRED mockdata), so `ctest -R proto_`
# builds its own inputs. The C96 variant is labelled c96 and never runs under `ctest -L ci`.
# `uv run --no-sync` uses the image's /opt/venv (UV_PROJECT_ENVIRONMENT) as baked from uv.lock; the working
# directory is the repository root, so data/ lands on the bind mount (git-ignored, outside the build context).

find_program(UV_EXECUTABLE uv REQUIRED)

add_test(
  NAME make_mock_data
  COMMAND ${UV_EXECUTABLE} run --no-sync python -m tools.make_mock_data --resolution C48 --out data/C48
  WORKING_DIRECTORY ${PROJECT_SOURCE_DIR}
)
set_tests_properties(
  make_mock_data
  PROPERTIES
    FIXTURES_SETUP mockdata
    LABELS ci
    TIMEOUT 900
)

add_test(
  NAME make_mock_data_c96
  COMMAND ${UV_EXECUTABLE} run --no-sync python -m tools.make_mock_data --resolution C96 --out data/C96
  WORKING_DIRECTORY ${PROJECT_SOURCE_DIR}
)
set_tests_properties(
  make_mock_data_c96
  PROPERTIES
    FIXTURES_SETUP mockdata_c96
    LABELS c96
    TIMEOUT 1800
)

# The realistic profile (issue #17): CATChem's production inventories mirrored from the ExtData catalog, coarsened
# ten times for CI (0.1° -> 1°) and five times for the C96 set (0.5°), under data/<res>_realistic/ExtData: its own
# directory, because the analytic fixture's manifest.yaml and inventories/totals.yaml under data/<res> are what the
# generator and conservation tests read (the first cloud run of this fixture overwrote them). Its parameter set is written by tools/realistic_defaults.py
# from the Ursa scrape, so the tests are registered only once that file is checked in.
#
# PROTOS_REALISTIC_GRID_FACTOR is the C48 set's factor: 10 for CI, and 1 for a measurement on the inventories' real
# grid sizes (3600 x 1800 and the like; 2.5 GB of files, about a minute to write). What CECE holds per PET grows
# with the source grid (CECE#202), so a memory figure of a run on this set belongs to the factor it was generated
# with. The `ci` tests on this set (the conservation tolerances, the memory ceilings) are set for 10; a build
# with another factor is for the `wm` label.
set(PROTOS_REALISTIC_GRID_FACTOR 10 CACHE STRING "Coarsening of the realistic C48 inventories' grids (10: CI; 1: the real sizes)")
if(NOT PROTOS_REALISTIC_GRID_FACTOR MATCHES "^[1-9][0-9]*$")
  message(FATAL_ERROR "PROTOS_REALISTIC_GRID_FACTOR must be a whole number from 1, not '${PROTOS_REALISTIC_GRID_FACTOR}'")
endif()
message(STATUS "realistic C48 inventories: grid factor ${PROTOS_REALISTIC_GRID_FACTOR}")
# PROTOS_REALISTIC_HOURS is the C48 set's run length: empty for the defaults file's (24 hours, 120 steps of 720 s),
# or a whole number of hours for a short run. With factor 1 six PETs hold about 27 GiB after CECE's first step and
# the 24-hour run does not fit the cloud builder's 31 GiB (killed twice, 2026-12-08), while everything CECE costs
# is in its first step: `-DPROTOS_REALISTIC_GRID_FACTOR=1 -DPROTOS_REALISTIC_HOURS=1` is the measurement run. Like
# another factor, another length is for the `wm` label: that run's step count follows it
# (protos/cece_met_catchem), the `ci` tests on this set expect 24 hours.
set(PROTOS_REALISTIC_HOURS "" CACHE STRING "Run length in hours of the realistic C48 set (empty: the defaults file's 24)")
if(NOT PROTOS_REALISTIC_HOURS STREQUAL "" AND NOT PROTOS_REALISTIC_HOURS MATCHES "^[1-9][0-9]*$")
  message(FATAL_ERROR "PROTOS_REALISTIC_HOURS must be empty or a whole number of hours from 1, not '${PROTOS_REALISTIC_HOURS}'")
endif()
set(_realistic_hours_args "")
if(NOT PROTOS_REALISTIC_HOURS STREQUAL "")
  set(_realistic_hours_args --hours ${PROTOS_REALISTIC_HOURS})
  message(STATUS "realistic C48 inventories: run length ${PROTOS_REALISTIC_HOURS} h")
endif()
if(EXISTS ${PROJECT_SOURCE_DIR}/tools/defaults/manifest_realistic.yaml)
  add_test(
    NAME make_mock_data_realistic
    COMMAND ${UV_EXECUTABLE} run --no-sync python -m tools.make_mock_data --resolution C48 --out data/C48_realistic
            --profile realistic --grid-factor ${PROTOS_REALISTIC_GRID_FACTOR} ${_realistic_hours_args}
    WORKING_DIRECTORY ${PROJECT_SOURCE_DIR}
  )
  set_tests_properties(
    make_mock_data_realistic
    PROPERTIES
      FIXTURES_SETUP mockdata_realistic
      LABELS ci
      TIMEOUT 900
  )

  add_test(
    NAME make_mock_data_realistic_c96
    COMMAND ${UV_EXECUTABLE} run --no-sync python -m tools.make_mock_data --resolution C96 --out data/C96_realistic
            --profile realistic --grid-factor 5
    WORKING_DIRECTORY ${PROJECT_SOURCE_DIR}
  )
  set_tests_properties(
    make_mock_data_realistic_c96
    PROPERTIES
      FIXTURES_SETUP mockdata_realistic_c96
      LABELS c96
      TIMEOUT 3600
  )
endif()
