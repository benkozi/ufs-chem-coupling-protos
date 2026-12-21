# Prototype cece_met: CECE on the cubed-sphere tile grid with MET as the consumer (task 4), the ladder's rung
# `cece_met` (tools/defaults/ladder.yaml). The executable is protos/met_catchem's esmApp; the configuration
# sets are generated (tests/genconfigs: gen/cece_met_<res>) and every run is made from a directory staged from
# one (cmake/rung.cmake). See runbook.md sections 10 and 24.

set(_set_c48 ${PROJECT_BINARY_DIR}/gen/cece_met_C48)

# The generated CECE YAML against CECE's own schema (scripts/validate_cece_config.py, standard library only;
# the generator ran it too, this is the independent check).
add_test(
  NAME cece_config_valid
  COMMAND
    ${UV_EXECUTABLE} run --no-sync python ${PROJECT_SOURCE_DIR}/extern/CECE/scripts/validate_cece_config.py
    ${_set_c48}/cece.yaml
  WORKING_DIRECTORY ${PROJECT_SOURCE_DIR}
)
set_tests_properties(cece_config_valid PROPERTIES FIXTURES_REQUIRED genconfigs_cece_met LABELS ci TIMEOUT 120)

# A prototype run: <pets> PETs on the <res> set in its own staged run directory; <steps> is the pass criterion.
# RUN_DIR and PASS replace the defaults; other extra arguments go to protos_rung_run (REGDECOMP, FAULT, FAIL).
function(cece_met_run name res pets steps fixtures label timeout)
  cmake_parse_arguments(_opt "" "RUN_DIR;PASS" "" ${ARGN})
  if(NOT _opt_RUN_DIR)
    set(_opt_RUN_DIR ${CMAKE_CURRENT_BINARY_DIR}/run_${res}_np${pets})
  endif()
  if(NOT _opt_PASS)
    set(_opt_PASS "cece_met: completed ${steps} steps")
  endif()
  protos_rung_run(
    NAME ${name}
    RUNG cece_met
    SET ${PROJECT_BINARY_DIR}/gen/cece_met_${res}
    RESOLUTION ${res}
    RUN_DIR ${_opt_RUN_DIR}
    PETS ${pets}
    PASS "${_opt_PASS}"
    FIXTURES ${fixtures}
    LABELS ${label}
    TIMEOUT ${timeout}
    ${_opt_UNPARSED_ARGUMENTS}
  )
endfunction()

cece_met_run(cece_met C48 6 120 "mockdata;genconfigs_cece_met" ci 1800)
cece_met_run(cece_met_c96 C96 6 120 "mockdata_c96;genconfigs_cece_met_c96" c96 7200)

# Several DEs per tile (CECE issue 163): only a DE on both upper edges of its tile owns its whole corner ring;
# CECE's cap closes the others with a halo of the corner coordinates. 12 PETs is the driver's default 1 x 2
# DEs per tile; the C96 case is 2 x 2 on 24 PETs (staged with --regdecomp), run on request like every c96 test.
cece_met_run(cece_met_np12 C48 12 120 "mockdata;genconfigs_cece_met" ci 1800)
cece_met_run(
  cece_met_c96_np24 C96 24 120 "mockdata_c96;genconfigs_cece_met_c96" c96 7200
  REGDECOMP 2 2
  RUN_DIR ${CMAKE_CURRENT_BINARY_DIR}/run_C96_2x2_np24
)

# Issue 16: CECE takes its grid from MET's realized tracer field (CECE_SetHostGeometry), not from a grid the
# driver attaches. The cap's provenance lines are the evidence, on the PET logs. Issue 21: the template's
# run sequence is the weather model's, and the driver adds the connector that feeds MET's hosted import.
set(_log_check ${PROJECT_SOURCE_DIR}/tests/log_check.cmake)
file(
  WRITE ${CMAKE_CURRENT_BINARY_DIR}/log_cece_met.spec
  [=[
require \[Cap\] grid source: host field ATM/inst_tracer_mass_frac \(tileCount=6, local DE [0-5] of tile [1-6]\)
require \[Cap\] Host grid block: .* \(48x48\), corners 49x49
forbid \[Cap\] Parent grid:
forbid \[Cap\] No parent grid or mesh
require MET: run phase phase1 \(exports filled\) first entered at 2021-03-22T06:00:00
require MET: run phase phase2 \(tracers taken, hosted imports totalled\) first entered at 2021-03-22T06:00:00
forbid MET: no default run phase
require MET: hosted import extemis_anthro_NO ShareStatusField=shared
require driver: MET hosts 1 import\(s\) from met_hosted_imports::
require driver: run sequence line "CECE -> ATM" added before "ATM phase2" \(1 hosted import\(s\)\)
]=]
)
add_test(
  NAME log_cece_met
  COMMAND
    ${CMAKE_COMMAND} -DRUN_DIR=${CMAKE_CURRENT_BINARY_DIR}/run_C48_np6
    -DSPEC=${CMAKE_CURRENT_BINARY_DIR}/log_cece_met.spec -P ${_log_check}
)
set_tests_properties(log_cece_met PROPERTIES FIXTURES_REQUIRED cece_met_run LABELS ci TIMEOUT 120)

