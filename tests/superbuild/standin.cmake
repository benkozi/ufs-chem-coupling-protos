# The superbuild (superbuild/CMakeLists.txt) on stand-in projects, as a CTest test (cmake -P): three projects
# without a compiler take the place of CECE, CATChem and the prototypes, print every variable the superbuild
# may hand them, and "build" by touching a file. The script configures and builds the superbuild on them and
# reads the three configure logs, so what the superbuild forwards, in which order it builds and where it logs
# are held without ESMF or a toolchain, on a Mac too:
#   cmake -DCASE=<case> -DREPO=<repository> -DWORK=<empty or scratch directory> -P tests/superbuild/standin.cmake
# The cases (registered in tests/superbuild/CMakeLists.txt):
#   all             the three targets: the recipe of each model, the forwarded variables (a flag value with a
#                   space, two lists), an extra argument that overrides the recipe, the models built before
#                   the prototypes configure, the roots inside the build directory, the three logs
#   one_model       PROTOS_SUPERBUILD_TARGETS=cece with the other two sources absent (an image stage that
#                   holds one model's sources)
#   unknown_target  the failure case: a name that is not a target stops the configure by name

# A script has no policies set until it asks for them, and an older CMake (the image's 3.28) then refuses
# IN_LIST below; a newer one (4.x) no longer has the old behaviour, so only the older one shows the omission.
cmake_minimum_required(VERSION 3.28)

set(_cases all one_model unknown_target)
if(NOT CASE IN_LIST _cases OR NOT REPO OR NOT WORK)
  message(
    FATAL_ERROR
    "superbuild standin: usage: cmake -DCASE=<${_cases}> -DREPO=<repository> -DWORK=<directory> -P standin.cmake"
  )
endif()

file(REMOVE_RECURSE ${WORK})
set(_build ${WORK}/build)

# A stand-in project: every variable of interest on a line of its own, then a target that leaves built.txt.
set(
  _reported
  CMAKE_BUILD_TYPE
  CMAKE_CXX_FLAGS
  CMAKE_PREFIX_PATH
  MPIEXEC_EXECUTABLE
  MPIEXEC_NUMPROC_FLAG
  MPIEXEC_PREFLAGS
  ENABLE_ESMF
  CECE_BUILD_TESTING
  CATCHEM_BUILD_NUOPC
  CATCHEM_BUILD_TESTING
  CATCHEM_ENABLE_KOKKOS
  CATCHEM_BUILD_MUSICA
  CATCHEM_USE_SYSTEM_YAML_CPP
  CECE_ROOT
  CATCHEM_ROOT
  PROTOS_CATCHEM_SOURCE_DIR
  EXTRA_FLAG
)
string(REPLACE ";" " " _reported_words "${_reported}")
set(
  _template
  [=[
cmake_minimum_required(VERSION 3.28)
project(standin_@name@ LANGUAGES NONE)
foreach(_variable IN ITEMS @reported@)
  message(STATUS "standin @name@: ${_variable}=[${${_variable}}]")
endforeach()
message(STATUS "standin @name@: generator=[${CMAKE_GENERATOR}]")
@check@
add_custom_target(built ALL COMMAND ${CMAKE_COMMAND} -E touch ${CMAKE_BINARY_DIR}/built.txt)
]=]
)
# The prototypes link the models' build trees, so the trees must be there when they configure.
set(
  _models_first
  [=[
if(NOT EXISTS ${CECE_ROOT}/build/built.txt OR NOT EXISTS ${CATCHEM_ROOT}/build/built.txt)
  message(FATAL_ERROR "standin protos: configured before both models were built")
endif()
]=]
)
function(standin_source name check)
  string(REPLACE "@name@" "${name}" _text "${_template}")
  string(REPLACE "@reported@" "${_reported_words}" _text "${_text}")
  string(REPLACE "@check@" "${check}" _text "${_text}")
  file(WRITE ${WORK}/src/${name}/CMakeLists.txt "${_text}")
