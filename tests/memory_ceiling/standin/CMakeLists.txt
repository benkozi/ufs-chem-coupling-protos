# cmake/memory_ceiling.cmake on its own, without a compiler (LANGUAGES NONE): what a memory-per-PET check's
# ceiling becomes for a given headroom, and that a headroom that is not a whole number of KB is refused.
#   cmake --fresh -S tests/memory_ceiling/standin -B <dir> -DPROTOS_CMAKE_DIR=<repository>/cmake
#     [-DPROTOS_MEMORY_CEILING_HEADROOM_KB=<KB>]
# The cases are registered as CTest tests in tests/memory_ceiling/CMakeLists.txt.
cmake_minimum_required(VERSION 3.28)
project(memory_ceiling_standin LANGUAGES NONE)

if(NOT PROTOS_CMAKE_DIR)
  message(FATAL_ERROR "memory_ceiling: usage: cmake --fresh -S tests/memory_ceiling/standin -B <dir> -DPROTOS_CMAKE_DIR=<repository>/cmake")
endif()
include(${PROTOS_CMAKE_DIR}/memory_ceiling.cmake)

# The two ceilings the prototypes register: the C48 runs' and the weather-model set's.
protos_memory_ceiling(_c48 1200000)
protos_memory_ceiling(_wm 1700000)
message(STATUS "memory_ceiling: 1200000 -> ${_c48}, 1700000 -> ${_wm}")
