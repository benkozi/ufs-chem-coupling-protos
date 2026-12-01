# The ceilings of the memory-per-PET checks (log_check's `below`, tests/log_check.cmake), and one knob that
# raises all of them for a machine whose runs sit higher than the image's.
#
# A check registers the ceiling the image holds (1.2 GB for the C48 runs, 1.7 GB for the weather-model set):
# what the runs measure there plus a margin, well under the 2.35 GB per PET a regression once cost (design.md,
# task 6). PROTOS_MEMORY_CEILING_HEADROOM_KB is added to each. It is 0 unless a build sets it, so the image's
# ceilings are the registered ones; Gaea C7 sets 800000, for the 0.8 GB rank 0 holds there on some runs
# (runbook section 20).
#
#   protos_memory_ceiling(<out> <ceiling KB>)   <out> = <ceiling KB> + PROTOS_MEMORY_CEILING_HEADROOM_KB
set(PROTOS_MEMORY_CEILING_HEADROOM_KB 0 CACHE STRING "KB added to every memory-per-PET ceiling (0: the image's ceilings)")
if(NOT PROTOS_MEMORY_CEILING_HEADROOM_KB MATCHES "^[0-9]+$")
  message(FATAL_ERROR "PROTOS_MEMORY_CEILING_HEADROOM_KB must be a whole number of KB, not '${PROTOS_MEMORY_CEILING_HEADROOM_KB}'")
endif()

function(protos_memory_ceiling out ceiling_kb)
  math(EXPR _ceiling "${ceiling_kb} + ${PROTOS_MEMORY_CEILING_HEADROOM_KB}")
  set(${out} ${_ceiling} PARENT_SCOPE)
endfunction()
