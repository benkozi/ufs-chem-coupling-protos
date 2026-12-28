# The second CCPP prototype's runs (issue #30): CECE before the atmosphere, its exports hosted by MET and, from
# step 7, read by CATChem's CCPP emission scheme. The executable is protos/met_catchem's esmApp; the sets are
# generated in tests/genconfigs. See runbook.md section 28.
#
# Step 4, rung cece_met_all: `ATM CECE` on the driver row atm_cece_first (CECE, CECE -> ATM, ATM phase1,
# ATM phase2), every one of the 33 exports of the realistic set hosted by MET and reference shared, no
# CATChem. MET is FV3-like here: it removes its unconnected exports and checks at phase1 that every import
# carries the step's start time.
#
# Step 7, rungs cece_met_catchem_ccpp and catchem_ccpp_cece_control: the same component list and driver row with
# MET also the CCPP host. MET gives the suite one list of its hosted imports (name, level count, the provider's
# storage), filled once at initialization; CATChem's emission scheme, first in the suite, applies them and the
# dust scheme binds its inputs from the same list. No CHM component, no emission array copied in a step. See
# runbook.md section 30.

set(_log_check ${PROJECT_SOURCE_DIR}/tests/log_check.cmake)

# --- step 7, analytic: cece_met_catchem_ccpp against cece_met_catchem --------------------------------------
# The same emissions and sea salt twice on the analytic inventories: through CATChem's cap (rung
# cece_met_catchem) and through CCPP (rung cece_met_catchem_ccpp). Both runs share the meteorology, the
# inventories, the emission configuration and the drivers' shared emission step, so MET's tracer totals are
# compared tracer by tracer at every step.
# The largest relative difference allowed between the two runs' totals. The emission arithmetic is one routine
# behind both drivers, and the aerosols agree to rounding (7e-15 over the day). The gases do not, by two constants the
# drivers in front of it disagree on (runbook.md section 30): the molar mass of dry air between the host's
# kg/kg and CATChem's ppm (28.9644 in the cap, 28.9647 in the CCPP conversion: 1.04e-5), and the gas constant
# of dry air behind the density a number-concentration field is converted with (287.0 and 287.05: 1.74e-4;
# the oxidant fields of category gmi). Measured 1.640e-4 over two hours and over the day; the two constants
# bound it at 1.75e-4.
set(PROTOS_CCPP_CECE_TOTALS_RTOL 2e-4 CACHE STRING "Relative tolerance of the CECE-fed CCPP run's tracer totals against the cap run's")
# The image's ceiling on what a PET holds when the CCPP run ends, KB (runbook.md section 30).
set(_ccpp_cece_ceiling_kb 800000)

