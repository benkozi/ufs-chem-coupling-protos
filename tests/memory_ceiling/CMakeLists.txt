# The memory ceilings' headroom (cmake/memory_ceiling.cmake) on a stand-in project without a compiler: the
# image never sets it, so these cases are what holds a set one, and the refusal of a value that is not a
# whole number of KB.

function(memory_ceiling_case case expected)
  add_test(
    NAME memory_ceiling_${case}
    COMMAND
      ${CMAKE_COMMAND} --fresh -S ${CMAKE_CURRENT_SOURCE_DIR}/standin -B ${CMAKE_CURRENT_BINARY_DIR}/${case}
      -DPROTOS_CMAKE_DIR=${PROJECT_SOURCE_DIR}/cmake ${ARGN}
  )
  set_tests_properties(
    memory_ceiling_${case} PROPERTIES LABELS ci PASS_REGULAR_EXPRESSION "${expected}" TIMEOUT 120
  )
endfunction()

# Without a headroom, a check's ceiling is the one it is registered with: the image's.
memory_ceiling_case(default "memory_ceiling: 1200000 -> 1200000, 1700000 -> 1700000")

# A headroom is added to every ceiling (Gaea C7: 800000 KB, runbook section 20).
memory_ceiling_case(
  headroom "memory_ceiling: 1200000 -> 2000000, 1700000 -> 2500000" -DPROTOS_MEMORY_CEILING_HEADROOM_KB=800000
)

# The failure case: a headroom that is not a whole number of KB stops the configure.
memory_ceiling_case(
  not_a_number "PROTOS_MEMORY_CEILING_HEADROOM_KB must be a whole number of KB"
  -DPROTOS_MEMORY_CEILING_HEADROOM_KB=0.8GB
)
