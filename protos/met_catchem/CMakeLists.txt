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

# The CCPP suites this executable holds (suites are build inputs under capgen): the build suite of step 2,
# with its one group. Printing them calls capgen's host cap, so the link carries the caps, CATChem's drivers
# and the CATChem archives behind them.
add_test(
  NAME esmapp_lists_ccpp_suites
  COMMAND ${MPIEXEC_EXECUTABLE} ${MPIEXEC_NUMPROC_FLAG} 1 ${MPIEXEC_PREFLAGS} $<TARGET_FILE:esmApp> --ccpp-suites
)
set_tests_properties(
  esmapp_lists_ccpp_suites
  PROPERTIES
    LABELS ci
    PASS_REGULAR_EXPRESSION "ccpp.suite=proto_ccpp_build groups=catchem1"
    FAIL_REGULAR_EXPRESSION "${PROTOS_EXIT_SIGNAL_REGEX}"
    TIMEOUT 120
)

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
