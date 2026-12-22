# proto_ccpp: the prototypes' CCPP host library (issue #30, step 2; runbook section 26). It holds capgen's
# generated caps for the suites of suites/, capgen's runtime files, CATChem's CCPP drivers (the schemes those
# suites use and the files their metadata names as dependencies), the host's data module and the host code.
# esmApp links it beside CATChem::cc_nuopc.
#
# The host compiles CATChem's drivers, as UFSATM does (ccpp/physics is compiled by the host's build): the
# CATChem build keeps its recipe (CATCHEM_BUILD_NUOPC=ON, no CATCHEM_BUILD_CCPP) and provides the Fortran API's
# modules and archives only. PROTOS_CATCHEM_SOURCE_DIR has to be the tree that build was made from.
#
# A suite is a build input: adding one to suites/ adds it to every esmApp; `esmApp --ccpp-suites` prints the
# ones an executable holds.

include(ccpp_capgen)

# CATChem's source tree: the build tree's own source where it has one (the image: /opt/catchem/src), else
# the submodule. The superbuild passes the tree it built.
if(EXISTS "${CATCHEM_ROOT}/src/drivers/ccpp")
  set(_catchem_source_default "${CATCHEM_ROOT}/src")
else()
  set(_catchem_source_default "${PROJECT_SOURCE_DIR}/extern/CATChem")
endif()
set(PROTOS_CATCHEM_SOURCE_DIR "${_catchem_source_default}" CACHE PATH "CATChem's source tree, for its CCPP drivers (drivers/ccpp)")
set(_catchem_ccpp "${PROTOS_CATCHEM_SOURCE_DIR}/drivers/ccpp")
if(NOT EXISTS "${_catchem_ccpp}/catchem_ccpp_lifecycle.meta")
  message(FATAL_ERROR "CATChem's CCPP drivers not found: ${_catchem_ccpp}/catchem_ccpp_lifecycle.meta is missing (PROTOS_CATCHEM_SOURCE_DIR=${PROTOS_CATCHEM_SOURCE_DIR})")
endif()

# Nothing proto_ccpp compiles may already be a module of the trees esmApp also links: two definitions of
# `machine` or of a CATChem driver would be picked by include order.
get_target_property(_catchem_mod_dirs CATChem::cc_nuopc INTERFACE_INCLUDE_DIRECTORIES)
get_target_property(_cece_mod_dirs CECE::cece_nuopc_cap INTERFACE_INCLUDE_DIRECTORIES)
protos_ccpp_refuse_module_clash(${_catchem_mod_dirs} ${_cece_mod_dirs})

# Every suite file is built in.
file(GLOB _suites CONFIGURE_DEPENDS "${CMAKE_CURRENT_SOURCE_DIR}/suites/suite_*.xml")
# Every per-process scheme table CATChem ships (11); only the schemes a suite names are compiled.
# ccpp_catchem_interface.meta, the single-scheme interface beside them, is left out: no suite here uses it,
# and this capgen refuses its `finalize` phase (renamed `final`).
file(GLOB _scheme_tables CONFIGURE_DEPENDS "${_catchem_ccpp}/catchem_*.meta")

protos_ccpp_capgen(
  HOST_NAME proto
  HOST_FILES ${CMAKE_CURRENT_SOURCE_DIR}/proto_ccpp_data.meta ${CMAKE_CURRENT_SOURCE_DIR}/proto_ccpp_driver.meta
  SCHEME_FILES ${_scheme_tables}
  SUITES ${_suites}
  KINDS kind_phys=REAL64 c_int=iso_c_binding:c_int c_int64_t=iso_c_binding:c_int64_t
  OUTPUT_ROOT ${CMAKE_CURRENT_BINARY_DIR}/capgen
  OUT_SOURCES _ccpp_sources
)

add_library(proto_ccpp STATIC machine.F90 proto_ccpp_data.F90 proto_ccpp_host.F90 ${_ccpp_sources})
target_link_libraries(proto_ccpp PUBLIC CATChem::cc_nuopc)
set_target_properties(proto_ccpp PROPERTIES Fortran_MODULE_DIRECTORY ${CMAKE_CURRENT_BINARY_DIR}/mod)
target_include_directories(proto_ccpp PUBLIC ${CMAKE_CURRENT_BINARY_DIR}/mod)
# gfortran's switch for free-form lines over 132 columns (CATChem's drivers and the generated caps have them);
# -Wall for the prototypes' own three files only.
target_compile_options(proto_ccpp PRIVATE $<$<COMPILE_LANG_AND_ID:Fortran,GNU>:-ffree-line-length-none>)
set_source_files_properties(
  machine.F90 proto_ccpp_data.F90 proto_ccpp_host.F90
  PROPERTIES COMPILE_OPTIONS "$<$<COMPILE_LANG_AND_ID:Fortran,GNU>:-Wall>"
)

unset(_catchem_source_default)
unset(_catchem_mod_dirs)
unset(_cece_mod_dirs)
unset(_ccpp_sources)
