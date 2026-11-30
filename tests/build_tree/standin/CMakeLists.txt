# Stand-in build trees for cmake/catchem_build_tree.cmake and cmake/cece_build_tree.cmake: empty files at the
# paths the two modules link, stub packages for what they look up, and assertions on the link sets they
# produce. No compiler runs (LANGUAGES NONE), so the cases configure anywhere, on a Mac too:
#   cmake --fresh -S tests/build_tree/standin -B <dir> -DCASE=<case> -DPROTOS_CMAKE_DIR=<repository>/cmake
# The cases (registered as CTest tests in tests/build_tree/CMakeLists.txt):
#   image                 the trees the image builds: CATChem with Kokkos off and its vendored yaml-cpp, CECE
#                         with the kokkos-kernels it fetched
#   environment           the trees a module environment gives (HPC): CATChem with Kokkos on and an installed
#                         yaml-cpp, CECE with an installed kokkos-kernels; neither archive is in the tree
#   no_kokkoskernels      environment, without a kokkos-kernels package: the failure case of CECE's rule
#   no_yaml_cpp           environment, without a yaml-cpp package: the failure case of CATChem's rule
cmake_minimum_required(VERSION 3.28)
project(build_tree_standin LANGUAGES NONE)

set(_cases image environment no_kokkoskernels no_yaml_cpp)
if(NOT CASE IN_LIST _cases OR NOT PROTOS_CMAKE_DIR)
  message(
    FATAL_ERROR
    "build_tree: usage: cmake --fresh -S tests/build_tree/standin -B <dir> -DCASE=<${_cases}> -DPROTOS_CMAKE_DIR=<repository>/cmake"
  )
endif()

# Names here start with _standin_ where a module has a variable of the same meaning: the modules unset theirs.
set(_root ${CMAKE_BINARY_DIR}/trees)
file(REMOVE_RECURSE ${_root})

# MPI and OpenMP are find modules that need a compiler: stubs with the imported targets the modules link.
list(PREPEND CMAKE_MODULE_PATH ${CMAKE_CURRENT_SOURCE_DIR}/stubs)

# The packages of the environment, as config stubs. Each is found only where a case sets its <name>_DIR.
set(_packages ${_root}/packages)
file(
  WRITE ${_packages}/Kokkos/KokkosConfig.cmake
  [=[
if(NOT TARGET Kokkos::kokkos)
  add_library(Kokkos::kokkos INTERFACE IMPORTED)
endif()
set(Kokkos_DEVICES "OPENMP;SERIAL")
]=]
)
file(
  WRITE ${_packages}/KokkosKernels/KokkosKernelsConfig.cmake
  [=[
if(NOT TARGET Kokkos::kokkoskernels)
  add_library(Kokkos::kokkoskernels INTERFACE IMPORTED)
endif()
]=]
)
file(
  WRITE ${_packages}/yaml-cpp/yaml-cpp-config.cmake
  [=[
if(NOT TARGET yaml-cpp::yaml-cpp)
  add_library(yaml-cpp::yaml-cpp INTERFACE IMPORTED)
endif()
]=]
)
# Every case has a Kokkos (CECE always links it). The other two are off unless the case turns them on, so a
# package the machine happens to have installed (the image's spack yaml-cpp) cannot answer for the stub.
set(Kokkos_DIR ${_packages}/Kokkos)
set(CMAKE_DISABLE_FIND_PACKAGE_KokkosKernels TRUE)
set(CMAKE_DISABLE_FIND_PACKAGE_yaml-cpp TRUE)
# cece_build_tree.cmake's find_library for the yaml-cpp CECE links: answered here, on every machine.
set(_cece_yamlcpp ${_packages}/yaml-cpp/libyaml-cpp.so CACHE FILEPATH "stand-in" FORCE)

# The CATChem tree: the twelve archives of every build, the module file, the cache.
set(_catchem ${_root}/catchem/build)
foreach(
  _archive
  libcc_nuopc.a
  src/api/libCATChem.a
  src/process/seasalt/libCATChem_process_seasalt.a
  src/process/dust/libCATChem_process_dust.a
  src/process/drydep/libCATChem_process_drydep.a
  src/process/wetdep/libCATChem_process_wetdep.a
  src/process/settling/libCATChem_process_settling.a
  src/process/so4chem/libCATChem_process_so4chem.a
  src/process/carbchem/libCATChem_process_carbchem.a
  src/core/libCATChem_core_cpp.a
  src/external/libcatchem_utilities.a
  src/external/libGOCART2G.a
  include/cc_nuopc.mod
)
  file(WRITE ${_catchem}/${_archive} "")
