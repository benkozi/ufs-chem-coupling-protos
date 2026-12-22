# Prototype met_catchem: the NUOPC driver, the analytic MET provider and CATChem's cap on the
# cubed-sphere grid read from the task-2 mosaic; the ladder's rung `met_catchem`. See runbook.md sections 9
# and 24. The same esmApp serves every prototype (the staged ufs.configure's EARTH_component_list picks the
# children; cece_met lives in protos/cece_met/).

add_executable(
  esmApp
  esmApp.F90
  proto_driver.F90
  proto_met.F90
  proto_met_analytic.F90
  proto_manifest.F90
  proto_totals.F90
)
# proto_ccpp (protos/ccpp): capgen's caps and CATChem's CCPP drivers, ahead of the CATChem archives they call.
target_link_libraries(esmApp PRIVATE proto_ccpp CATChem::cc_nuopc CECE::cece_nuopc_cap)
set_target_properties(
  esmApp
  PROPERTIES
    LINKER_LANGUAGE Fortran
    Fortran_MODULE_DIRECTORY ${CMAKE_CURRENT_BINARY_DIR}/mod
)
# gfortran's warnings and its switch for free-form lines over 132 columns; other compilers (ifx) take their
# defaults and are not handed gfortran's options.
target_compile_options(esmApp PRIVATE $<$<COMPILE_LANG_AND_ID:Fortran,GNU>:-Wall;-ffree-line-length-none>)

# Every manifest value the components read, printed by the Fortran reader.
add_test(
  NAME met_catchem_manifest_dump
  COMMAND
    ${MPIEXEC_EXECUTABLE} ${MPIEXEC_NUMPROC_FLAG} 1 ${MPIEXEC_PREFLAGS}
    $<TARGET_FILE:esmApp> --dump-manifest ${PROJECT_SOURCE_DIR}/data/C48/manifest.yaml
)
set_tests_properties(
  met_catchem_manifest_dump
  PROPERTIES
    FIXTURES_REQUIRED mockdata
    LABELS ci
    PASS_REGULAR_EXPRESSION "clock.n_levels=127"
    TIMEOUT 120
)

# The CCPP suites this executable holds (suites are build inputs under capgen): the ladder's, written by
# tools/ccpp_suite.py into protos/ccpp/suites. Printing them calls capgen's host cap, so the link carries the
# caps, CATChem's drivers and the CATChem archives behind them.
add_test(
  NAME esmapp_lists_ccpp_suites
  COMMAND ${MPIEXEC_EXECUTABLE} ${MPIEXEC_NUMPROC_FLAG} 1 ${MPIEXEC_PREFLAGS} $<TARGET_FILE:esmApp> --ccpp-suites
)
set_tests_properties(
  esmapp_lists_ccpp_suites
  PROPERTIES
    LABELS ci
    PASS_REGULAR_EXPRESSION "ccpp.suite=met_catchem_ccpp groups=catchem1,catchem2"
    FAIL_REGULAR_EXPRESSION "${PROTOS_EXIT_SIGNAL_REGEX}"
    TIMEOUT 120
)

# The suite files are the ladder's: a rung's processes changed without `python -m tools.ccpp_suite` leaves a
# stale file, which this names (the generated suite is a build input, so it is checked in, not written here).
add_test(
  NAME ccpp_suites_in_sync
  COMMAND ${UV_EXECUTABLE} run --no-sync python -m tools.ccpp_suite --check
  WORKING_DIRECTORY ${PROJECT_SOURCE_DIR}
)
set_tests_properties(ccpp_suites_in_sync PROPERTIES LABELS ci TIMEOUT 120)

# A prototype run: <pets> PETs in a run directory staged from the generated set gen/<set> (tests/genconfigs;
# CATChem writes catchem_diag/ there, ESMF its PET logs). <steps> is the pass criterion printed by esmApp.
# PASS replaces the default; other extra arguments go to protos_rung_run (RANKS, GRID_SOURCE, FAIL).
function(met_catchem_run name set res run_dir pets steps fixtures label timeout)
  cmake_parse_arguments(_opt "" "PASS" "" ${ARGN})
  if(NOT _opt_PASS)
    set(_opt_PASS "met_catchem: completed ${steps} steps")
  endif()
  protos_rung_run(
    NAME ${name}
    RUNG met_catchem
    SET ${PROJECT_BINARY_DIR}/gen/${set}
    RESOLUTION ${res}
    RUN_DIR ${CMAKE_CURRENT_BINARY_DIR}/${run_dir}
    PETS ${pets}
    PASS "${_opt_PASS}"
    FIXTURES ${fixtures}
    LABELS ${label}
    TIMEOUT ${timeout}
    ${_opt_UNPARSED_ARGUMENTS}
  )
