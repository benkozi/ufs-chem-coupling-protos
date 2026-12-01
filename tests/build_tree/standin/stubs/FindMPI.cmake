# Stand-in for CMake's FindMPI in tests/build_tree/standin (no compiler there): the imported targets the
# build-tree modules link, and nothing else.
foreach(_lang C CXX Fortran)
  if(NOT TARGET MPI::MPI_${_lang})
    add_library(MPI::MPI_${_lang} INTERFACE IMPORTED)
  endif()
endforeach()
set(MPI_FOUND TRUE)