# ccpp_cece_comparison(<suffix> <label> <steps> <timeout> [HOURS <n>]): both runs as cece_met_catchem_cap<suffix>
# and cece_met_catchem_ccpp<suffix>, the CCPP run's log and stdout checks, its conservation check and the
# totals comparison with its failure case.
function(ccpp_cece_comparison suffix label steps timeout)
  set(_run_cap ${CMAKE_CURRENT_BINARY_DIR}/run_cap${suffix}_C48_np6)
  set(_run_ccpp ${CMAKE_CURRENT_BINARY_DIR}/run_ccpp${suffix}_C48_np6)
  protos_rung_run(
    NAME cece_met_catchem_cap${suffix}
    RUNG cece_met_catchem
    SET ${PROJECT_BINARY_DIR}/gen/C48
    RESOLUTION C48
    RUN_DIR ${_run_cap}
    PETS 6
    PASS "cece_met_catchem: completed ${steps} steps"
    FIXTURES "mockdata;genconfigs"
    LABELS ${label}
    TIMEOUT ${timeout}
    ${ARGN}
  )
  protos_rung_run(
    NAME cece_met_catchem_ccpp${suffix}
    RUNG cece_met_catchem_ccpp
    SET ${PROJECT_BINARY_DIR}/gen/cece_met_catchem_ccpp_C48
    RESOLUTION C48
    RUN_DIR ${_run_ccpp}
    PETS 6
    PASS "cece_met_catchem_ccpp: completed ${steps} steps"
    TEE ccpp_stdout.txt
    FIXTURES "mockdata;genconfigs_cece_met_catchem_ccpp"
    LABELS ${label}
    TIMEOUT ${timeout}
    ${ARGN}
  )
  # CECE takes its thread count from the PEs ESMF gives each PET (protos/cece_met_catchem/CMakeLists.txt).
  set_tests_properties(
    proto_cece_met_catchem_cap${suffix} proto_cece_met_catchem_ccpp${suffix}
    PROPERTIES ENVIRONMENT_MODIFICATION "OMP_NUM_THREADS=unset:"
  )

  # The CCPP run's evidence. The 20 exports of the analytic set are hosted and reference shared; each PET's
  # list is filled once with all 20 (the line is written at initialization and nowhere else, so six distinct
  # lines are six PETs, one fill each); the suite starts and stops on every PET; SO2, which only the
  # emissions feed, grows; nothing is an error.
  file(
    WRITE ${CMAKE_CURRENT_BINARY_DIR}/log_cece_met_catchem_ccpp${suffix}.spec
    "require driver: MET hosts the CCPP suite cece_met_catchem_ccpp, CATChem config CATChem_new_config.yml
require driver: run sequence already has \"CECE -> ATM\"
forbid driver: run sequence line \"CECE -> ATM\" added
count 20 MET: hosted import extemis_[A-Za-z0-9_]+ ShareStatusField=shared
forbid MET: hosted import [A-Za-z0-9_]+ ShareStatusField=not shared
count 6 PET[0-9]+ +MET: CCPP emission list holds 20 fields, each the provider's storage \\(filled once; no copy in a step\\)
count 6 PET[0-9]+ +MET: CCPP host started on 2304 columns x 127 layers, config CATChem_new_config.yml: suite cece_met_catchem_ccpp groups catchem1,catchem2: [0-9]+ CATChem species
count 6 PET[0-9]+ +MET: imports checked at phase1's time, 20 at 2021-03-22T06:00:00
require MET: run phase phase1 \\(exports filled\\) first entered at 2021-03-22T06:00:00
require MET: run phase phase2 \\(tracers taken, hosted imports totalled\\) first entered at 2021-03-22T06:00:00
grow MET: tracer so2 area-weighted sum ([-+0-9.E]+) at
require MET: wrote met_tracer_totals.yaml with ${steps} records of 14 tracers
count 6 PET[0-9]+ +MET: CCPP host stopped suite cece_met_catchem_ccpp
forbid ERROR
"
  )
  # What a PET holds when the run ends stays under the ceiling (plus a build's headroom).
  protos_memory_ceiling(_ceiling ${_ccpp_cece_ceiling_kb})
  file(
    APPEND ${CMAKE_CURRENT_BINARY_DIR}/log_cece_met_catchem_ccpp${suffix}.spec
    "below ${_ceiling} cece_met_catchem_ccpp: memory per PET max virt [0-9]+ KB phys ([0-9]+) KB \\(at end\\)\n"
    "require cece_met_catchem_ccpp: memory peak per PET max phys [0-9]+ KB \\(at end\\)\n"
  )
  add_test(
    NAME log_cece_met_catchem_ccpp${suffix}
    COMMAND
      ${CMAKE_COMMAND} -DRUN_DIR=${_run_ccpp} -DSPEC=${CMAKE_CURRENT_BINARY_DIR}/log_cece_met_catchem_ccpp${suffix}.spec
      -P ${_log_check}
  )
  # CATChem reports a failing process on stdout and the run completes; the emission scheme writes its warnings
  # there too (a field the step could not apply as configured).
  file(
    WRITE ${CMAKE_CURRENT_BINARY_DIR}/stdout_cece_met_catchem_ccpp${suffix}.spec
    "forbid CATChem ERROR
forbid ERROR LOCATION
forbid CATCHEM_EMISSION warning
require cece_met_catchem_ccpp: completed ${steps} steps
"
  )
  add_test(
    NAME stdout_cece_met_catchem_ccpp${suffix}
    COMMAND
      ${CMAKE_COMMAND} -DRUN_DIR=${_run_ccpp} -DFILES=ccpp_stdout.txt
      -DSPEC=${CMAKE_CURRENT_BINARY_DIR}/stdout_cece_met_catchem_ccpp${suffix}.spec -P ${_log_check}
  )
  set_tests_properties(
    log_cece_met_catchem_ccpp${suffix} stdout_cece_met_catchem_ccpp${suffix}
    PROPERTIES FIXTURES_REQUIRED cece_met_catchem_ccpp${suffix}_run LABELS ${label} TIMEOUT 120
  )

  # The comparison: every tracer, every step.
  set(
    _totals
    ${UV_EXECUTABLE} run --no-sync python -m tools.check_tracer_totals --expected ${_run_cap} --actual ${_run_ccpp}
  )
  set(_both "cece_met_catchem_cap${suffix}_run;cece_met_catchem_ccpp${suffix}_run")
  add_test(
    NAME cece_met_catchem_ccpp${suffix}_totals_match_the_cap
    COMMAND ${_totals} --rtol ${PROTOS_CCPP_CECE_TOTALS_RTOL}
    WORKING_DIRECTORY ${PROJECT_SOURCE_DIR}
  )
  set_tests_properties(
    cece_met_catchem_ccpp${suffix}_totals_match_the_cap
    PROPERTIES
      FIXTURES_REQUIRED "${_both}"
      PASS_REGULAR_EXPRESSION "14 of 14 tracers are non-zero"
      FAIL_REGULAR_EXPRESSION "above --rtol|above --atol"
      LABELS ${label}
      TIMEOUT 120
  )
  # Its failure case, on the same two files: a tolerance of zero names a tracer, a stamp and both totals.
  add_test(
    NAME cece_met_catchem_ccpp${suffix}_totals_differ_at_zero_tolerance
    COMMAND ${_totals} --rtol 0
    WORKING_DIRECTORY ${PROJECT_SOURCE_DIR}
  )
  set_tests_properties(
    cece_met_catchem_ccpp${suffix}_totals_differ_at_zero_tolerance
    PROPERTIES
      FIXTURES_REQUIRED "${_both}"
      PASS_REGULAR_EXPRESSION "[a-z0-9]+ differs by [0-9.e+-]+ at 2021-03-2[23]T[0-9:+]+ \\(expected [0-9.e+-]+, actual [0-9.e+-]+\\), above --rtol 0.000e\\+00"
      LABELS ${label}
      TIMEOUT 120
  )
