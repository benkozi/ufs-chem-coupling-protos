# CATChem from its build tree: the imported target CATChem::cc_nuopc.
#
# CATChem is built once with CATCHEM_BUILD_NUOPC=ON (the image: Dockerfile stage `catchem`) and its build tree
# is kept at ${CATCHEM_ROOT}/build. There is no CMake package to find: CATChem has no install(EXPORT), and its
# install tree lacks the API, core, GOCART2G and utilities archives. libcc_nuopc.a itself holds only the nine
# cap/driver objects; everything it references lives in the archives below, which CATChem links as PRIVATE
# dependencies of the cc_nuopc target (CATChem CMakeLists.txt:552-629). An executable outside CATChem's tree
# therefore links the whole set. The archives go into one linker group because the process libraries, the
# core and the vendored yaml-cpp reference each other in both directions. ESMF (with netCDF-Fortran and the
# C++ runtime, from esmf.mk) and the MPI Fortran, C and C++ bindings (libesmf.a uses the C++ bindings) come
# last.
#
# Two things differ between builds of CATChem, and the link set follows the tree it is given:
# - yaml-cpp. A NUOPC build compiles CATChem's vendored copy (namespace catchem_yaml, so it cannot clash with
#   the yaml-cpp ESMF embeds, namespace YAML) and leaves the archive in the tree, unless it was configured with
#   CATCHEM_USE_SYSTEM_YAML_CPP=ON (a module environment that provides yaml-cpp): then the tree has no archive
#   and the installed yaml-cpp is linked, the one find_package(yaml-cpp) finds here.
# - Kokkos. With CATCHEM_ENABLE_KOKKOS=ON (read from the tree's CMakeCache.txt) cc_nuopc's closure also holds
#   Kokkos, OpenMP when Kokkos has that backend, and libdl (CATChem CMakeLists.txt:591-609).
#
# CATCHEM_ROOT: cache variable, default from the environment (the image sets CATCHEM_ROOT=/opt/catchem).

set(CATCHEM_ROOT "$ENV{CATCHEM_ROOT}" CACHE PATH "CATChem source/build/install root (the image sets /opt/catchem)")
if(NOT CATCHEM_ROOT)
  message(FATAL_ERROR "CATCHEM_ROOT is not set: point it at the CATChem root holding build/ (the image sets /opt/catchem)")
endif()

set(_catchem_build "${CATCHEM_ROOT}/build")
set(_catchem_mod_dir "${_catchem_build}/include")

# Dependency order: the cap, the Fortran API, the process libraries, the C++ core, the externals.
set(
  _catchem_archives
  "${_catchem_build}/libcc_nuopc.a"
  "${_catchem_build}/src/api/libCATChem.a"
  "${_catchem_build}/src/process/seasalt/libCATChem_process_seasalt.a"
  "${_catchem_build}/src/process/dust/libCATChem_process_dust.a"
  "${_catchem_build}/src/process/drydep/libCATChem_process_drydep.a"
  "${_catchem_build}/src/process/wetdep/libCATChem_process_wetdep.a"
  "${_catchem_build}/src/process/settling/libCATChem_process_settling.a"
  "${_catchem_build}/src/process/so4chem/libCATChem_process_so4chem.a"
  "${_catchem_build}/src/process/carbchem/libCATChem_process_carbchem.a"
  "${_catchem_build}/src/core/libCATChem_core_cpp.a"
  "${_catchem_build}/src/external/libcatchem_utilities.a"
  "${_catchem_build}/src/external/libGOCART2G.a"
)

foreach(_archive IN LISTS _catchem_archives)
  if(NOT EXISTS "${_archive}")
    message(FATAL_ERROR "CATChem archive not found: ${_archive} (is CATCHEM_ROOT=${CATCHEM_ROOT} a CATChem tree built with CATCHEM_BUILD_NUOPC=ON?)")
  endif()
endforeach()
if(NOT EXISTS "${_catchem_mod_dir}/cc_nuopc.mod")
  message(FATAL_ERROR "CATChem module directory not found: ${_catchem_mod_dir}/cc_nuopc.mod")
endif()