# The 12-PET run: every PET reports a 48x24 block with its closed 49x25 corner ring, and the lower DE of each
# tile reports the corner row it received from the upper one.
file(
  WRITE ${CMAKE_CURRENT_BINARY_DIR}/log_cece_met_np12.spec
  [=[
require \[Cap\] grid source: host field ATM/inst_tracer_mass_frac \(tileCount=6, local DE [0-9]+ of tile [1-6]\)
count 12 PET[0-9]+ +\[Cap\] Host grid block: .* \(48x24\), corners 49x25
count 6 PET[0-9]+ +\[CapGrid\] corner ring: 1176 corners owned, 49 from neighbouring DEs
count 6 PET[0-9]+ +\[CapGrid\] corner ring: 1225 corners owned, 0 from neighbouring DEs
forbid open corner ring
require MET: hosted import extemis_anthro_NO ShareStatusField=shared
]=]
)
add_test(
  NAME log_cece_met_np12
  COMMAND
    ${CMAKE_COMMAND} -DRUN_DIR=${CMAKE_CURRENT_BINARY_DIR}/run_C48_np12
    -DSPEC=${CMAKE_CURRENT_BINARY_DIR}/log_cece_met_np12.spec -P ${_log_check}
)
set_tests_properties(log_cece_met_np12 PROPERTIES FIXTURES_REQUIRED cece_met_np12_run LABELS ci TIMEOUT 120)

# The component-order rule's failure case: the driver runs each initialize phase over its children in
# EARTH_component_list order, so with CECE listed before ATM (the label of MET, the analytic provider) the cap
# finds its tracer field unrealized and says so. esmApp prints only the failing phase; the named error is
# checked on the PET logs. The directory is staged with --fault component_order (the generator refuses the order).
set(_run_bad_order ${CMAKE_CURRENT_BINARY_DIR}/run_C48_np6_bad_order)
cece_met_run(
  cece_met_bad_order_fails C48 6 120 "mockdata;genconfigs_cece_met" ci 300
  FAULT component_order
  RUN_DIR ${_run_bad_order}
  PASS "cece_met: Initialize( \\(user\\))? failed"
  FAIL "MPI_ABORT|ORTE_ERROR_LOG|completed [0-9]+ steps|${PROTOS_EXIT_SIGNAL_REGEX}"
)
file(
  WRITE ${CMAKE_CURRENT_BINARY_DIR}/log_cece_met_bad_order.spec
  [=[
require \[Cap\] host geometry field inst_tracer_mass_frac of ATM is not realized; the host must precede CECE
]=]
)
add_test(
  NAME log_cece_met_bad_order
  COMMAND
    ${CMAKE_COMMAND} -DRUN_DIR=${_run_bad_order} -DSPEC=${CMAKE_CURRENT_BINARY_DIR}/log_cece_met_bad_order.spec
    -P ${_log_check}
)
set_tests_properties(
  log_cece_met_bad_order
  PROPERTIES FIXTURES_REQUIRED cece_met_bad_order_fails_run LABELS ci TIMEOUT 120
)

