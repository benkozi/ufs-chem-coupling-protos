# Smoke tests, label `ci`: they prove what every prototype depends on (an MPI launch as root in the
# container, ESMF found and linked) and keep the ctest CI job green before the first prototype lands.

add_executable(mpi_smoke mpi_smoke.c)
target_link_libraries(mpi_smoke PRIVATE MPI::MPI_C)
add_test(
  NAME mpi_smoke
  COMMAND
    ${MPIEXEC_EXECUTABLE} ${MPIEXEC_NUMPROC_FLAG} 2 ${MPIEXEC_PREFLAGS}
    $<TARGET_FILE:mpi_smoke>
)
set_tests_properties(
  mpi_smoke
  PROPERTIES
    PASS_REGULAR_EXPRESSION "ranks=2"
    LABELS ci
    TIMEOUT 120
)

# The ESMF the build was configured with (FindESMF reads major, minor and revision from esmf.mk) is the one
# the executable must report at run time: 8.9.1 in the image, whatever a module environment provides elsewhere.
if(NOT ESMF_VERSION MATCHES "^[0-9]+\\.[0-9]+\\.[0-9]+$")
  message(FATAL_ERROR "cannot read the ESMF version from ${ESMFMKFILE} (got '${ESMF_VERSION}')")
endif()
string(REPLACE "." "\\." _esmf_version_regex "${ESMF_VERSION}")

add_executable(esmf_version esmf_version.F90)
# MPI::MPI_CXX: static libesmf.a uses the MPI C++ bindings (libmpi_cxx), which the Fortran
# target does not carry and esmf.mk leaves to the compiler wrappers.
target_link_libraries(esmf_version PRIVATE esmf MPI::MPI_Fortran MPI::MPI_CXX)
add_test(
  NAME esmf_version
  COMMAND
    ${MPIEXEC_EXECUTABLE} ${MPIEXEC_NUMPROC_FLAG} 1 ${MPIEXEC_PREFLAGS}
    $<TARGET_FILE:esmf_version>
)
set_tests_properties(
  esmf_version
  PROPERTIES
    PASS_REGULAR_EXPRESSION "esmf_version: major\\.minor\\.revision=${_esmf_version_regex} string="
    LABELS ci
    TIMEOUT 120
)

# The failure case: the same executable against a version no ESMF has must not pass.
add_test(
  NAME esmf_version_other_fails
  COMMAND
    ${MPIEXEC_EXECUTABLE} ${MPIEXEC_NUMPROC_FLAG} 1 ${MPIEXEC_PREFLAGS}
    $<TARGET_FILE:esmf_version>
)
set_tests_properties(
  esmf_version_other_fails
  PROPERTIES
    PASS_REGULAR_EXPRESSION "esmf_version: major\\.minor\\.revision=0\\.0\\.0 string="
    WILL_FAIL TRUE
    LABELS ci
    TIMEOUT 120
)
