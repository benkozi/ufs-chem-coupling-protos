# The ladder's CTest registrations (tools/defaults/ladder.yaml, runbook.md section 24). A rung is generated
# into a configuration set (protos_rung_set) and run from a directory staged the way a weather-model
# regression test stages one (protos_rung_run): no test reads a driver config rendered by CMake.
#
# `uv run --no-sync` uses the image's /opt/venv; the working directory of both tools is the repository root,
# so the settings' relative paths (the ladder, the submodule mapping, the species file) resolve.

find_program(UV_EXECUTABLE uv REQUIRED)

# protos_rung_set(
#   NAME <test> RUNG <rung> RESOLUTION <data directory: C48, C96, C48_realistic> OUT <directory under build/gen>
#   FIXTURE <fixture the test sets up> DATA_FIXTURE <mock-data fixture it needs> LABELS <label>...
#   [TIMEOUT <seconds>] [ARGS <gen_configs arguments>...]
# )
# The generator on the manifest data/<resolution>/manifest.yaml, into build/gen/<OUT>.
function(protos_rung_set)
  cmake_parse_arguments(_set "" "NAME;RUNG;RESOLUTION;OUT;FIXTURE;DATA_FIXTURE;TIMEOUT" "LABELS;ARGS" ${ARGN})
  foreach(_key IN ITEMS NAME RUNG RESOLUTION OUT FIXTURE DATA_FIXTURE LABELS)
    if("${_set_${_key}}" STREQUAL "")
      message(FATAL_ERROR "protos_rung_set: ${_key} is required")
    endif()
  endforeach()
  if(_set_UNPARSED_ARGUMENTS)
    message(FATAL_ERROR "protos_rung_set(${_set_NAME}): unknown arguments ${_set_UNPARSED_ARGUMENTS}")
  endif()
  if(NOT _set_TIMEOUT)
    set(_set_TIMEOUT 120)
  endif()
  add_test(
    NAME ${_set_NAME}
    COMMAND
      ${UV_EXECUTABLE} run --no-sync python -m tools.gen_configs --rung ${_set_RUNG}
      --manifest data/${_set_RESOLUTION}/manifest.yaml --out ${PROJECT_BINARY_DIR}/gen/${_set_OUT} ${_set_ARGS}
    WORKING_DIRECTORY ${PROJECT_SOURCE_DIR}
  )
  set_tests_properties(
    ${_set_NAME}
    PROPERTIES
      FIXTURES_REQUIRED ${_set_DATA_FIXTURE}
      FIXTURES_SETUP ${_set_FIXTURE}
      LABELS "${_set_LABELS}"
      TIMEOUT ${_set_TIMEOUT}
  )
endfunction()

