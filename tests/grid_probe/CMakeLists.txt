# grid_probe, label `probe` (never part of ci): prints what each PET can read from the task-2 mosaic grid
# (tile of the local DE, centre and corner coordinate bounds, the DistGrid's per-DE blocks, the area check)
# and the corner-halo experiment of CECE issue 163 (closed ring per DE, corners from neighbouring DEs, the
# ring written to corner_ring_mosaic_pet<p>.txt in the run directory.
# Run on the cloud builder with `tools/ci.sh test probe -V` (ctest prints the probe's stdout only in verbose mode).

add_executable(grid_probe grid_probe.F90)
target_link_libraries(grid_probe PRIVATE esmf MPI::MPI_Fortran MPI::MPI_CXX)
set_target_properties(grid_probe PROPERTIES LINKER_LANGUAGE Fortran Fortran_MODULE_DIRECTORY ${CMAKE_CURRENT_BINARY_DIR}/mod)
target_compile_options(grid_probe PRIVATE $<$<COMPILE_LANGUAGE:Fortran>:-Wall;-ffree-line-length-none>)

# PET count and the per-tile decomposition (DEs along i, along j): 1 x 1, 1 x 2 and 2 x 2 DEs per tile.
foreach(LAYOUT IN ITEMS "6;1;1" "12;1;2" "24;2;2")
  list(GET LAYOUT 0 RANKS)
  list(GET LAYOUT 1 DE_I)
  list(GET LAYOUT 2 DE_J)
  set(_run_dir ${CMAKE_CURRENT_BINARY_DIR}/run_np${RANKS})
  file(MAKE_DIRECTORY ${_run_dir})
  add_test(
    NAME grid_probe_np${RANKS}
    COMMAND
      ${MPIEXEC_EXECUTABLE} ${MPIEXEC_NUMPROC_FLAG} ${RANKS} ${MPIEXEC_PREFLAGS}
      $<TARGET_FILE:grid_probe> ${PROJECT_SOURCE_DIR}/data/C48/fix/C48_mosaic.nc ${PROJECT_SOURCE_DIR}/data/C48/fix/
      ${DE_I} ${DE_J}
    WORKING_DIRECTORY ${_run_dir}
  )
  set_tests_properties(
    grid_probe_np${RANKS}
    PROPERTIES
      FIXTURES_REQUIRED mockdata
      LABELS probe
      PASS_REGULAR_EXPRESSION "grid_probe: done"
      TIMEOUT 600
  )
endforeach()