endforeach()
set(_standin_vendored_yamlcpp ${_catchem}/_deps/yaml-cpp-build/libyaml-cpp.a)

# The CECE tree: everything but kokkos-kernels.
set(_cece ${_root}/cece/build)
foreach(
  _lib
  src/driver/nuopc/libcece_nuopc_cap.a
  libcece_driver.so
  libcece_core.so
  extern/helm/libs/amio/libamio.so
  extern/helm/libs/logs/liblogs.so
  extern/helm/libs/axis/libaxis.a
  extern/helm/libs/dagr/libdagr.a
  extern/helm/libs/conf/libconf.a
  extern/helm/libs/halo/libhalo.a
  extern/helm/libs/tick/libtick.a
  modules/cece_cap_mod.mod
)
  file(WRITE ${_cece}/${_lib} "")
endforeach()
set(_standin_fetched_kokkoskernels ${_cece}/_deps/kokkos-kernels-build/libkokkoskernels.a)

if(CASE STREQUAL "image")
  file(WRITE ${_catchem}/CMakeCache.txt "CATCHEM_ENABLE_KOKKOS:BOOL=OFF\n")
  file(WRITE ${_standin_vendored_yamlcpp} "")
  file(WRITE ${_standin_fetched_kokkoskernels} "")
else()
  file(WRITE ${_catchem}/CMakeCache.txt "CATCHEM_ENABLE_KOKKOS:BOOL=ON\n")
  if(NOT CASE STREQUAL "no_kokkoskernels")
    set(CMAKE_DISABLE_FIND_PACKAGE_KokkosKernels FALSE)
    set(KokkosKernels_DIR ${_packages}/KokkosKernels)
  endif()
  if(NOT CASE STREQUAL "no_yaml_cpp")
    set(CMAKE_DISABLE_FIND_PACKAGE_yaml-cpp FALSE)
    set(yaml-cpp_DIR ${_packages}/yaml-cpp)
  endif()
endif()

set(CATCHEM_ROOT ${_root}/catchem CACHE PATH "stand-in" FORCE)
set(CECE_ROOT ${_root}/cece CACHE PATH "stand-in" FORCE)
include(${PROTOS_CMAKE_DIR}/catchem_build_tree.cmake)
include(${PROTOS_CMAKE_DIR}/cece_build_tree.cmake)

# The two failure cases end inside the modules; reaching this line is their failure.
if(CASE MATCHES "^no_")
  message(FATAL_ERROR "build_tree: ${CASE}: the modules accepted a tree with a dependency missing")
endif()

get_target_property(_catchem_libs CATChem::cc_nuopc INTERFACE_LINK_LIBRARIES)
get_target_property(_cece_libs CECE::cece_nuopc_cap INTERFACE_LINK_LIBRARIES)
message(STATUS "build_tree: ${CASE}: CATChem::cc_nuopc links ${_catchem_libs}")
message(STATUS "build_tree: ${CASE}: CECE::cece_nuopc_cap links ${_cece_libs}")

# expect(<catchem|cece> <has|lacks> <item>): the target's link set holds, or does not hold, the item.
function(expect which verdict item)
  list(FIND _${which}_libs "${item}" _at)
  if(verdict STREQUAL "has" AND _at EQUAL -1)
    message(FATAL_ERROR "build_tree: ${CASE}: the ${which} link set lacks ${item}: ${_${which}_libs}")
  elseif(verdict STREQUAL "lacks" AND NOT _at EQUAL -1)
    message(FATAL_ERROR "build_tree: ${CASE}: the ${which} link set holds ${item}: ${_${which}_libs}")
  endif()
endfunction()

expect(catchem has ${_catchem}/src/core/libCATChem_core_cpp.a)
expect(cece has ${_cece}/extern/helm/libs/axis/libaxis.a)
expect(cece has Kokkos::kokkos)
if(CASE STREQUAL "image")
  expect(catchem has ${_standin_vendored_yamlcpp})
  expect(catchem lacks yaml-cpp::yaml-cpp)
  expect(catchem lacks Kokkos::kokkos)
  expect(catchem lacks OpenMP::OpenMP_CXX)
  expect(cece has ${_standin_fetched_kokkoskernels})
  expect(cece lacks Kokkos::kokkoskernels)
else()
  expect(catchem lacks ${_standin_vendored_yamlcpp})
  expect(catchem has yaml-cpp::yaml-cpp)
  expect(catchem has Kokkos::kokkos)
  expect(catchem has OpenMP::OpenMP_CXX)
  expect(cece lacks ${_standin_fetched_kokkoskernels})
  expect(cece has Kokkos::kokkoskernels)
endif()

message(STATUS "build_tree: ${CASE} ok")