endfunction()

# ran(<what> <expect: ok|fail>): judge the execute_process before it (_result, _output). Its output is printed
# (CTest keeps it); a result other than the expected one ends the test. The commands are written out at each
# call and not passed through a function: an argument holding a list would be split on the way.
function(ran what expect)
  message("${_output}")
  if(expect STREQUAL "ok" AND NOT _result EQUAL 0)
    message(FATAL_ERROR "superbuild standin: ${CASE}: ${what} failed (${_result})")
  elseif(expect STREQUAL "fail" AND _result EQUAL 0)
    message(FATAL_ERROR "superbuild standin: ${CASE}: ${what} succeeded, and must not")
  endif()
endfunction()

# expect(<target> <has|lacks> <text>): the target's configure log holds, or does not hold, the text.
function(expect target verdict text)
  set(_log ${_build}/logs/${target}-configure.log)
  if(NOT EXISTS ${_log})
    message(FATAL_ERROR "superbuild standin: ${CASE}: no configure log ${_log}")
  endif()
  file(READ ${_log} _content)
  string(FIND "${_content}" "${text}" _at)
  if(verdict STREQUAL "has" AND _at EQUAL -1)
    message(FATAL_ERROR "superbuild standin: ${CASE}: ${_log} lacks '${text}':\n${_content}")
  elseif(verdict STREQUAL "lacks" AND NOT _at EQUAL -1)
    message(FATAL_ERROR "superbuild standin: ${CASE}: ${_log} holds '${text}':\n${_content}")
  endif()
endfunction()

set(
  _configure
  ${CMAKE_COMMAND}
  --fresh
  -S
  ${REPO}/superbuild
  -B
  ${_build}
  -DPROTOS_CECE_SOURCE_DIR=${WORK}/src/cece
  -DPROTOS_CATCHEM_SOURCE_DIR=${WORK}/src/catchem
  -DPROTOS_SOURCE_DIR=${WORK}/src/protos
)

if(CASE STREQUAL "unknown_target")
  standin_source(cece "")
  execute_process(
    COMMAND ${_configure} "-DPROTOS_SUPERBUILD_TARGETS=cece;cecee"
    RESULT_VARIABLE _result
    OUTPUT_VARIABLE _output
    ERROR_VARIABLE _output
  )
  ran("the configure" fail)
  return()
endif()

if(CASE STREQUAL "one_model")
  # Only CECE's source exists: the other two targets must not be declared.
  standin_source(cece "")
  execute_process(
    COMMAND ${_configure} -DPROTOS_SUPERBUILD_TARGETS=cece
    RESULT_VARIABLE _result
    OUTPUT_VARIABLE _output
    ERROR_VARIABLE _output
  )
  ran("the configure" ok)
  execute_process(
    COMMAND ${CMAKE_COMMAND} --build ${_build} RESULT_VARIABLE _result OUTPUT_VARIABLE _output ERROR_VARIABLE _output
  )
  ran("the build" ok)
  expect(cece has "standin cece: ENABLE_ESMF=[ON]")
  if(NOT EXISTS ${_build}/cece/build/built.txt)
    message(FATAL_ERROR "superbuild standin: one_model: no CECE tree at ${_build}/cece/build")
  endif()
  if(EXISTS ${_build}/catchem OR EXISTS ${_build}/protos)
    message(FATAL_ERROR "superbuild standin: one_model: a target that was not asked for was built")
  endif()
  message(STATUS "superbuild standin: one_model ok")
  return()
endif()