# What follows the archive group: the libraries the archives reference and do not hold.
set(_catchem_externals "")

# yaml-cpp: the tree's vendored archive (inside the group), else the installed package.
set(_catchem_vendored_yamlcpp "${_catchem_build}/_deps/yaml-cpp-build/libyaml-cpp.a")
if(EXISTS "${_catchem_vendored_yamlcpp}")
  list(APPEND _catchem_archives "${_catchem_vendored_yamlcpp}")
  set(_catchem_yamlcpp_note "vendored yaml-cpp")
else()
  find_package(yaml-cpp QUIET)
  if(TARGET yaml-cpp::yaml-cpp)
    list(APPEND _catchem_externals yaml-cpp::yaml-cpp)
  elseif(TARGET yaml-cpp)
    list(APPEND _catchem_externals yaml-cpp)
  else()
    message(FATAL_ERROR "CATChem's yaml-cpp not found: ${_catchem_build} has no _deps/yaml-cpp-build/libyaml-cpp.a (a tree configured with CATCHEM_USE_SYSTEM_YAML_CPP=ON) and find_package(yaml-cpp) found none in this environment")
  endif()
  set(_catchem_yamlcpp_note "installed yaml-cpp ${yaml-cpp_VERSION} from ${yaml-cpp_DIR}")
endif()

# Kokkos: as the tree was configured. A tree without a cache is taken as a Kokkos-off build.
set(_catchem_kokkos OFF)
if(EXISTS "${_catchem_build}/CMakeCache.txt")
  file(STRINGS "${_catchem_build}/CMakeCache.txt" _catchem_kokkos_line REGEX "^CATCHEM_ENABLE_KOKKOS:[A-Z]+=")
  if(_catchem_kokkos_line MATCHES "=(.*)$" AND CMAKE_MATCH_1)
    set(_catchem_kokkos ON)
  endif()
else()
  message(WARNING "no CMakeCache.txt in ${_catchem_build}: CATChem is linked as a build with CATCHEM_ENABLE_KOKKOS=OFF")
endif()
if(_catchem_kokkos)
  # One Kokkos for both models: the lookup cece_build_tree.cmake makes.
  if(NOT Kokkos_ROOT AND DEFINED ENV{KOKKOS_ROOT})
    set(Kokkos_ROOT "$ENV{KOKKOS_ROOT}")
  endif()
  find_package(Kokkos REQUIRED)
  list(APPEND _catchem_externals Kokkos::kokkos)
  if(Kokkos_ENABLE_OPENMP OR "OPENMP" IN_LIST Kokkos_DEVICES)
    find_package(OpenMP REQUIRED COMPONENTS CXX)
    list(APPEND _catchem_externals OpenMP::OpenMP_CXX)
  endif()
  list(APPEND _catchem_externals ${CMAKE_DL_LIBS})
endif()

find_package(MPI REQUIRED COMPONENTS Fortran C CXX)

set(
  _catchem_link
  -Wl,--start-group
  ${_catchem_archives}
  -Wl,--end-group
  ${_catchem_externals}
  esmf
  MPI::MPI_Fortran
  MPI::MPI_C
  MPI::MPI_CXX
)
add_library(CATChem::cc_nuopc INTERFACE IMPORTED)
set_target_properties(
  CATChem::cc_nuopc
  PROPERTIES INTERFACE_INCLUDE_DIRECTORIES "${_catchem_mod_dir}" INTERFACE_LINK_LIBRARIES "${_catchem_link}"
)
list(LENGTH _catchem_archives _catchem_archive_count)
message(STATUS "CATChem build tree: ${_catchem_build} (${_catchem_archive_count} archives, modules in ${_catchem_mod_dir})")
message(STATUS "CATChem link set: ${_catchem_yamlcpp_note}; Kokkos ${_catchem_kokkos}")

unset(_catchem_archives)
unset(_catchem_archive_count)
unset(_catchem_externals)
unset(_catchem_link)
unset(_catchem_vendored_yamlcpp)
unset(_catchem_yamlcpp_note)
unset(_catchem_kokkos)
unset(_catchem_kokkos_line)
unset(_catchem_build)
unset(_catchem_mod_dir)
