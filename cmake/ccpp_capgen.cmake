# CCPP capgen as a configure step (issue #30, step 2; runbook section 26): suites are build inputs, so the
# caps are generated before the targets that compile them are declared.
#
#   protos_ccpp_capgen(
#     HOST_NAME <name>          the host cap is module <name>_ccpp_cap
#     HOST_FILES <meta>...      host, ddt and control tables
#     SCHEME_FILES <meta>...    scheme tables (and the ddt tables schemes define)
#     SUITES <xml>...           suite definition files: every suite a run may name
#     KINDS <name=spec>...      capgen's --kind-type values (kind_phys=REAL64, c_int=iso_c_binding:c_int)
#     OUTPUT_ROOT <dir>         where the caps and datatable.xml are written
#     OUT_SOURCES <var>         set to the Fortran a target has to compile: the generated caps, capgen's runtime
#                               files (ccpp-framework capgen/src), the schemes the suites use and the
#                               dependencies their metadata names
#   )
#
# Three steps, each fatal by name on a non-zero exit, with the tool's output:
#   1. ccpp_validator.py: the metadata against the Fortran beside it (a .meta file's source is the .F90 of the
#      same name in the same directory; a control table has none). capgen trusts the metadata, so a table that
#      differs from its source would otherwise surface as a compile error in a generated file.
#   2. ccpp_capgen.py. No transient flag (--legacy-mode and the like) is passed.
#   3. ccpp_datafile.py on the datatable capgen wrote, for the source list.
# The metadata and suite files are CMAKE_CONFIGURE_DEPENDS: an edit regenerates at the next build. The caps
# are rewritten at every configure.
#
#   protos_ccpp_refuse_module_clash(<module directory>...)
#
# Fatal when a module directory of a tree the executable also links already holds a module the host library
# compiles itself (`machine`, capgen's ccpp_* modules, CATChem's CCPP drivers): two definitions of one module
# are picked by include order, and nothing else reports it.
#
# PROTOS_CCPP_FRAMEWORK_DIR: the ccpp-framework checkout, default extern/ccpp-framework (a submodule at
# bbakernoaa/ccpp-framework b992db8, the commit CATChem's drivers were written against). capgen imports
# Python's standard library only, so the interpreter is find_package(Python3)'s and no uv environment is used.

cmake_path(SET _protos_ccpp_framework_default NORMALIZE "${CMAKE_CURRENT_LIST_DIR}/../extern/ccpp-framework")
set(PROTOS_CCPP_FRAMEWORK_DIR "${_protos_ccpp_framework_default}" CACHE PATH "The ccpp-framework checkout holding capgen/")
unset(_protos_ccpp_framework_default)

find_package(Python3 REQUIRED COMPONENTS Interpreter)

# Run one of capgen's scripts; fatal with <what> and the script's output on a non-zero exit. The output is
# returned in <out_var> (stdout only: the scripts log to stderr).
function(_protos_ccpp_run what out_var)
  execute_process(
    COMMAND ${Python3_EXECUTABLE} ${ARGN}
    RESULT_VARIABLE _status
    OUTPUT_VARIABLE _stdout
    ERROR_VARIABLE _stderr
    OUTPUT_STRIP_TRAILING_WHITESPACE
    ERROR_STRIP_TRAILING_WHITESPACE
  )
  if(NOT _status EQUAL 0)
    message(FATAL_ERROR "${what} failed (exit status ${_status}):\n${_stdout}\n${_stderr}")
  endif()
  set(${out_var} "${_stdout}" PARENT_SCOPE)
endfunction()