standin_source(cece "")
standin_source(catchem "")
standin_source(protos "${_models_first}")
execute_process(
  COMMAND
    ${_configure} "-DCMAKE_CXX_FLAGS=-fp-model=precise -O2" "-DCMAKE_PREFIX_PATH=/prefix/one;/prefix/two"
    -DMPIEXEC_EXECUTABLE=/usr/bin/srun -DMPIEXEC_NUMPROC_FLAG=-n "-DMPIEXEC_PREFLAGS=--first;--second"
    "-DPROTOS_CATCHEM_CMAKE_ARGS=-DCATCHEM_BUILD_MUSICA=ON;-DEXTRA_FLAG=catchem-only"
  RESULT_VARIABLE _result
  OUTPUT_VARIABLE _output
  ERROR_VARIABLE _output
)
ran("the configure" ok)
execute_process(
  COMMAND ${CMAKE_COMMAND} --build ${_build} RESULT_VARIABLE _result OUTPUT_VARIABLE _output ERROR_VARIABLE _output
)
ran("the build" ok)

# The recipes: each model gets its own options and none of the other's.
expect(cece has "standin cece: ENABLE_ESMF=[ON]")
expect(cece has "standin cece: CECE_BUILD_TESTING=[OFF]")
expect(cece has "standin cece: CATCHEM_BUILD_NUOPC=[]")
expect(catchem has "standin catchem: CATCHEM_BUILD_NUOPC=[ON]")
expect(catchem has "standin catchem: CATCHEM_BUILD_TESTING=[OFF]")
expect(catchem has "standin catchem: CATCHEM_ENABLE_KOKKOS=[ON]")
expect(catchem has "standin catchem: CATCHEM_USE_SYSTEM_YAML_CPP=[ON]")
expect(catchem has "standin catchem: ENABLE_ESMF=[]")
# CATChem's generator is Unix Makefiles whatever the superbuild's is (Ninja rejects its duplicate .mod outputs).
expect(catchem has "standin catchem: generator=[Unix Makefiles]")
# An extra argument comes after the recipe and wins; it reaches its own target only.
expect(catchem has "standin catchem: CATCHEM_BUILD_MUSICA=[ON]")
expect(catchem has "standin catchem: EXTRA_FLAG=[catchem-only]")
expect(cece has "standin cece: EXTRA_FLAG=[]")
expect(protos has "standin protos: EXTRA_FLAG=[]")
# The forwarded variables reach all three, unchanged: the default build type, a value with a space, two lists.
foreach(_target IN ITEMS cece catchem protos)
  expect(${_target} has "standin ${_target}: CMAKE_BUILD_TYPE=[RelWithDebInfo]")
  expect(${_target} has "standin ${_target}: CMAKE_CXX_FLAGS=[-fp-model=precise -O2]")
  expect(${_target} has "standin ${_target}: CMAKE_PREFIX_PATH=[/prefix/one;/prefix/two]")
  expect(${_target} has "standin ${_target}: MPIEXEC_EXECUTABLE=[/usr/bin/srun]")
  expect(${_target} has "standin ${_target}: MPIEXEC_NUMPROC_FLAG=[-n]")
  expect(${_target} has "standin ${_target}: MPIEXEC_PREFLAGS=[--first;--second]")
endforeach()
# The prototypes are given the two roots inside the superbuild's own build directory, whatever CECE_ROOT and
# CATCHEM_ROOT are in the environment (the image sets both), and configure after both models are built
# (the stand-in stops otherwise).
expect(protos has "/build/cece]")
expect(protos has "/build/catchem]")
expect(protos lacks "CECE_ROOT=[/opt/cece]")
expect(protos lacks "CATCHEM_ROOT=[/opt/catchem]")
# The prototypes compile CATChem's CCPP drivers themselves (protos/ccpp), from the tree the superbuild built.
expect(protos has "standin protos: PROTOS_CATCHEM_SOURCE_DIR=[${WORK}/src/catchem]")
foreach(_tree IN ITEMS cece/build catchem/build protos)
  if(NOT EXISTS ${_build}/${_tree}/built.txt)
    message(FATAL_ERROR "superbuild standin: all: no tree at ${_build}/${_tree}")
  endif()
endforeach()
message(STATUS "superbuild standin: all ok")
