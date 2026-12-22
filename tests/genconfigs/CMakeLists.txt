# The config generator on the mock-data manifests: one configuration set per rung of the ladder
# (tools/defaults/ladder.yaml) and resolution, under build/gen. The prototype runs stage their run directories
# from these sets (cmake/rung.cmake, protos/*/CMakeLists.txt); here the generator is proved on each manifest
# and CECE's schema accepts the emitted YAML. See runbook.md section 24.

# Rung met_catchem (ATM CHM): seasalt alone, CATChem diagnostics on. The `local` set has them off, for the
# file-free debug run on a machine whose amd64 emulation cannot run the image's HDF5 (never part of ci).
protos_rung_set(
  NAME gen_configs_met_catchem_c48
  RUNG met_catchem
  RESOLUTION C48
  OUT met_catchem_C48
  FIXTURE genconfigs_met_catchem
  DATA_FIXTURE mockdata
  LABELS ci
)
protos_rung_set(
  NAME gen_configs_met_catchem_c96
  RUNG met_catchem
  RESOLUTION C96
  OUT met_catchem_C96
  FIXTURE genconfigs_met_catchem_c96
  DATA_FIXTURE mockdata_c96
  LABELS c96
)
protos_rung_set(
  NAME gen_configs_met_catchem_c48_local
  RUNG met_catchem
  RESOLUTION C48
  OUT met_catchem_C48_local
  FIXTURE genconfigs_met_catchem_local
  DATA_FIXTURE mockdata
  LABELS local
  ARGS --no-catchem-diagnostics
)

# Rung cece_met (ATM CECE): one species at one level, hosted by MET.
protos_rung_set(
  NAME gen_configs_cece_met_c48
  RUNG cece_met
  RESOLUTION C48
  OUT cece_met_C48
  FIXTURE genconfigs_cece_met
  DATA_FIXTURE mockdata
  LABELS ci
)
protos_rung_set(
  NAME gen_configs_cece_met_c96
  RUNG cece_met
  RESOLUTION C96
  OUT cece_met_C96
  FIXTURE genconfigs_cece_met_c96
  DATA_FIXTURE mockdata_c96
  LABELS c96
)

# Rung cece_met_catchem_ccpp (ATM CECE, issue #30 step 7): the analytic inventories through CATChem's CCPP
# emission scheme, MET the host of the suite and of every CECE export.
protos_rung_set(
  NAME gen_configs_cece_met_catchem_ccpp
  RUNG cece_met_catchem_ccpp
  RESOLUTION C48
  OUT cece_met_catchem_ccpp_C48
  FIXTURE genconfigs_cece_met_catchem_ccpp
  DATA_FIXTURE mockdata
  LABELS ci
)

# Rung cece_met_catchem (ATM CHM CECE) on the analytic inventories (task 6). One set serves every PET count:
# the layout is a staging option.
set(GEN_DIR ${PROJECT_BINARY_DIR}/gen/C48)
protos_rung_set(
  NAME gen_configs_c48
  RUNG cece_met_catchem
  RESOLUTION C48
  OUT C48
  FIXTURE genconfigs
  DATA_FIXTURE mockdata
  LABELS ci
)

# CECE's own validator on the emitted configuration (the generator ran it too; this is the independent check).
add_test(
  NAME gen_configs_cece_valid
  COMMAND
    ${UV_EXECUTABLE} run --no-sync python ${PROJECT_SOURCE_DIR}/extern/CECE/scripts/validate_cece_config.py
    ${GEN_DIR}/cece.yaml
  WORKING_DIRECTORY ${PROJECT_SOURCE_DIR}
)
set_tests_properties(
  gen_configs_cece_valid
  PROPERTIES FIXTURES_REQUIRED genconfigs LABELS ci TIMEOUT 120
)

# Task 6: the C96 set for proto_cece_met_catchem_c96 (label c96, after the C96 mock data).
protos_rung_set(
  NAME gen_configs_c96
  RUNG cece_met_catchem
  RESOLUTION C96
  OUT C96
  FIXTURE genconfigs_c96
  DATA_FIXTURE mockdata_c96
  LABELS c96
)

# Task 7: a C48 set whose CECE does not provide extemis_anthro_NO (CATChem still advertises it), for the
# unconnected-import failure case of proto_cece_met_catchem under processes/extemis/source: nuopc_import.
protos_rung_set(
  NAME gen_configs_c48_unconnected
  RUNG cece_met_catchem
  RESOLUTION C48
  OUT C48_unconnected
  FIXTURE genconfigs_unconnected
  DATA_FIXTURE mockdata
  LABELS ci
  ARGS --cece-omit anthro/NO
)

# Issue #18: rung cece_met_catchem_realistic (CATChem's production categories,
# tools/defaults/gen_configs_realistic.yaml) from the realistic C48 manifest; a daily series is named by its
# date-token pattern, which CECE expands (ufs-community/CECE#205), so the generator writes no data. Registered
# only with the realistic defaults.
if(EXISTS ${PROJECT_SOURCE_DIR}/tools/defaults/manifest_realistic.yaml)
  # Issue #30: the two rungs that run the same four processes through CATChem's cap and through CCPP. Both
  # read CATChem's production science config, whose settling takes the optics tables only the realistic data
  # set has (ExtData/monochromatic), so they are generated from that manifest; its meteorology and clock are
  # the analytic manifest's.
  foreach(_rung IN ITEMS met_catchem_removal met_catchem_ccpp)
    protos_rung_set(
      NAME gen_configs_${_rung}
      RUNG ${_rung}
      RESOLUTION C48_realistic
      OUT ${_rung}_C48
      FIXTURE genconfigs_${_rung}
      DATA_FIXTURE mockdata_realistic
      LABELS ci
    )
  endforeach()

  # Issue #30, step 4: CECE before the atmosphere, every export of the realistic set hosted by MET.
  protos_rung_set(
    NAME gen_configs_cece_met_all
    RUNG cece_met_all
    RESOLUTION C48_realistic
    OUT cece_met_all_C48
    FIXTURE genconfigs_cece_met_all
    DATA_FIXTURE mockdata_realistic
    LABELS ci
    TIMEOUT 300
  )

  set(GEN_DIR_REALISTIC ${PROJECT_BINARY_DIR}/gen/C48_realistic)
  protos_rung_set(
    NAME gen_configs_realistic
    RUNG cece_met_catchem_realistic
    RESOLUTION C48_realistic
    OUT C48_realistic
    FIXTURE genconfigs_realistic
    DATA_FIXTURE mockdata_realistic
    LABELS ci
    TIMEOUT 300
  )
  add_test(
    NAME gen_configs_realistic_cece_valid
    COMMAND
      ${UV_EXECUTABLE} run --no-sync python ${PROJECT_SOURCE_DIR}/extern/CECE/scripts/validate_cece_config.py
      ${GEN_DIR_REALISTIC}/cece.yaml
    WORKING_DIRECTORY ${PROJECT_SOURCE_DIR}
  )
  set_tests_properties(
    gen_configs_realistic_cece_valid
    PROPERTIES FIXTURES_REQUIRED genconfigs_realistic LABELS ci TIMEOUT 120
  )
endif()