endfunction()

# Label ci runs the first two hours (10 steps); label ccpp runs the day.
ccpp_cece_comparison("" ci 10 600 HOURS 2)
ccpp_cece_comparison(_day ccpp 120 1800)

# Conservation in the CCPP run, as for the cap's: level 1 of the SO2 export, which the emission scheme reads
# where MET totals it, against the inventory totals at the hourly stamps of the day; levels 2..nz are zero.
set(_ccpp_conservation
    ${UV_EXECUTABLE} run --no-sync python -m tools.check_conservation
    --expected ${PROJECT_SOURCE_DIR}/data/C48/inventories/totals.yaml
    --run-dir ${CMAKE_CURRENT_BINARY_DIR}/run_ccpp_day_C48_np6
    --category anthro --variable SO2 --level 1 --zero-above)
add_test(
  NAME conservation_cece_met_catchem_ccpp_day
  COMMAND ${_ccpp_conservation} --rtol 2e-6
  WORKING_DIRECTORY ${PROJECT_SOURCE_DIR}
)
set_tests_properties(
  conservation_cece_met_catchem_ccpp_day
  PROPERTIES FIXTURES_REQUIRED "mockdata;cece_met_catchem_ccpp_day_run" LABELS ccpp TIMEOUT 120
)

# The list's failure case in a run: a field the emission configuration applies that MET does not host (staged
# with --fault unhosted_import, which leaves the first export, anthro/NO, out of MET's hosted imports). The
# list then lacks it, and the emission scheme stops in the first step naming the field.
set(_run_unhosted ${CMAKE_CURRENT_BINARY_DIR}/run_ccpp_C48_np6_unhosted_import)
protos_rung_run(
  NAME cece_met_catchem_ccpp_unhosted_import_fails
  RUNG cece_met_catchem_ccpp
  SET ${PROJECT_BINARY_DIR}/gen/cece_met_catchem_ccpp_C48
  RESOLUTION C48
  RUN_DIR ${_run_unhosted}
  PETS 6
  HOURS 2
  FAULT unhosted_import
  PASS "cece_met_catchem_ccpp: Run( \\(user\\))? failed"
  FAIL "MPI_ABORT|ORTE_ERROR_LOG|completed [0-9]+ steps|${PROTOS_EXIT_SIGNAL_REGEX}"
  FIXTURES "mockdata;genconfigs_cece_met_catchem_ccpp"
  LABELS ci
  TIMEOUT 300
)
file(
  WRITE ${CMAKE_CURRENT_BINARY_DIR}/log_cece_met_catchem_ccpp_unhosted_import.spec
  "count 6 PET[0-9]+ +MET: CCPP emission list holds 19 fields
require MET: CCPP host, step 1: .*CATChem emission list has no field extemis_anthro_NO, which the emission configuration applies
"
)
add_test(
  NAME log_cece_met_catchem_ccpp_unhosted_import
  COMMAND
    ${CMAKE_COMMAND} -DRUN_DIR=${_run_unhosted}
    -DSPEC=${CMAKE_CURRENT_BINARY_DIR}/log_cece_met_catchem_ccpp_unhosted_import.spec -P ${_log_check}
)
set_tests_properties(
  log_cece_met_catchem_ccpp_unhosted_import
  PROPERTIES FIXTURES_REQUIRED cece_met_catchem_ccpp_unhosted_import_fails_run LABELS ci TIMEOUT 120
)