endfunction()

met_catchem_run(met_catchem met_catchem_C48 C48 run_C48_np6 6 120 "mockdata;genconfigs_met_catchem" ci 1800)
# The file-free debug variant (analytic grid, no CATChem diagnostics) for machines whose amd64 emulation
# cannot run the image's HDF5 (Rosetta has no x87); never part of ci.
met_catchem_run(
  met_catchem_local met_catchem_C48_local C48 run_C48.local_np6 6 120 "mockdata;genconfigs_met_catchem_local" local 1800
  GRID_SOURCE analytic
)
met_catchem_run(met_catchem_np12 met_catchem_C48 C48 run_C48_np12 12 120 "mockdata;genconfigs_met_catchem" ci 1800)
met_catchem_run(met_catchem_c96 met_catchem_C96 C96 run_C96_np12 12 120 "mockdata_c96;genconfigs_met_catchem_c96" c96 7200)

# The PET rule: 4 ranks cannot give one DE per PET on six tiles; the driver says so and stops. The directory is
# staged for 6 PETs (staging refuses a count that is not a multiple of 6) and run on 4 ranks. The message
# must arrive through a normal termination: an MPI_Abort races the stdout forwarding (develop run 40597634701
# lost PET 0's line), so the abort banner fails the test.
met_catchem_run(
  met_catchem_bad_petcount met_catchem_C48 C48 run_C48_np4 6 120 "mockdata;genconfigs_met_catchem" ci 300
  RANKS 4
  PASS "PET count 4 must be a multiple of 6"
  FAIL "MPI_ABORT|ORTE_ERROR_LOG"
)

