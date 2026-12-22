# The superbuild: CECE and CATChem from the submodules, then the prototypes against those two build trees, as
# one CMake build. For a machine without the image (a module environment, HPC):
#   cmake -S superbuild -B build && cmake --build build --parallel 8 && ctest --test-dir build/protos -L ci
# The top-level CMakeLists.txt is unchanged and still the way to build the prototypes against two trees that
# exist already (the image: CECE_ROOT and CATCHEM_ROOT in the environment).
#
# Each of the three is an external project: it is configured and built exactly as it is standalone, in a tree
# of its own, and nothing of one leaks into another's CMake scope.
#   cece     extern/CECE        -> ${CECE_ROOT}/build      ENABLE_ESMF on, its test stack off
#   catchem  extern/CATChem     -> ${CATCHEM_ROOT}/build   the NUOPC cap, Kokkos on, MUSICA off, the installed
#                                                          yaml-cpp, its test stack off; Unix Makefiles
#   protos   the repository     -> <build>/protos          CECE_ROOT and CATCHEM_ROOT as above, and CATChem's
#                                                          source tree (its CCPP drivers are compiled by the
#                                                          prototypes: protos/ccpp); after both
# ${X_ROOT}/build is the layout cmake/cece_build_tree.cmake and cmake/catchem_build_tree.cmake read. The roots
# default inside this build directory and are never taken from the environment.
#
# What reaches the three configures, lowest precedence first:
# - the variables of PROTOS_SUPERBUILD_FORWARD that are set here (-DCMAKE_BUILD_TYPE=..., -DCMAKE_CXX_FLAGS=...,
#   the MPI launcher): one toolchain for all three. They travel as an initial cache, so a value may hold
#   spaces and lists. The compilers themselves come from CC, CXX and FC in the environment, as for any build.
# - each project's recipe, above;
# - PROTOS_CECE_CMAKE_ARGS, PROTOS_CATCHEM_CMAKE_ARGS, PROTOS_CMAKE_ARGS: more arguments for one project, as a
#   semicolon-separated list. They come last on its command line, where the last definition of a name wins.
#   A value that itself holds a semicolon cannot be written here; forward it instead.
# Each configure's output goes to <build>/logs/<target>-configure.log (shown when the configure fails).
cmake_minimum_required(VERSION 3.28)
project(ufs-chem-coupling-protos-superbuild LANGUAGES NONE)
include(ExternalProject)

cmake_path(ABSOLUTE_PATH CMAKE_CURRENT_SOURCE_DIR BASE_DIRECTORY / NORMALIZE OUTPUT_VARIABLE _here)
cmake_path(GET _here PARENT_PATH _repository)

set(PROTOS_SUPERBUILD_TARGETS "cece;catchem;protos" CACHE STRING "The targets to declare: cece, catchem, protos. Fewer for a build that holds some of the sources only")
set(PROTOS_CECE_SOURCE_DIR "${_repository}/extern/CECE" CACHE PATH "CECE's source tree")
set(PROTOS_CATCHEM_SOURCE_DIR "${_repository}/extern/CATChem" CACHE PATH "CATChem's source tree")
set(PROTOS_SOURCE_DIR "${_repository}" CACHE PATH "The prototypes' source tree (this repository)")
set(CECE_ROOT "${CMAKE_BINARY_DIR}/cece" CACHE PATH "CECE's root: its build tree is <root>/build")
set(CATCHEM_ROOT "${CMAKE_BINARY_DIR}/catchem" CACHE PATH "CATChem's root: its build tree is <root>/build")
set(PROTOS_CECE_CMAKE_ARGS "" CACHE STRING "More configure arguments for CECE, after its recipe (semicolon-separated)")
set(PROTOS_CATCHEM_CMAKE_ARGS "" CACHE STRING "More configure arguments for CATChem, after its recipe (semicolon-separated)")
set(PROTOS_CMAKE_ARGS "" CACHE STRING "More configure arguments for the prototypes (semicolon-separated)")
set(PROTOS_CECE_GENERATOR "" CACHE STRING "CECE's generator; empty: this build's")
set(PROTOS_CATCHEM_GENERATOR "Unix Makefiles" CACHE STRING "CATChem's generator: Ninja rejects the .mod files its two NUOPC targets both emit")
set(
  PROTOS_SUPERBUILD_FORWARD
  CMAKE_BUILD_TYPE
  CMAKE_C_COMPILER
  CMAKE_CXX_COMPILER
  CMAKE_Fortran_COMPILER
  CMAKE_C_FLAGS
  CMAKE_CXX_FLAGS
  CMAKE_Fortran_FLAGS
  CMAKE_PREFIX_PATH
  Kokkos_ROOT
  MPIEXEC_EXECUTABLE
  MPIEXEC_NUMPROC_FLAG
  MPIEXEC_PREFLAGS
  CACHE STRING "The variables handed to all three configures when they are set here"
)
if(NOT CMAKE_BUILD_TYPE)
  set(CMAKE_BUILD_TYPE RelWithDebInfo CACHE STRING "The build type of all three (the image's)" FORCE)
