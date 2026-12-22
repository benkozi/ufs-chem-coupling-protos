# The second CCPP prototype's runs (issue #30): CECE before the atmosphere, its exports hosted by MET and, from
# step 7, read by CATChem's CCPP emission scheme. The executable is protos/met_catchem's esmApp; the sets are
# generated in tests/genconfigs. See runbook.md section 28.
#
# Step 4, rung cece_met_all: `ATM CECE` on the driver row atm_cece_first (CECE, CECE -> ATM, ATM phase1,
# ATM phase2), every one of the 33 exports of the realistic set hosted by MET and reference shared, no
# CATChem. MET is FV3-like here: it removes its unconnected exports and checks at phase1 that every import
# carries the step's start time.
if(NOT EXISTS ${PROJECT_SOURCE_DIR}/tools/defaults/manifest_realistic.yaml)
  return()
endif()

set(_log_check ${PROJECT_SOURCE_DIR}/tests/log_check.cmake)
set(_all_steps 120)
if(NOT "${PROTOS_REALISTIC_HOURS}" STREQUAL "")
  math(EXPR _all_steps "${PROTOS_REALISTIC_HOURS} * 3600 / 720")
endif()
set(PROTOS_CECE_MET_ALL_RTOL
    "4e-5"
    CACHE STRING "Relative tolerance of conservation_cece_met_all for the streams without their own"
)
# The image's ceiling on what a PET holds when the run ends, KB: the 561,896 KB measured on the cloud builder
# (2026-12-22) plus about a quarter.
set(_all_ceiling_kb 700000)
set(_all_set ${PROJECT_BINARY_DIR}/gen/cece_met_all_C48)
set(_all_fixtures "mockdata_realistic;genconfigs_cece_met_all")

add_test(
  NAME gen_configs_cece_met_all_cece_valid
  COMMAND
    ${UV_EXECUTABLE} run --no-sync python ${PROJECT_SOURCE_DIR}/extern/CECE/scripts/validate_cece_config.py
    ${_all_set}/cece.yaml
  WORKING_DIRECTORY ${PROJECT_SOURCE_DIR}
)
set_tests_properties(
  gen_configs_cece_met_all_cece_valid
  PROPERTIES FIXTURES_REQUIRED genconfigs_cece_met_all LABELS ci TIMEOUT 120
)

set(_run_all ${CMAKE_CURRENT_BINARY_DIR}/run_all_C48_np6)
protos_rung_run(
  NAME cece_met_all
  RUNG cece_met_all
  SET ${_all_set}
  RESOLUTION C48_realistic
  RUN_DIR ${_run_all}
  PETS 6
  PASS "cece_met_all: completed ${_all_steps} steps"
  FIXTURES "${_all_fixtures}"
  LABELS ci
  TIMEOUT 900
)

# The run's evidence. `count` is of distinct matched strings across the PET logs, so 33 is 33 field names.
# The one export MET keeps is its tracer field, which no component of this run takes: it is not shared, and
# the forbidden line is the hosted imports' alone.
file(
  WRITE ${CMAKE_CURRENT_BINARY_DIR}/log_cece_met_all.spec
  "require driver: run sequence already has \"CECE -> ATM\"
forbid driver: run sequence line \"CECE -> ATM\" added
count 33 MET: hosted import extemis_[A-Za-z0-9_]+ ShareStatusField=shared
forbid MET: hosted import [A-Za-z0-9_]+ ShareStatusField=not shared
require MET: 0 of 1 exports are reference-shared
count 6 PET[0-9]+ +MET: FV3-like host, removed [0-9]+ unconnected exports and kept 1
count 6 PET[0-9]+ +MET: imports checked at phase1's time, 33 at 2021-03-22T06:00:00
require MET: run phase phase1 \\(exports filled\\) first entered at 2021-03-22T06:00:00
require MET: run phase phase2 \\(tracers taken, hosted imports totalled\\) first entered at 2021-03-22T06:00:00
forbid ERROR
"
)
# What a PET holds when the run ends stays under the ceiling (plus a build's headroom), and the peak is logged.
protos_memory_ceiling(_all_ceiling ${_all_ceiling_kb})
file(
  APPEND ${CMAKE_CURRENT_BINARY_DIR}/log_cece_met_all.spec
  "below ${_all_ceiling} cece_met_all: memory per PET max virt [0-9]+ KB phys ([0-9]+) KB \\(at end\\)\n"
  "require cece_met_all: memory peak per PET max phys [0-9]+ KB \\(at end\\)\n"
)
add_test(
  NAME log_cece_met_all
  COMMAND ${CMAKE_COMMAND} -DRUN_DIR=${_run_all} -DSPEC=${CMAKE_CURRENT_BINARY_DIR}/log_cece_met_all.spec -P ${_log_check}
)
set_tests_properties(log_cece_met_all PROPERTIES FIXTURES_REQUIRED cece_met_all_run LABELS ci TIMEOUT 120)