# --- CATChem through CCPP (issue #30, step 3) -----------------------------------------------------------------
# The same four processes (sea salt, wet deposition, settling, dry deposition) twice on the analytic
# meteorology: rung met_catchem_removal through CATChem's NUOPC cap, rung met_catchem_ccpp through CCPP with
# MET as the host, ATM alone in the run and the weather model's ATM-only driver file. Each run leaves
# met_tracer_totals.yaml (the global mass of every tracer after every step); the two files are compared.
# Registered with the realistic data set, which has the optics tables settling reads (tests/genconfigs).
#
# Label ci runs the first two hours (10 steps); label ccpp runs the day. The day costs 18 minutes on the cloud
# builder's node (287 s through the cap, 805 s through CCPP), which is why it is not in ci.
if(EXISTS ${PROJECT_SOURCE_DIR}/tools/defaults/manifest_realistic.yaml)
  set(_ccpp_day_steps 120)
  if(NOT "${PROTOS_REALISTIC_HOURS}" STREQUAL "")
    math(EXPR _ccpp_day_steps "${PROTOS_REALISTIC_HOURS} * 3600 / 720")
  endif()
  # The largest relative difference allowed between the two runs' totals: one decade above the largest
  # measured, 5.9e-06 over the day (runbook.md section 27 has the measurement and what the difference is).
  set(PROTOS_CCPP_TOTALS_RTOL 6e-5 CACHE STRING "Relative tolerance of the CCPP run's tracer totals against the cap run's")
  set(_log_check ${PROJECT_SOURCE_DIR}/tests/log_check.cmake)

  # ccpp_comparison(<suffix> <label> <steps> <timeout> [HOURS <n>]): both runs as met_catchem_removal<suffix>
  # and met_catchem_ccpp<suffix>, the CCPP run's log check and the totals comparison with its failure case.
  function(ccpp_comparison suffix label steps timeout)
    set(_run_cap ${CMAKE_CURRENT_BINARY_DIR}/run_removal${suffix}_C48_np6)
    set(_run_ccpp ${CMAKE_CURRENT_BINARY_DIR}/run_ccpp${suffix}_C48_np6)
    foreach(_rung IN ITEMS met_catchem_removal met_catchem_ccpp)
      if(_rung STREQUAL met_catchem_ccpp)
        set(_run ${_run_ccpp})
      else()
        set(_run ${_run_cap})
      endif()
      protos_rung_run(
        NAME ${_rung}${suffix}
        RUNG ${_rung}
        SET ${PROJECT_BINARY_DIR}/gen/${_rung}_C48
        RESOLUTION C48_realistic
        RUN_DIR ${_run}
        PETS 6
        PASS "${_rung}: completed ${steps} steps"
        FIXTURES "mockdata_realistic;genconfigs_${_rung}"
        LABELS ${label}
        TIMEOUT ${timeout}
        ${ARGN}
      )
    endforeach()

    # The CCPP run's own evidence: MET hosts the suite on each PET's block, keeps no export but its tracer
    # array (no component takes one), runs both phases from the one `ATM` line, and writes its totals.
    file(
      WRITE ${CMAKE_CURRENT_BINARY_DIR}/log_met_catchem_ccpp${suffix}.spec
      "require driver: MET hosts the CCPP suite met_catchem_ccpp, CATChem config CATChem_new_config.yml
count 6 PET[0-9]+ +MET: CCPP host, removed [0-9]+ unconnected exports and kept 1
count 6 PET[0-9]+ +MET: CCPP host started on 2304 columns x 127 layers, config CATChem_new_config.yml: suite met_catchem_ccpp groups catchem1,catchem2: 23 CATChem species, 23 constituents, 14 of 15 host tracers exchanged
require MET: run phase phase1 \\(exports filled\\) first entered at 2021-03-22T06:00:00
require MET: run phase phase2 \\(tracers taken, hosted imports totalled\\) first entered at 2021-03-22T06:00:00
grow MET: tracer seas3 area-weighted sum ([0-9.E+-]+) at
require MET: wrote met_tracer_totals.yaml with ${steps} records of 14 tracers
count 6 PET[0-9]+ +MET: CCPP host stopped suite met_catchem_ccpp
forbid ERROR
"
    )
    add_test(
      NAME log_met_catchem_ccpp${suffix}
      COMMAND
        ${CMAKE_COMMAND} -DRUN_DIR=${_run_ccpp} -DSPEC=${CMAKE_CURRENT_BINARY_DIR}/log_met_catchem_ccpp${suffix}.spec
        -P ${_log_check}
    )
    set_tests_properties(
      log_met_catchem_ccpp${suffix}
      PROPERTIES FIXTURES_REQUIRED met_catchem_ccpp${suffix}_run LABELS ${label} TIMEOUT 120
    )

    # The comparison: every tracer, every step.
    set(
      _totals
      ${UV_EXECUTABLE} run --no-sync python -m tools.check_tracer_totals --expected ${_run_cap} --actual ${_run_ccpp}
    )
    set(_both "met_catchem_removal${suffix}_run;met_catchem_ccpp${suffix}_run")
    add_test(
      NAME met_catchem_ccpp${suffix}_totals_match_the_cap
      COMMAND ${_totals} --rtol ${PROTOS_CCPP_TOTALS_RTOL}
      WORKING_DIRECTORY ${PROJECT_SOURCE_DIR}
    )
    set_tests_properties(
      met_catchem_ccpp${suffix}_totals_match_the_cap
      PROPERTIES
        FIXTURES_REQUIRED "${_both}"
        PASS_REGULAR_EXPRESSION "5 of 14 tracers are non-zero"
        FAIL_REGULAR_EXPRESSION "above --rtol|above --atol"
        LABELS ${label}
        TIMEOUT 120
    )
    # Its failure case, on the same two files: the pathways are not identical (their drivers differ in
    # constants), so a tolerance of zero names a tracer, a stamp and both totals.
    add_test(
      NAME met_catchem_ccpp${suffix}_totals_differ_at_zero_tolerance
      COMMAND ${_totals} --rtol 0
      WORKING_DIRECTORY ${PROJECT_SOURCE_DIR}
    )
    set_tests_properties(
      met_catchem_ccpp${suffix}_totals_differ_at_zero_tolerance
      PROPERTIES
        FIXTURES_REQUIRED "${_both}"
        PASS_REGULAR_EXPRESSION "seas[1-5] differs by [0-9.e+-]+ at 2021-03-2[23]T[0-9:+]+ \\(expected [0-9.e+-]+, actual [0-9.e+-]+\\), above --rtol 0.000e\\+00"
        LABELS ${label}
        TIMEOUT 120
    )
  endfunction()

  ccpp_comparison("" ci 10 600 HOURS 2)
  ccpp_comparison(_day ccpp ${_ccpp_day_steps} 1800)

  # A suite that is not compiled in: suites are build inputs under capgen, so a run can name only those
  # esmApp --ccpp-suites lists. The directory is staged with --fault unknown_suite; MET stops in its
  # initialization with the cap's message and where to look.
  set(_run_unknown ${CMAKE_CURRENT_BINARY_DIR}/run_ccpp_C48_np6_unknown_suite)
  protos_rung_run(
    NAME met_catchem_ccpp_unknown_suite_fails
    RUNG met_catchem_ccpp
    SET ${PROJECT_BINARY_DIR}/gen/met_catchem_ccpp_C48
    RESOLUTION C48_realistic
    RUN_DIR ${_run_unknown}
    PETS 6
    FAULT unknown_suite
    PASS "met_catchem_ccpp: Initialize( \\(user\\))? failed"
    FAIL "MPI_ABORT|ORTE_ERROR_LOG|completed [0-9]+ steps|${PROTOS_EXIT_SIGNAL_REGEX}"
    FIXTURES "mockdata_realistic;genconfigs_met_catchem_ccpp"
    LABELS ci
    TIMEOUT 300
  )
  file(
    WRITE ${CMAKE_CURRENT_BINARY_DIR}/log_met_catchem_ccpp_unknown_suite.spec
    "require MET: CCPP host: ccpp_host_init: .*met_catchem_ccpp_unknown.* \\(esmApp --ccpp-suites lists the suites compiled in\\)
"
  )
  add_test(
    NAME log_met_catchem_ccpp_unknown_suite
    COMMAND
      ${CMAKE_COMMAND} -DRUN_DIR=${_run_unknown}
      -DSPEC=${CMAKE_CURRENT_BINARY_DIR}/log_met_catchem_ccpp_unknown_suite.spec -P ${_log_check}
  )
  set_tests_properties(
    log_met_catchem_ccpp_unknown_suite
    PROPERTIES FIXTURES_REQUIRED met_catchem_ccpp_unknown_suite_fails_run LABELS ci TIMEOUT 120
  )

  # A run longer than the data: staging refuses --hours above the manifest's clock, and the driver refuses the
  # key itself (a directory staged with --fault run_hours, like a hand-edited one, gets that far).
  set(_run_bad_hours ${CMAKE_CURRENT_BINARY_DIR}/run_ccpp_C48_np6_bad_run_hours)
  protos_rung_run(
    NAME met_catchem_ccpp_bad_run_hours_fails
    RUNG met_catchem_ccpp
    SET ${PROJECT_BINARY_DIR}/gen/met_catchem_ccpp_C48
    RESOLUTION C48_realistic
    RUN_DIR ${_run_bad_hours}
    PETS 6
    FAULT run_hours
    PASS "met_catchem_ccpp: Initialize( \\(user\\))? failed"
    FAIL "MPI_ABORT|ORTE_ERROR_LOG|completed [0-9]+ steps|${PROTOS_EXIT_SIGNAL_REGEX}"
    FIXTURES "mockdata_realistic;genconfigs_met_catchem_ccpp"
    LABELS ci
    TIMEOUT 300
  )
  file(
    WRITE ${CMAKE_CURRENT_BINARY_DIR}/log_met_catchem_ccpp_bad_run_hours.spec
    "require driver: run_hours: [0-9]+ is not from 1 to the manifest's clock.duration_hours, [0-9]+
"
  )
  add_test(
    NAME log_met_catchem_ccpp_bad_run_hours
    COMMAND
      ${CMAKE_COMMAND} -DRUN_DIR=${_run_bad_hours}
      -DSPEC=${CMAKE_CURRENT_BINARY_DIR}/log_met_catchem_ccpp_bad_run_hours.spec -P ${_log_check}
  )
  set_tests_properties(
    log_met_catchem_ccpp_bad_run_hours
    PROPERTIES FIXTURES_REQUIRED met_catchem_ccpp_bad_run_hours_fails_run LABELS ci TIMEOUT 120
  )
endif()