# --- more than one block per PET: refused by CATChem ---------------------------------------------------------
# The fork's host runs the CATChem groups once over all of an MPI task's columns (fv3atm ccpp/CCPP_driver.F90:
# lb=1, ub=GFS_control%ncols, beside physics groups it runs chunk by chunk), and so does MET. That is a
# requirement, not a choice: CATChem's CCPP context is created for all of a task's columns, and a suite group's
# exchange holds one state for all of them (extern/CATChem/drivers/ccpp/catchem_ccpp_adapter.F90,
# catchem_ccpp_group_state: the host's constituent array has to have the context's extent, and the group's first
# process scheme refuses one that does not before it opens anything). This run asks MET for blocks
# of PROTOS_CCPP_BLOCK_SIZE columns (staged with --ccpp-block-size; a PET's 2304 columns would be five calls of
# the run phase per group) and has to stop in its first step, on its first block, with the adapter's message.
# If CATChem ever takes a block, this test fails and the blocked runs can be compared with the one-block ones.
set(PROTOS_CCPP_BLOCK_SIZE 500 CACHE STRING "Columns per call of the CCPP run phase in the blocked run")
math(EXPR _ccpp_blocks "(2304 + ${PROTOS_CCPP_BLOCK_SIZE} - 1) / ${PROTOS_CCPP_BLOCK_SIZE}")
set(_run_blocks ${CMAKE_CURRENT_BINARY_DIR}/run_ccpp_C48_np6_blocks)
protos_rung_run(
  NAME cece_met_catchem_ccpp_blocks_fails
  RUNG cece_met_catchem_ccpp
  SET ${PROJECT_BINARY_DIR}/gen/cece_met_catchem_ccpp_C48
  RESOLUTION C48
  RUN_DIR ${_run_blocks}
  PETS 6
  HOURS 2
  CCPP_BLOCK_SIZE ${PROTOS_CCPP_BLOCK_SIZE}
  PASS "cece_met_catchem_ccpp: Run( \\(user\\))? failed"
  FAIL "MPI_ABORT|ORTE_ERROR_LOG|completed [0-9]+ steps|${PROTOS_EXIT_SIGNAL_REGEX}"
  FIXTURES "mockdata;genconfigs_cece_met_catchem_ccpp"
  LABELS ci
  TIMEOUT 300
)
set_tests_properties(
  proto_cece_met_catchem_ccpp_blocks_fails PROPERTIES ENVIRONMENT_MODIFICATION "OMP_NUM_THREADS=unset:"
)
file(
  WRITE ${CMAKE_CURRENT_BINARY_DIR}/log_cece_met_catchem_ccpp_blocks.spec
  "count 6 PET[0-9]+ +MET: CCPP host runs each group in ${_ccpp_blocks} blocks of at most ${PROTOS_CCPP_BLOCK_SIZE} columns
require MET: CCPP host, step 1: ccpp_physics_run group catchem1, columns 1 to ${PROTOS_CCPP_BLOCK_SIZE}: CATChem's group exchange needs all of the context's columns in one call: the host passed ${PROTOS_CCPP_BLOCK_SIZE} columns by [0-9]+ levels and the context holds 2304 by [0-9]+
forbid MET: CCPP host, step [2-9]
"
)
add_test(
  NAME log_cece_met_catchem_ccpp_blocks
  COMMAND
    ${CMAKE_COMMAND} -DRUN_DIR=${_run_blocks} -DSPEC=${CMAKE_CURRENT_BINARY_DIR}/log_cece_met_catchem_ccpp_blocks.spec
    -P ${_log_check}
)
set_tests_properties(
  log_cece_met_catchem_ccpp_blocks
  PROPERTIES FIXTURES_REQUIRED cece_met_catchem_ccpp_blocks_fails_run LABELS ci TIMEOUT 120
)

