# The config generator (task 5) on the real C48 manifest: the generated set under build/gen/C48 is what task 6
# runs; here it proves the generator works on the mockdata fixture's manifest and that CECE's schema accepts
# the emitted YAML. `uv run --no-sync` uses the image's /opt/venv; the working directory is the repository
# root, so the settings' relative paths (the submodule mapping, the species file, the validator) resolve.

find_program(UV_EXECUTABLE uv REQUIRED)

set(GEN_DIR ${PROJECT_BINARY_DIR}/gen/C48)
add_test(
  NAME gen_configs_c48
  COMMAND
    ${UV_EXECUTABLE} run --no-sync python -m tools.gen_configs
    --manifest data/C48/manifest.yaml --out ${GEN_DIR} --pets 6
  WORKING_DIRECTORY ${PROJECT_SOURCE_DIR}
)
set_tests_properties(
  gen_configs_c48
  PROPERTIES
    FIXTURES_REQUIRED mockdata
    FIXTURES_SETUP genconfigs
    LABELS ci
    TIMEOUT 120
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
add_test(
  NAME gen_configs_c96
  COMMAND
    ${UV_EXECUTABLE} run --no-sync python -m tools.gen_configs
    --manifest data/C96/manifest.yaml --out ${PROJECT_BINARY_DIR}/gen/C96 --pets 6
  WORKING_DIRECTORY ${PROJECT_SOURCE_DIR}
)
set_tests_properties(
  gen_configs_c96
  PROPERTIES
    FIXTURES_REQUIRED mockdata_c96
    FIXTURES_SETUP genconfigs_c96
    LABELS c96
    TIMEOUT 120
)

# A 12-PET C48 set (1 x 2 DEs per tile) for proto_cece_met_catchem_np12, the three-component run on a layout
# that needs CECE's corner halo.
add_test(
  NAME gen_configs_c48_np12
  COMMAND
    ${UV_EXECUTABLE} run --no-sync python -m tools.gen_configs
    --manifest data/C48/manifest.yaml --out ${PROJECT_BINARY_DIR}/gen/C48_np12 --pets 12
  WORKING_DIRECTORY ${PROJECT_SOURCE_DIR}
)
set_tests_properties(
  gen_configs_c48_np12
  PROPERTIES
    FIXTURES_REQUIRED mockdata
    FIXTURES_SETUP genconfigs_np12
    LABELS ci
    TIMEOUT 120
)

# Task 7: a C48 set whose CECE does not provide extemis_anthro_NO (CATChem still advertises it), for the
# unconnected-import failure case of proto_cece_met_catchem under processes/extemis/source: nuopc_import.
add_test(
  NAME gen_configs_c48_unconnected
  COMMAND
    ${UV_EXECUTABLE} run --no-sync python -m tools.gen_configs
    --manifest data/C48/manifest.yaml --out ${PROJECT_BINARY_DIR}/gen/C48_unconnected --pets 6
    --cece-omit anthro/NO
  WORKING_DIRECTORY ${PROJECT_SOURCE_DIR}
)
set_tests_properties(
  gen_configs_c48_unconnected
  PROPERTIES
    FIXTURES_REQUIRED mockdata
    FIXTURES_SETUP genconfigs_unconnected
    LABELS ci
    TIMEOUT 120
)

# Issue #18: the realistic set (CATChem's production categories, tools/defaults/gen_configs_realistic.yaml) from
# the realistic C48 manifest; the generator also writes the per-run window files of the daily series under
# build/gen/C48_realistic/streams (CECE reads one file per stream). Registered only with the realistic defaults.
if(EXISTS ${PROJECT_SOURCE_DIR}/tools/defaults/manifest_realistic.yaml)
  set(GEN_DIR_REALISTIC ${PROJECT_BINARY_DIR}/gen/C48_realistic)
  add_test(
    NAME gen_configs_realistic
    COMMAND
      ${UV_EXECUTABLE} run --no-sync python -m tools.gen_configs
      --manifest data/C48_realistic/manifest.yaml --out ${GEN_DIR_REALISTIC} --pets 6
      --defaults tools/defaults/gen_configs_realistic.yaml
    WORKING_DIRECTORY ${PROJECT_SOURCE_DIR}
  )
  set_tests_properties(
    gen_configs_realistic
    PROPERTIES
      FIXTURES_REQUIRED mockdata_realistic
      FIXTURES_SETUP genconfigs_realistic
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
