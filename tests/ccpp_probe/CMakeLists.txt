# ccpp_probe, label `ci`: capgen in this build, on a host and a scheme small enough to read (issue #30, step 2).
# The question it answers with a compiled run: does a scheme behind capgen's caps get the host's memory, or a
# copy? The host's array is a pointer component of a host type; a second array reaches the scheme through a
# list type the scheme defines (the shape of the emission fields, step 6). No ESMF, MPI or CATChem.
#
# The stand-in cases (standin/) are fresh configures that run cmake/ccpp_capgen.cmake without a compiler: one
# that passes and the function's failure cases.

include(ccpp_capgen)

protos_ccpp_capgen(
  HOST_NAME probe
  HOST_FILES ${CMAKE_CURRENT_SOURCE_DIR}/probe_host.meta ${CMAKE_CURRENT_SOURCE_DIR}/probe_driver.meta
  SCHEME_FILES ${CMAKE_CURRENT_SOURCE_DIR}/emis_probe.meta
  SUITES ${CMAKE_CURRENT_SOURCE_DIR}/probe_suite.xml
  KINDS kind_phys=REAL64
  OUTPUT_ROOT ${CMAKE_CURRENT_BINARY_DIR}/capgen
  OUT_SOURCES _probe_sources
)

add_executable(ccpp_probe ccpp_probe.F90 probe_host.F90 ${_probe_sources})
set_target_properties(
  ccpp_probe
  PROPERTIES LINKER_LANGUAGE Fortran Fortran_MODULE_DIRECTORY ${CMAKE_CURRENT_BINARY_DIR}/mod
)
# gfortran's options under gfortran only, as for esmApp (protos/met_catchem/CMakeLists.txt).
target_compile_options(ccpp_probe PRIVATE $<$<COMPILE_LANG_AND_ID:Fortran,GNU>:-ffree-line-length-none>)

add_test(NAME ccpp_probe_shares_host_memory COMMAND ccpp_probe)
set_tests_properties(
  ccpp_probe_shares_host_memory
  PROPERTIES LABELS ci PASS_REGULAR_EXPRESSION "ccpp_probe: done" FAIL_REGULAR_EXPRESSION "ccpp_probe: FAILED" TIMEOUT 60
)

# The failure cases. A host that hands the scheme a copy is caught by the values, not only by the addresses.
add_test(NAME ccpp_probe_refuses_a_copy COMMAND ccpp_probe copy)
set_tests_properties(
  ccpp_probe_refuses_a_copy
  PROPERTIES LABELS ci PASS_REGULAR_EXPRESSION "ccpp_probe: FAILED: the scheme did not write the host's array" TIMEOUT 60
)
# A suite that was not a build input is refused by the generated cap, by name.
add_test(NAME ccpp_probe_refuses_an_unknown_suite COMMAND ccpp_probe unknown-suite)
set_tests_properties(
  ccpp_probe_refuses_an_unknown_suite
  PROPERTIES LABELS ci PASS_REGULAR_EXPRESSION "ccpp_probe: FAILED: ccpp_register: .*unknown suite: nope" TIMEOUT 60
)

# cmake/ccpp_capgen.cmake on its own: a fresh configure per case (standin/CMakeLists.txt names them).
function(ccpp_capgen_case case)
  add_test(
    NAME ccpp_capgen_${case}
    COMMAND
      ${CMAKE_COMMAND} --fresh -S ${CMAKE_CURRENT_SOURCE_DIR}/standin -B ${CMAKE_CURRENT_BINARY_DIR}/standin_${case}
      -DCASE=${case} -DPROTOS_CMAKE_DIR=${PROJECT_SOURCE_DIR}/cmake
      -DPROTOS_CCPP_FRAMEWORK_DIR=${PROTOS_CCPP_FRAMEWORK_DIR} -DPROBE_DIR=${CMAKE_CURRENT_SOURCE_DIR}
  )
  set_tests_properties(ccpp_capgen_${case} PROPERTIES LABELS ci TIMEOUT 120)
endfunction()

# The probe's own inputs: judged by the configure's exit status and the source list it checks.
ccpp_capgen_case(probe)
# CMake wraps a long message at spaces, so each expression is the message's first words only.
ccpp_capgen_case(missing_host_variable)
set_tests_properties(ccpp_capgen_missing_host_variable PROPERTIES PASS_REGULAR_EXPRESSION "ccpp_capgen \\(host probe\\) failed")
ccpp_capgen_case(metadata_not_the_source)
set_tests_properties(ccpp_capgen_metadata_not_the_source PROPERTIES PASS_REGULAR_EXPRESSION "ccpp_validator \\(host probe\\) failed")
ccpp_capgen_case(no_framework)
set_tests_properties(ccpp_capgen_no_framework PROPERTIES PASS_REGULAR_EXPRESSION "ccpp-framework not found")
ccpp_capgen_case(no_suite)
set_tests_properties(ccpp_capgen_no_suite PROPERTIES PASS_REGULAR_EXPRESSION "protos_ccpp_capgen: SUITES")
ccpp_capgen_case(module_clash)
set_tests_properties(
  ccpp_capgen_module_clash
  PROPERTIES
    PASS_REGULAR_EXPRESSION "CCPP module clash:"
    FAIL_REGULAR_EXPRESSION "clean/catchem_api.mod|accepted a directory holding"
)