if(NOT EXISTS ${PROJECT_SOURCE_DIR}/tools/defaults/manifest_realistic.yaml)
  return()
endif()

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

# --- step 7, realistic: the checked-in no-CHM set ---------------------------------------------------------
# configs/wm/catchem_ccpp_cece_control run as it is, staged the way a regression test stages one: CATChem's
# production science config with its eight processes through CCPP, the 33 exports of the realistic set hosted
# by MET and read by the emission scheme (and, for its soil inputs, the dust scheme) from the host's list.
set(_ctl_set catchem_ccpp_cece_control)
# The image's ceilings on what a PET holds when the run ends, KB: measured 990,044 after two hours and
# 1,397,396 after the day (runbook.md section 30). The day's is the weather-model sets' 1.7 GB.
set(_ctl_ceiling_kb 1150000)
set(_ctl_day_ceiling_kb 1700000)
set(PROTOS_CCPP_CONTROL_RTOL
    "4e-5"
    CACHE STRING "Relative tolerance of the no-CHM control run's conservation check for the streams without their own"
)

# ccpp_control(<suffix> <label> <steps> <timeout> <ceiling KB> [HOURS <n>]): the run as
# wm_catchem_ccpp_cece_control<suffix> with its exit status, stdout, PET-log and conservation checks.
function(ccpp_control suffix label steps timeout ceiling_kb)
  set(_run ${CMAKE_CURRENT_BINARY_DIR}/run_wm_${_ctl_set}${suffix}_np6)
  protos_rung_run(
    NAME wm_${_ctl_set}${suffix}
    RUNG ${_ctl_set}
    SET configs/wm/${_ctl_set}
    RESOLUTION C48_realistic
    RUN_DIR ${_run}
    PETS 6
    PASS "wm_${_ctl_set}: completed ${steps} steps"
    FAIL NONE
    TEE wm_stdout.txt
    EXIT_STATUS wm_exit_status.txt
    FIXTURES mockdata_realistic
    LABELS ${label}
    TIMEOUT ${timeout}
    ${ARGN}
  )
  set_tests_properties(proto_wm_${_ctl_set}${suffix} PROPERTIES ENVIRONMENT_MODIFICATION "OMP_NUM_THREADS=unset:")

  file(WRITE ${CMAKE_CURRENT_BINARY_DIR}/exit_wm_${_ctl_set}${suffix}.spec "require mpiexec exit status 0$\n")
  add_test(
    NAME exit_wm_${_ctl_set}${suffix}
    COMMAND
      ${CMAKE_COMMAND} -DRUN_DIR=${_run} -DFILES=wm_exit_status.txt
      -DSPEC=${CMAKE_CURRENT_BINARY_DIR}/exit_wm_${_ctl_set}${suffix}.spec -P ${_log_check}
  )
  # A completed run proves nothing about its processes without this: CATChem reports a failing process on
  # stdout and carries on, and the emission scheme writes its warnings there.
  file(
    WRITE ${CMAKE_CURRENT_BINARY_DIR}/stdout_wm_${_ctl_set}${suffix}.spec
    "forbid CATChem ERROR
forbid ERROR LOCATION
forbid CATCHEM_EMISSION warning
forbid is an invalid value
forbid double free or corruption
forbid exited on signal
require wm_${_ctl_set}: completed ${steps} steps
"
  )
  add_test(
    NAME stdout_wm_${_ctl_set}${suffix}
    COMMAND
      ${CMAKE_COMMAND} -DRUN_DIR=${_run} -DFILES=wm_stdout.txt
      -DSPEC=${CMAKE_CURRENT_BINARY_DIR}/stdout_wm_${_ctl_set}${suffix}.spec -P ${_log_check}
  )
  # The PET logs: the 33 imports hosted and reference shared, each PET's list filled once with all 33, the
  # suite started and stopped on every PET, the imports at phase1's time, and the memory ceiling.
  file(
    WRITE ${CMAKE_CURRENT_BINARY_DIR}/log_wm_${_ctl_set}${suffix}.spec
    "require driver: MET hosts the CCPP suite ${_ctl_set}, CATChem config CATChem_new_config.yml
require driver: run sequence already has \"CECE -> ATM\"
count 33 MET: hosted import extemis_[A-Za-z0-9_]+ ShareStatusField=shared
forbid MET: hosted import [A-Za-z0-9_]+ ShareStatusField=not shared
count 6 PET[0-9]+ +MET: CCPP emission list holds 33 fields, each the provider's storage \\(filled once; no copy in a step\\)
count 6 PET[0-9]+ +MET: CCPP host started on 2304 columns x 127 layers, config CATChem_new_config.yml: suite ${_ctl_set} groups catchem1,catchem2: [0-9]+ CATChem species
count 6 PET[0-9]+ +MET: imports checked at phase1's time, 33 at 2021-03-22T06:00:00
grow MET: tracer so2 area-weighted sum ([-+0-9.E]+) at
require MET: wrote met_tracer_totals.yaml with ${steps} records of 19 tracers
grow MET: tracer dust1 area-weighted sum ([-+0-9.E]+) at
count 6 PET[0-9]+ +MET: CCPP host stopped suite ${_ctl_set}
forbid ERROR
"
  )
  protos_memory_ceiling(_ceiling ${ceiling_kb})
  file(
    APPEND ${CMAKE_CURRENT_BINARY_DIR}/log_wm_${_ctl_set}${suffix}.spec
    "below ${_ceiling} wm_${_ctl_set}: memory per PET max virt [0-9]+ KB phys ([0-9]+) KB \\(at end\\)\n"
    "require wm_${_ctl_set}: memory peak per PET max phys [0-9]+ KB \\(at end\\)\n"
  )
  add_test(
    NAME log_wm_${_ctl_set}${suffix}
    COMMAND
      ${CMAKE_COMMAND} -DRUN_DIR=${_run} -DSPEC=${CMAKE_CURRENT_BINARY_DIR}/log_wm_${_ctl_set}${suffix}.spec -P
      ${_log_check}
  )
  set_tests_properties(
    exit_wm_${_ctl_set}${suffix} stdout_wm_${_ctl_set}${suffix} log_wm_${_ctl_set}${suffix}
    PROPERTIES FIXTURES_REQUIRED wm_${_ctl_set}${suffix}_run LABELS ${label} TIMEOUT 300
  )
  # Conservation over every hosted import, as for cece_met_all: the emission scheme reads these arrays where
  # MET totals them, so what the inventories hold is what CATChem is given.
  math(EXPR _records "33 * ${steps}")
  add_test(
    NAME conservation_wm_${_ctl_set}${suffix}
    COMMAND
      ${UV_EXECUTABLE} run --no-sync python -m tools.check_conservation --expected
      ${PROJECT_SOURCE_DIR}/data/C48_realistic/inventories/totals.yaml --run-dir ${_run} --all --streams
      ${PROJECT_SOURCE_DIR}/configs/wm/${_ctl_set}/cece.yaml --rules
      ${PROJECT_SOURCE_DIR}/tools/defaults/conservation_realistic.yaml --rtol ${PROTOS_CCPP_CONTROL_RTOL}
    WORKING_DIRECTORY ${PROJECT_SOURCE_DIR}
  )
  set_tests_properties(
    conservation_wm_${_ctl_set}${suffix}
    PROPERTIES
      FIXTURES_REQUIRED "mockdata_realistic;wm_${_ctl_set}${suffix}_run"
      PASS_REGULAR_EXPRESSION "33 fields of 18 streams, ${_records} records, 2 not compared \\(fill cells\\), all within tolerance"
      LABELS ${label}
      TIMEOUT 120
  )