# protos_rung_run(
#   NAME <run> RUNG <rung> SET <set directory> RESOLUTION <data directory> RUN_DIR <directory> PETS <n>
#   PASS <regex the run's output must hold> FIXTURES <fixtures staging needs>... LABELS <label>... TIMEOUT <seconds>
#   [RANKS <n>] [REGDECOMP <nx> <ny>] [GRID_SOURCE analytic] [HOURS <n>] [CCPP_BLOCK_SIZE <n>]
#   [FAULT component_order|phase_order|unknown_suite|run_hours|late_provider|unhosted_import]
#   [FAIL <regex>|NONE] [TEE <file>] [EXIT_STATUS <file>]
# )
# Registers stage_<run> (tools/stage_wm_run.py; sets up the fixture <run>_staged), proto_<run> (esmApp on the
# staged ufs.configure, in the run directory; sets up <run>_run) and, without FAULT, verify_<run> (the run
# directory still holds the set unmodified after the run). RANKS is the MPI rank count when it is not PETS
# (the PET rule's failure case). HOURS runs that many hours of the manifest's clock. CCPP_BLOCK_SIZE makes MET call the suite's run phase
# once per block of that many columns (default: one call over all of a PET's columns). TEE keeps the run's stdout in a file of the run directory; EXIT_STATUS, with
# TEE, writes mpiexec's exit status there too, so a run that completes and dies in its exit handlers shows as
# exactly that. FAIL defaults to a signal's banner; NONE leaves the output unjudged beyond PASS. A caller adds
# properties to proto_<run> with set_tests_properties.
function(protos_rung_run)
  cmake_parse_arguments(
    _run
    ""
    "NAME;RUNG;SET;RESOLUTION;RUN_DIR;PETS;RANKS;GRID_SOURCE;HOURS;CCPP_BLOCK_SIZE;FAULT;PASS;FAIL;TEE;EXIT_STATUS;TIMEOUT"
    "REGDECOMP;FIXTURES;LABELS"
    ${ARGN}
  )
  foreach(_key IN ITEMS NAME RUNG SET RESOLUTION RUN_DIR PETS PASS FIXTURES LABELS TIMEOUT)
    if("${_run_${_key}}" STREQUAL "")
      message(FATAL_ERROR "protos_rung_run: ${_key} is required")
    endif()
  endforeach()
  if(_run_UNPARSED_ARGUMENTS)
    message(FATAL_ERROR "protos_rung_run(${_run_NAME}): unknown arguments ${_run_UNPARSED_ARGUMENTS}")
  endif()
  if(_run_EXIT_STATUS AND NOT _run_TEE)
    message(FATAL_ERROR "protos_rung_run(${_run_NAME}): EXIT_STATUS needs TEE")
  endif()
  if(NOT _run_RANKS)
    set(_run_RANKS ${_run_PETS})
  endif()
  if(NOT _run_FAIL)
    set(_run_FAIL "${PROTOS_EXIT_SIGNAL_REGEX}")
  endif()

  set(
    _stage
    ${UV_EXECUTABLE} run --no-sync python -m tools.stage_wm_run --rung ${_run_RUNG} --set ${_run_SET}
    --out ${_run_RUN_DIR} --manifest data/${_run_RESOLUTION}/manifest.yaml --pets ${_run_PETS}
  )
  if(_run_REGDECOMP)
    list(APPEND _stage --regdecomp ${_run_REGDECOMP})
  endif()
  if(_run_GRID_SOURCE)
    list(APPEND _stage --grid-source ${_run_GRID_SOURCE})
  endif()
  if(_run_HOURS)
    list(APPEND _stage --hours ${_run_HOURS})
  endif()
  if(_run_CCPP_BLOCK_SIZE)
    list(APPEND _stage --ccpp-block-size ${_run_CCPP_BLOCK_SIZE})
  endif()
  set(_stage_test ${_stage})
  if(_run_FAULT)
    list(APPEND _stage_test --fault ${_run_FAULT})
  endif()
  add_test(NAME stage_${_run_NAME} COMMAND ${_stage_test} WORKING_DIRECTORY ${PROJECT_SOURCE_DIR})
  set_tests_properties(
    stage_${_run_NAME}
    PROPERTIES
      FIXTURES_REQUIRED "${_run_FIXTURES}"
      FIXTURES_SETUP ${_run_NAME}_staged
      LABELS "${_run_LABELS}"
      TIMEOUT 120
  )

  set(
    _launch
    ${MPIEXEC_EXECUTABLE} ${MPIEXEC_NUMPROC_FLAG} ${_run_RANKS} ${MPIEXEC_PREFLAGS} $<TARGET_FILE:esmApp>
    ufs.configure
  )
  # The shell lines are written into add_test itself: held in a list variable their semicolons would split.
  if(_run_EXIT_STATUS)
    # The file of an earlier run is removed first: a run killed by the TIMEOUT writes none.
    add_test(
      NAME proto_${_run_NAME}
      COMMAND
        bash -c
        "rm -f ${_run_EXIT_STATUS}; set -o pipefail; \"$0\" \"$@\" 2>&1 | tee ${_run_TEE}; echo mpiexec exit status $? > ${_run_EXIT_STATUS}"
        ${_launch}
      WORKING_DIRECTORY ${_run_RUN_DIR}
    )
  elseif(_run_TEE)
    add_test(
      NAME proto_${_run_NAME}
      COMMAND bash -c "set -o pipefail; \"$0\" \"$@\" 2>&1 | tee ${_run_TEE}" ${_launch}
      WORKING_DIRECTORY ${_run_RUN_DIR}
    )
  else()
    add_test(NAME proto_${_run_NAME} COMMAND ${_launch} WORKING_DIRECTORY ${_run_RUN_DIR})
  endif()
  set_tests_properties(
    proto_${_run_NAME}
    PROPERTIES
      FIXTURES_REQUIRED ${_run_NAME}_staged
      FIXTURES_SETUP ${_run_NAME}_run
      LABELS "${_run_LABELS}"
      PASS_REGULAR_EXPRESSION "${_run_PASS}"
      TIMEOUT ${_run_TIMEOUT}
  )
  if(NOT _run_FAIL STREQUAL "NONE")
    set_tests_properties(proto_${_run_NAME} PROPERTIES FAIL_REGULAR_EXPRESSION "${_run_FAIL}")
  endif()

  if(NOT _run_FAULT)
    add_test(NAME verify_${_run_NAME} COMMAND ${_stage} --verify WORKING_DIRECTORY ${PROJECT_SOURCE_DIR})
    set_tests_properties(
      verify_${_run_NAME}
      PROPERTIES FIXTURES_REQUIRED ${_run_NAME}_run LABELS "${_run_LABELS}" TIMEOUT 120
    )
  endif()
endfunction()