# The count rule's failure case on the same logs: one import fewer than the run has is refused with the
# number found, so a run that hosts 32 or 34 would not pass the line above.
file(
  WRITE ${CMAKE_CURRENT_BINARY_DIR}/log_cece_met_all_wrong_count.spec
  "count 32 MET: hosted import extemis_[A-Za-z0-9_]+ ShareStatusField=shared
"
)
add_test(
  NAME log_cece_met_all_wrong_count_fails
  COMMAND
    ${CMAKE_COMMAND} -DRUN_DIR=${_run_all} -DSPEC=${CMAKE_CURRENT_BINARY_DIR}/log_cece_met_all_wrong_count.spec -P
    ${_log_check}
)
set_tests_properties(
  log_cece_met_all_wrong_count_fails
  PROPERTIES
    FIXTURES_REQUIRED cece_met_all_run
    PASS_REGULAR_EXPRESSION "log_check: 33 distinct matches, expected 32"
    LABELS ci
    TIMEOUT 120
)

# Conservation over every export: each of the 33 fields at each of the run's 120 records against the inventory
# totals, the expected total between two inventory records filled as CECE fills the field (the stream's
# tintalgo and taxmode from the set's cece.yaml, what its stamps mean from the rules file). The rules give the
# five streams that are not within the default their own tolerance and its reason, and name the two dust
# variables whose files hold fill cells: their area sum is not a number, and the check requires that.
# --rtol is about twice the largest error measured for a conservative stream on a grid that is not pole-centred
# (2.081e-5, cloud builder).
set(_conservation
    ${UV_EXECUTABLE} run --no-sync python -m tools.check_conservation
    --expected ${PROJECT_SOURCE_DIR}/data/C48_realistic/inventories/totals.yaml
    --run-dir ${_run_all} --all --streams ${_all_set}/cece.yaml
    --rules ${PROJECT_SOURCE_DIR}/tools/defaults/conservation_realistic.yaml)
add_test(
  NAME conservation_cece_met_all
  COMMAND ${_conservation} --rtol ${PROTOS_CECE_MET_ALL_RTOL}
  WORKING_DIRECTORY ${PROJECT_SOURCE_DIR}
)
set_tests_properties(
  conservation_cece_met_all
  PROPERTIES
    FIXTURES_REQUIRED "mockdata_realistic;genconfigs_cece_met_all;cece_met_all_run"
    PASS_REGULAR_EXPRESSION "33 fields of 18 streams, 3960 records, 2 not compared \\(fill cells\\), all within tolerance"
    LABELS ci
    TIMEOUT 120
)
# Its failure case on the same files: at a tolerance below every measured error the 24 fields of the 13 streams
# without their own tolerance are named, and the exit status is 1.
add_test(
  NAME conservation_cece_met_all_tight_tolerance_fails
  COMMAND ${_conservation} --rtol 1e-9
  WORKING_DIRECTORY ${PROJECT_SOURCE_DIR}
)
set_tests_properties(
  conservation_cece_met_all_tight_tolerance_fails
  PROPERTIES
    FIXTURES_REQUIRED "mockdata_realistic;genconfigs_cece_met_all;cece_met_all_run"
    PASS_REGULAR_EXPRESSION "24 not conserved: so2_aviation_lto/so2_aviation"
    LABELS ci
    TIMEOUT 120
)

# The time check's failure case: `ATM phase1` before the CECE that feeds it (staged with --fault
# late_provider). phase1 then finds imports that do not carry its time and stops with MET's message.
set(_run_late ${CMAKE_CURRENT_BINARY_DIR}/run_all_C48_np6_late_provider)
protos_rung_run(
  NAME cece_met_all_late_provider_fails
  RUNG cece_met_all
  SET ${_all_set}
  RESOLUTION C48_realistic
  RUN_DIR ${_run_late}
  PETS 6
  FAULT late_provider
  PASS "cece_met_all: Run( \\(user\\))? failed"
  FAIL "MPI_ABORT|ORTE_ERROR_LOG|completed [0-9]+ steps|${PROTOS_EXIT_SIGNAL_REGEX}"
  FIXTURES "${_all_fixtures}"
  LABELS ci
  TIMEOUT 300
)
file(
  WRITE ${CMAKE_CURRENT_BINARY_DIR}/log_cece_met_all_late_provider.spec
  "require MET: import extemis_[A-Za-z0-9_]+ is not at phase1's time 2021-03-22T06:[0-9:]+ \\([0-9]+ import\\(s\\) are\\): the provider must run before `ATM phase1`
"
)
add_test(
  NAME log_cece_met_all_late_provider
  COMMAND
    ${CMAKE_COMMAND} -DRUN_DIR=${_run_late} -DSPEC=${CMAKE_CURRENT_BINARY_DIR}/log_cece_met_all_late_provider.spec -P
    ${_log_check}
)
set_tests_properties(
  log_cece_met_all_late_provider
  PROPERTIES FIXTURES_REQUIRED cece_met_all_late_provider_fails_run LABELS ci TIMEOUT 120
)
