# The link sets cmake/catchem_build_tree.cmake and cmake/cece_build_tree.cmake produce, on stand-in trees
# (tests/build_tree/standin: empty files, stub packages, no compiler). The image only ever has one layout of
# each tree; these cases hold the other one, a module environment's, and the two failure cases, in every run
# of `ctest -L ci`. Each test is a fresh configure of the stand-in project, which fails on a wrong link set:
# the two passing cases are judged by its exit status, not by a line of its output.

function(build_tree_case case)
  add_test(
    NAME build_tree_${case}
    COMMAND
      ${CMAKE_COMMAND} --fresh -S ${CMAKE_CURRENT_SOURCE_DIR}/standin -B ${CMAKE_CURRENT_BINARY_DIR}/${case}
      -DCASE=${case} -DPROTOS_CMAKE_DIR=${PROJECT_SOURCE_DIR}/cmake
  )
  set_tests_properties(build_tree_${case} PROPERTIES LABELS ci TIMEOUT 120)
endfunction()

# The image's trees: CATChem with Kokkos off and its vendored yaml-cpp, CECE with the kokkos-kernels it fetched.
build_tree_case(image)

# A module environment's trees: CATChem with Kokkos on and an installed yaml-cpp, CECE with an installed
# kokkos-kernels; neither archive is in the tree.
build_tree_case(environment)

# The failure cases: a tree without the archive, in an environment without the package, is refused by name.
# CMake wraps a long message at spaces, so each expression is the message's first words only.
build_tree_case(no_kokkoskernels)
set_tests_properties(
  build_tree_no_kokkoskernels PROPERTIES PASS_REGULAR_EXPRESSION "CECE's kokkos-kernels not found:"
)
build_tree_case(no_yaml_cpp)
set_tests_properties(build_tree_no_yaml_cpp PROPERTIES PASS_REGULAR_EXPRESSION "CATChem's yaml-cpp not found:")
