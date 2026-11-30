# Stand-in for CMake's FindOpenMP in tests/build_tree/standin (no compiler there): the imported target the
# build-tree modules link, and nothing else.
if(NOT TARGET OpenMP::OpenMP_CXX)
  add_library(OpenMP::OpenMP_CXX INTERFACE IMPORTED)
endif()
set(OpenMP_CXX_FOUND TRUE)
set(OpenMP_FOUND TRUE)
