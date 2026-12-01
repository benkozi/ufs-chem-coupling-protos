# The superbuild (superbuild/CMakeLists.txt) on stand-in projects (tests/superbuild/standin.cmake: no compiler,
# no ESMF): what it forwards to CECE, CATChem and the prototypes, the order it builds them in, where it logs.
# The image does not build through the superbuild yet, so these cases are what holds it in `ctest -L ci`. The
# two passing cases are judged by the script's exit status, not by a line of its output.

function(superbuild_case case)
  add_test(
    NAME superbuild_${case}
    COMMAND
      ${CMAKE_COMMAND} -DCASE=${case} -DREPO=${PROJECT_SOURCE_DIR} -DWORK=${CMAKE_CURRENT_BINARY_DIR}/${case} -P
      ${CMAKE_CURRENT_SOURCE_DIR}/standin.cmake
  )
  set_tests_properties(superbuild_${case} PROPERTIES LABELS ci TIMEOUT 300)
endfunction()

# The three targets: recipes, forwarded variables, an overriding extra argument, build order, roots, logs.
superbuild_case(all)

# One model alone, the other sources absent: an image stage that holds one model's sources.
superbuild_case(one_model)

# The failure case: a name in PROTOS_SUPERBUILD_TARGETS that is not a target is refused by name.
superbuild_case(unknown_target)
set_tests_properties(
  superbuild_unknown_target PROPERTIES PASS_REGULAR_EXPRESSION "superbuild: unknown target 'cecee'"
)
