# Stand-in project for cmake/ccpp_capgen.cmake (tests/ccpp_probe/CMakeLists.txt registers one fresh configure
# per case): the function runs the validator, capgen and the datafile queries, and no compiler is involved.
#   probe                    the probe's own inputs; the source list has to hold the caps, capgen's runtime
#                            files and the scheme
#   missing_host_variable    the host table lacks a variable the scheme takes: capgen refuses, FATAL_ERROR
#   metadata_not_the_source  a scheme's metadata names an argument its source does not have: the validator
#                            refuses before capgen runs, FATAL_ERROR
#   no_framework             PROTOS_CCPP_FRAMEWORK_DIR without capgen: FATAL_ERROR naming the submodule
#   no_suite                 a call without SUITES: FATAL_ERROR naming the argument
#   module_clash             protos_ccpp_refuse_module_clash on a directory that holds machine.mod: FATAL_ERROR
#                            naming the file (and silence on a directory without one, checked first)
cmake_minimum_required(VERSION 3.28)
project(ccpp_capgen_standin LANGUAGES NONE)

if(CASE STREQUAL "no_framework")
  set(PROTOS_CCPP_FRAMEWORK_DIR "${CMAKE_CURRENT_BINARY_DIR}/nowhere" CACHE PATH "" FORCE)
endif()
list(APPEND CMAKE_MODULE_PATH "${PROTOS_CMAKE_DIR}")
include(ccpp_capgen)

set(_host "${PROBE_DIR}/probe_host.meta")
set(_scheme "${PROBE_DIR}/emis_probe.meta")
set(_suites "${PROBE_DIR}/probe_suite.xml")
# The two cases that need other inputs derive them from the probe's own files, so they follow the probe.
set(_case_dir "${CMAKE_CURRENT_BINARY_DIR}/case")
if(CASE STREQUAL "missing_host_variable")
  # The host without the list variable, metadata and source alike: the validator passes, capgen has to refuse.
  file(READ "${PROBE_DIR}/probe_host.meta" _text)
  string(FIND "${_text}" "[ emis_list ]" _at)
  if(_at EQUAL -1)
    message(FATAL_ERROR "stand-in out of date: probe_host.meta has no [ emis_list ] entry")
  endif()
  string(SUBSTRING "${_text}" 0 ${_at} _text)
  file(WRITE "${_case_dir}/probe_host.meta" "${_text}")
  file(READ "${PROBE_DIR}/probe_host.F90" _text)
  string(REPLACE "  use emis_probe, only: emis_list_t\n" "" _text "${_text}")
  string(REPLACE "  type(emis_list_t) :: emis_list\n" "" _text "${_text}")
  if(_text MATCHES "emis_list")
    message(FATAL_ERROR "stand-in out of date: probe_host.F90 still names emis_list after the edit")
  endif()
  file(WRITE "${_case_dir}/probe_host.F90" "${_text}")
  set(_host "${_case_dir}/probe_host.meta")
elseif(CASE STREQUAL "metadata_not_the_source")
  # The scheme's source as it is, beside metadata with one argument more.
  file(COPY_FILE "${PROBE_DIR}/emis_probe.F90" "${_case_dir}/emis_probe.F90")
  file(READ "${PROBE_DIR}/emis_probe.meta" _text)
  string(
    REPLACE
    "[ errmsg ]"
    "[ not_in_the_source ]\n  standard_name = probe_argument_the_source_lacks\n  units = 1\n  dimensions = ()\n  type = integer\n  intent = in\n[ errmsg ]"
    _edited
    "${_text}"
  )
  if(_edited STREQUAL _text)
    message(FATAL_ERROR "stand-in out of date: emis_probe.meta has no [ errmsg ] entry")
  endif()
  file(WRITE "${_case_dir}/emis_probe.meta" "${_edited}")
  set(_scheme "${_case_dir}/emis_probe.meta")
elseif(CASE STREQUAL "no_suite")
  set(_suites "")
elseif(CASE STREQUAL "module_clash")
  file(MAKE_DIRECTORY "${CMAKE_CURRENT_BINARY_DIR}/clean" "${CMAKE_CURRENT_BINARY_DIR}/clash")
  file(TOUCH "${CMAKE_CURRENT_BINARY_DIR}/clean/catchem_api.mod" "${CMAKE_CURRENT_BINARY_DIR}/clash/machine.mod")
  protos_ccpp_refuse_module_clash("${CMAKE_CURRENT_BINARY_DIR}/clean")
  message(STATUS "no clash in a directory without the host library's modules")
  protos_ccpp_refuse_module_clash("${CMAKE_CURRENT_BINARY_DIR}/clean" "${CMAKE_CURRENT_BINARY_DIR}/clash")
  message(FATAL_ERROR "protos_ccpp_refuse_module_clash accepted a directory holding machine.mod")
elseif(NOT CASE MATCHES "^(probe|no_framework)$")
  message(FATAL_ERROR "unknown CASE '${CASE}'")
endif()

protos_ccpp_capgen(
  HOST_NAME probe
  HOST_FILES ${_host} ${PROBE_DIR}/probe_driver.meta
  SCHEME_FILES ${_scheme}
  SUITES ${_suites}
  KINDS kind_phys=REAL64
  OUTPUT_ROOT ${CMAKE_CURRENT_BINARY_DIR}/capgen
  OUT_SOURCES _sources
)

# Reached by `probe` only. The list is what a target compiles: every entry exists, and the expected files are in it.
list(LENGTH _sources _count)
message(STATUS "ccpp_capgen stand-in: ${_count} sources")
foreach(_source IN LISTS _sources)
  if(NOT EXISTS "${_source}")
    message(FATAL_ERROR "the source list names a file that does not exist: ${_source}")
  endif()
endforeach()
foreach(_expected IN ITEMS probe_ccpp_cap.F90 ccpp_probe_suite_cap.F90 ccpp_probe_suite_emis_cap.F90 ccpp_kinds.F90
                           ccpp_host_constituents.F90 ccpp_constituent_prop_mod.F90 emis_probe.F90)
  set(_found FALSE)
  foreach(_source IN LISTS _sources)
    cmake_path(GET _source FILENAME _name)
    if(_name STREQUAL _expected)
      set(_found TRUE)
    endif()
  endforeach()
  if(NOT _found)
    message(FATAL_ERROR "the source list lacks ${_expected}: ${_sources}")
  endif()
endforeach()