function(protos_ccpp_capgen)
  set(_one HOST_NAME OUTPUT_ROOT OUT_SOURCES)
  set(_many HOST_FILES SCHEME_FILES SUITES KINDS)
  cmake_parse_arguments(PARSE_ARGV 0 _arg "" "${_one}" "${_many}")
  if(_arg_UNPARSED_ARGUMENTS)
    message(FATAL_ERROR "protos_ccpp_capgen: unknown arguments: ${_arg_UNPARSED_ARGUMENTS}")
  endif()
  foreach(_required IN LISTS _one _many)
    if(NOT _arg_${_required})
      message(FATAL_ERROR "protos_ccpp_capgen: ${_required} is required")
    endif()
  endforeach()

  set(_capgen_dir "${PROTOS_CCPP_FRAMEWORK_DIR}/capgen")
  if(NOT EXISTS "${_capgen_dir}/ccpp_capgen.py")
    message(
      FATAL_ERROR
      "ccpp-framework not found: ${_capgen_dir}/ccpp_capgen.py is missing (git submodule update --init extern/ccpp-framework, or set PROTOS_CCPP_FRAMEWORK_DIR)"
    )
  endif()

  set(_what "(host ${_arg_HOST_NAME})")
  list(JOIN _arg_HOST_FILES "," _host_files)
  list(JOIN _arg_SCHEME_FILES "," _scheme_files)
  list(JOIN _arg_SUITES "," _suites)

  # 1. The validator, on the sources beside the metadata.
  set(_validated "")
  foreach(_meta IN LISTS _arg_HOST_FILES _arg_SCHEME_FILES)
    cmake_path(REPLACE_EXTENSION _meta LAST_ONLY ".F90" OUTPUT_VARIABLE _source)
    if(EXISTS "${_source}")
      list(APPEND _validated "${_source}")
    endif()
  endforeach()
  if(NOT _validated)
    message(FATAL_ERROR "protos_ccpp_capgen: no .F90 beside any metadata file ${_what}: nothing to validate")
  endif()
  list(JOIN _validated "," _validated_files)
  _protos_ccpp_run(
    "ccpp_validator ${_what}" _ignored
    "${_capgen_dir}/ccpp_validator.py" --host-files "${_host_files}" --scheme-files "${_scheme_files}"
    --source-files "${_validated_files}"
  )

  # 2. capgen.
  set(_kinds "")
  foreach(_kind IN LISTS _arg_KINDS)
    list(APPEND _kinds --kind-type "${_kind}")
  endforeach()
  file(MAKE_DIRECTORY "${_arg_OUTPUT_ROOT}")
  _protos_ccpp_run(
    "ccpp_capgen ${_what}" _ignored
    "${_capgen_dir}/ccpp_capgen.py" --host-name "${_arg_HOST_NAME}" --host-files "${_host_files}"
    --scheme-files "${_scheme_files}" --suites "${_suites}" --output-root "${_arg_OUTPUT_ROOT}" ${_kinds}
  )
  set(_datatable "${_arg_OUTPUT_ROOT}/datatable.xml")
  if(NOT EXISTS "${_datatable}")
    message(FATAL_ERROR "ccpp_capgen ${_what} failed: it wrote no ${_datatable}")
  endif()

  # 3. The source list.
  set(_sources "")
  foreach(_query IN ITEMS capgen-files scheme-files dependencies)
    _protos_ccpp_run(
      "ccpp_datafile --${_query} ${_what}" _files
      "${_capgen_dir}/ccpp_datafile.py" "--${_query}" --separator "\\;" "${_datatable}"
    )
    list(LENGTH _files _count_${_query})
    list(APPEND _sources ${_files})
  endforeach()
  list(REMOVE_DUPLICATES _sources)

  set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS ${_arg_HOST_FILES} ${_arg_SCHEME_FILES} ${_arg_SUITES})
  list(LENGTH _arg_SUITES _suite_count)
  message(
    STATUS
    "CCPP capgen ${_what}: ${_suite_count} suite file(s), ${_count_capgen-files} cap and runtime files, ${_count_scheme-files} scheme sources, ${_count_dependencies} dependencies, in ${_arg_OUTPUT_ROOT}"
  )
  set(${_arg_OUT_SOURCES} "${_sources}" PARENT_SCOPE)
endfunction()

function(protos_ccpp_refuse_module_clash)
  set(_clashes "")
  foreach(_dir IN LISTS ARGN)
    file(
      GLOB _found
      "${_dir}/machine.mod" "${_dir}/ccpp_*.mod" "${_dir}/catchem_ccpp*.mod" "${_dir}/catchem_*_driver.mod"
      "${_dir}/catchem_apply_tendency.mod"
    )
    list(APPEND _clashes ${_found})
  endforeach()
  if(_clashes)
    list(JOIN _clashes ", " _clashes)
    message(FATAL_ERROR "CCPP module clash: a tree the executable links already holds modules the host library compiles: ${_clashes}")
  endif()
endfunction()