endfunction()

# Label ci runs the first two hours (10 steps); label wm runs the day, beside the cap's set.
ccpp_control("" ci 10 1200 ${_ctl_ceiling_kb} HOURS 2)
ccpp_control(_day wm ${_all_steps} 3600 ${_ctl_day_ceiling_kb})

# --- the two control sets against each other ---------------------------------------------------------------
# The same science config, inventories and meteorology through the cap (catchem_cece_control) and through CCPP
# (catchem_ccpp_cece_control): MET's tracer totals, tracer by tracer at every step. This is the comparison that
# reaches dust, wet deposition and the two chemistry schemes; the pairs above and in protos/met_catchem do not.
#
# Measured over the two hours on the cloud builder, 2026-12-22 (runbook.md section 30): dust 1.783e-4 on all
# five bins, so2 9.094e-5, so4 6.412e-5, no3 and oh 1.036e-5, h2o2 1.028e-5, sea salt and the carbon tracers
# 2.8e-6 to 2.9e-6. Over the day (label wm, 2026-12-28): so2 2.223e-4, dust 1.891e-4, so4 6.412e-5, the
# carbon tracers 1.3e-5 to 1.6e-5, no3, oh and h2o2 1.04e-5, sea salt 5.9e-6.
# Probe runs with temporary edits took them apart (runbook.md section 30):
# - CATChem's CCPP conversion module and its core define dry air differently: gas constant 287.05 against
#   287.0, molar mass 28.9647 against 28.9644, and the water-vapour factor of moist air density Rv/Rd - 1 with
#   Rv 461.5 against (28.9644/18.016) - 1. With the three made consistent: dust 2.3e-8, no3, oh and h2o2 at
#   rounding or 1.5e-9, carbon at most 1.4e-7, so4 3.5e-6, sea salt 2.5e-7, so2 3.4e-5.
# - That so2 remainder (about 4e-6 of the burden more each step through CCPP) is half in the so4chem process
#   and half in drydep: without so4chem it is 1.9e-5, without both it is 9.5e-16.
# - The pathways order the processes differently (the cap follows the config's run_phases: seasalt, dust,
#   carbchem, settling, drydep, so4chem, wetdep; the suite runs seasalt, dust, wetdep, settling, drydep,
#   so4chem, carbchem); the cap run in the suite's order changed so2, so4 and dust in no digit shown. Wet
#   deposition changes nothing either: MET's precipitation is zero.
# The tolerance is the two hours' largest difference with half as much again; the day's largest is 1.35 times
# under it.
set(PROTOS_CCPP_CONTROL_TOTALS_RTOL 3e-4 CACHE STRING "Relative tolerance of the no-CHM control run's tracer totals against the cap's control run")
# All of them: the fourteen of the analytic set and the five dust bins the realistic set adds, which are
# non-zero only because the dust scheme emits on the mock soil (tools/realistic_defaults.py).
set(PROTOS_CCPP_CONTROL_TOTALS_NONZERO 19 CACHE STRING "How many of MET's tracers are non-zero in the control runs")