endif()

set(_known cece catchem protos)
foreach(_target IN LISTS PROTOS_SUPERBUILD_TARGETS)
  if(NOT _target IN_LIST _known)
    message(FATAL_ERROR "superbuild: unknown target '${_target}' in PROTOS_SUPERBUILD_TARGETS (the targets: ${_known})")
  endif()
endforeach()

# One toolchain for all three: the forwarded variables as -D<name>:STRING=<value> for an initial cache.
set(_forwarded "")
foreach(_variable IN LISTS PROTOS_SUPERBUILD_FORWARD)
  if(DEFINED ${_variable})
    list(APPEND _forwarded "-D${_variable}:STRING=${${_variable}}")
  endif()
endforeach()

# superbuild_project(<target> SOURCE <dir> BINARY <dir> [GENERATOR <name>] [DEPENDS <target>...] ARGS <arg>...)
# One external project: configured with the forwarded variables and ARGS, its configure logged, never
# installed, rebuilt on every build so that a source edit is picked up (its own build system decides what is
# out of date). A dependency that is not among the declared targets is left out: its tree is then expected to
# exist already.
function(superbuild_project target)
  cmake_parse_arguments(PARSE_ARGV 1 _project "" "SOURCE;BINARY;GENERATOR" "DEPENDS;ARGS")
  if(NOT target IN_LIST PROTOS_SUPERBUILD_TARGETS)
    return()
  endif()
  set(_generator "")
  if(_project_GENERATOR)
    set(_generator CMAKE_GENERATOR "${_project_GENERATOR}")
  endif()
  set(_depends "")
  foreach(_dependency IN LISTS _project_DEPENDS)
    if(_dependency IN_LIST PROTOS_SUPERBUILD_TARGETS)
      list(APPEND _depends ${_dependency})
    endif()
  endforeach()
  if(_depends)
    list(PREPEND _depends DEPENDS)
  endif()
  ExternalProject_Add(
    ${target}
    SOURCE_DIR "${_project_SOURCE}"
    BINARY_DIR "${_project_BINARY}"
    ${_generator}
    CMAKE_CACHE_ARGS ${_forwarded}
    CMAKE_ARGS ${_project_ARGS}
    ${_depends}
    INSTALL_COMMAND ""
    BUILD_ALWAYS ON
    LOG_CONFIGURE ON
    LOG_DIR "${CMAKE_BINARY_DIR}/logs"
    LOG_MERGED_STDOUTERR ON
    LOG_OUTPUT_ON_FAILURE ON
  )
  message(STATUS "superbuild: ${target}: ${_project_SOURCE} -> ${_project_BINARY}")
endfunction()

# A generator is named only where one is set: an empty one means this build's.
set(_cece_generator "")
if(PROTOS_CECE_GENERATOR)
  set(_cece_generator GENERATOR "${PROTOS_CECE_GENERATOR}")
endif()
set(_catchem_generator "")
if(PROTOS_CATCHEM_GENERATOR)
  set(_catchem_generator GENERATOR "${PROTOS_CATCHEM_GENERATOR}")
endif()

superbuild_project(
  cece
  SOURCE "${PROTOS_CECE_SOURCE_DIR}"
  BINARY "${CECE_ROOT}/build"
  ${_cece_generator}
  ARGS -DENABLE_ESMF=ON -DCECE_BUILD_TESTING=OFF ${PROTOS_CECE_CMAKE_ARGS}
)
superbuild_project(
  catchem
  SOURCE "${PROTOS_CATCHEM_SOURCE_DIR}"
  BINARY "${CATCHEM_ROOT}/build"
  ${_catchem_generator}
  ARGS
    -DCATCHEM_BUILD_NUOPC=ON
    -DCATCHEM_BUILD_TESTING=OFF
    -DCATCHEM_ENABLE_KOKKOS=ON
    -DCATCHEM_BUILD_MUSICA=OFF
    -DCATCHEM_USE_SYSTEM_YAML_CPP=ON
    ${PROTOS_CATCHEM_CMAKE_ARGS}
)
superbuild_project(
  protos
  SOURCE "${PROTOS_SOURCE_DIR}"
  BINARY "${CMAKE_BINARY_DIR}/protos"
  DEPENDS cece catchem
  ARGS
    "-DCECE_ROOT:PATH=${CECE_ROOT}" "-DCATCHEM_ROOT:PATH=${CATCHEM_ROOT}"
    "-DPROTOS_CATCHEM_SOURCE_DIR:PATH=${PROTOS_CATCHEM_SOURCE_DIR}" ${PROTOS_CMAKE_ARGS}
)