# The phase-order rule's failure case: a runSeq:: that runs `ATM phase2` before `ATM phase1` stops in the first
# step with MET's own message (the ladder refuses such a sequence; a directory staged with --fault phase_order,
# like a hand-written file, gets this far). The driver's connector line then precedes `ATM phase2` at the top.
set(_run_bad_phase ${CMAKE_CURRENT_BINARY_DIR}/run_C48_np6_bad_phase_order)
cece_met_run(
  cece_met_bad_phase_order_fails C48 6 120 "mockdata;genconfigs_cece_met" ci 300
  FAULT phase_order
  RUN_DIR ${_run_bad_phase}
  PASS "cece_met: Run( \\(user\\))? failed"
  FAIL "MPI_ABORT|ORTE_ERROR_LOG|completed [0-9]+ steps|${PROTOS_EXIT_SIGNAL_REGEX}"
)
file(
  WRITE ${CMAKE_CURRENT_BINARY_DIR}/log_cece_met_bad_phase_order.spec
  [=[
require MET: run phase phase2 entered before phase1 in this step
forbid MET: run phase phase2 \(tracers taken
]=]
)
add_test(
  NAME log_cece_met_bad_phase_order
  COMMAND
    ${CMAKE_COMMAND} -DRUN_DIR=${_run_bad_phase} -DSPEC=${CMAKE_CURRENT_BINARY_DIR}/log_cece_met_bad_phase_order.spec
    -P ${_log_check}
)
set_tests_properties(
  log_cece_met_bad_phase_order
  PROPERTIES FIXTURES_REQUIRED cece_met_bad_phase_order_fails_run LABELS ci TIMEOUT 120
)

# Conservation: MET's totals against the task-2 inventory totals at the hourly record times (where CECE's
# linear interpolation equals the record). The tolerance is the measured AXIS consd error, rounded up
# (runbook section 10); the tight-tolerance registration is the rule's failure case.
set(_checker ${UV_EXECUTABLE} run --no-sync python -m tools.check_conservation
    --expected ${PROJECT_SOURCE_DIR}/data/C48/inventories/totals.yaml
    --actual ${CMAKE_CURRENT_BINARY_DIR}/run_C48_np6/met_import_totals.yaml
    --category anthro --variable NO)
# Measured 2026-10-27 on the cloud builder: max relative error 1.529e-6 (02:00 next day); rounded up.
add_test(NAME conservation_cece COMMAND ${_checker} --rtol 2e-6 WORKING_DIRECTORY ${PROJECT_SOURCE_DIR})
set_tests_properties(
  conservation_cece
  PROPERTIES FIXTURES_REQUIRED "mockdata;cece_met_run" LABELS ci TIMEOUT 120
)
# The same check and tolerance on the 12-PET run, and MET's totals of the two runs against each other at every
# coupling step: a cell's weights do not depend on the block it sits in, so only the order of the global sum
# differs between 6 and 12 PETs.
add_test(
  NAME conservation_cece_np12
  COMMAND
    ${UV_EXECUTABLE} run --no-sync python -m tools.check_conservation --expected
    ${PROJECT_SOURCE_DIR}/data/C48/inventories/totals.yaml --actual
    ${CMAKE_CURRENT_BINARY_DIR}/run_C48_np12/met_import_totals.yaml --category anthro --variable NO --rtol 2e-6
  WORKING_DIRECTORY ${PROJECT_SOURCE_DIR}
)
set_tests_properties(
  conservation_cece_np12
  PROPERTIES FIXTURES_REQUIRED "mockdata;cece_met_np12_run" LABELS ci TIMEOUT 120
)
add_test(
  NAME totals_cece_np12_equal_np6
  COMMAND
    ${UV_EXECUTABLE} run --no-sync python -m tools.check_conservation --expected
    ${CMAKE_CURRENT_BINARY_DIR}/run_C48_np6/met_import_totals.yaml --actual
    ${CMAKE_CURRENT_BINARY_DIR}/run_C48_np12/met_import_totals.yaml --category anthro --variable NO --rtol 1e-12
  WORKING_DIRECTORY ${PROJECT_SOURCE_DIR}
)
set_tests_properties(
  totals_cece_np12_equal_np6
  PROPERTIES FIXTURES_REQUIRED "cece_met_run;cece_met_np12_run" LABELS ci TIMEOUT 120
)
add_test(NAME conservation_cece_tight_tolerance_fails COMMAND ${_checker} --rtol 1e-15 WORKING_DIRECTORY ${PROJECT_SOURCE_DIR})
set_tests_properties(
  conservation_cece_tight_tolerance_fails
  PROPERTIES
    FIXTURES_REQUIRED "mockdata;cece_met_run"
    LABELS ci
    PASS_REGULAR_EXPRESSION "exceeds rtol"
    TIMEOUT 120
)