# The cap's set for the same two hours. Its day is protos/cece_met_catchem's run under label wm.
set(_ctl_cap_set catchem_cece_control)
set(_run_ctl_cap ${CMAKE_CURRENT_BINARY_DIR}/run_wm_${_ctl_cap_set}_cap_np6)
protos_rung_run(
  NAME wm_${_ctl_cap_set}_cap
  RUNG ${_ctl_cap_set}
  SET configs/wm/${_ctl_cap_set}
  RESOLUTION C48_realistic
  RUN_DIR ${_run_ctl_cap}
  PETS 6
  HOURS 2
  PASS "wm_${_ctl_cap_set}: completed 10 steps"
  FAIL NONE
  TEE wm_stdout.txt
  FIXTURES mockdata_realistic
  LABELS ci
  TIMEOUT 600
)
set_tests_properties(proto_wm_${_ctl_cap_set}_cap PROPERTIES ENVIRONMENT_MODIFICATION "OMP_NUM_THREADS=unset:")
file(
  WRITE ${CMAKE_CURRENT_BINARY_DIR}/stdout_wm_${_ctl_cap_set}_cap.spec
  "forbid CATChem ERROR
forbid ERROR LOCATION
require wm_${_ctl_cap_set}: completed 10 steps
"
)
add_test(
  NAME stdout_wm_${_ctl_cap_set}_cap
  COMMAND
    ${CMAKE_COMMAND} -DRUN_DIR=${_run_ctl_cap} -DFILES=wm_stdout.txt
    -DSPEC=${CMAKE_CURRENT_BINARY_DIR}/stdout_wm_${_ctl_cap_set}_cap.spec -P ${_log_check}
)
set_tests_properties(
  stdout_wm_${_ctl_cap_set}_cap
  PROPERTIES FIXTURES_REQUIRED wm_${_ctl_cap_set}_cap_run LABELS ci TIMEOUT 120
)

# ccpp_control_totals(<suffix> <label> <cap run directory> <cap run fixture>): the comparison and its failure case.
function(ccpp_control_totals suffix label cap_run cap_fixture)
  set(
    _totals
    ${UV_EXECUTABLE} run --no-sync python -m tools.check_tracer_totals --expected ${cap_run} --actual
    ${CMAKE_CURRENT_BINARY_DIR}/run_wm_${_ctl_set}${suffix}_np6
  )
  set(_both "${cap_fixture};wm_${_ctl_set}${suffix}_run")
  add_test(
    NAME wm_${_ctl_set}${suffix}_totals_match_the_cap
    COMMAND ${_totals} --rtol ${PROTOS_CCPP_CONTROL_TOTALS_RTOL}
    WORKING_DIRECTORY ${PROJECT_SOURCE_DIR}
  )
  set_tests_properties(
    wm_${_ctl_set}${suffix}_totals_match_the_cap
    PROPERTIES
      FIXTURES_REQUIRED "${_both}"
      PASS_REGULAR_EXPRESSION "${PROTOS_CCPP_CONTROL_TOTALS_NONZERO} of [0-9]+ tracers are non-zero"
      FAIL_REGULAR_EXPRESSION "above --rtol|above --atol"
      LABELS ${label}
      TIMEOUT 120
  )
  add_test(
    NAME wm_${_ctl_set}${suffix}_totals_differ_at_zero_tolerance
    COMMAND ${_totals} --rtol 0
    WORKING_DIRECTORY ${PROJECT_SOURCE_DIR}
  )
  set_tests_properties(
    wm_${_ctl_set}${suffix}_totals_differ_at_zero_tolerance
    PROPERTIES
      FIXTURES_REQUIRED "${_both}"
      PASS_REGULAR_EXPRESSION "[a-z0-9]+ differs by [0-9.e+-]+ at 2021-03-2[23]T[0-9:+]+ \\(expected [0-9.e+-]+, actual [0-9.e+-]+\\), above --rtol 0.000e\\+00"
      LABELS ${label}
      TIMEOUT 120
  )
endfunction()

ccpp_control_totals("" ci ${_run_ctl_cap} wm_${_ctl_cap_set}_cap_run)
ccpp_control_totals(
  _day wm ${PROJECT_BINARY_DIR}/protos/cece_met_catchem/run_wm_${_ctl_cap_set}_np6 wm_${_ctl_cap_set}_run
)
