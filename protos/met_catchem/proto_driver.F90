!> The prototype driver (NUOPC_Driver), mirroring UFSDriver.F90's mechanics on an ESMF_Config of the
!! ufs.configure shape: a component list (EARTH_component_list:, the labels in the order they are added;
!! the weather model's are ATM, CHM and CECE), per label the model that plays it (<LABEL>_model: proto_met,
!! catchem or cece, as UFSDriver selects fv3 or catchem), its PET list and attribute block, and a runSeq::
!! block ingested with NUOPC_DriverIngestRunSequence. proto_met is MET, the analytic meteorology provider
!! standing in for the FV3 cap. It reads the task-2 manifest for the clock and the fix-file paths, creates
!! the cubed-sphere grid once with ESMF_GridCreateMosaic and attaches it to MET only. CATChem takes its grid
!! from the shared rank-4 tracer import, and CECE from the same field of MET (CECE_SetHostGeometry), as both
!! will from the ATM cap in the ufs-weather-model, where the driver never holds the grid. One DE per PET is
!! enforced here, because CECE's host-block path needs it.
!!
!! The run sequence is the weather model's. MET can also consume CECE exports (met_hosted_imports::, the
!! totals the conservation checks read), which the weather model's ATM does not: the connector line that
!! feeds them, `<cece label> -> <met label>`, is added here, before `<met label> phase2`, so the configure
!! file keeps the weather model's runSeq:: (issue #21).
module proto_driver
  use ESMF
  use NUOPC
  use NUOPC_Driver, only: driverSS => SetServices, label_SetModelServices, label_SetRunSequence, &
                          NUOPC_DriverAddComp, NUOPC_DriverIngestRunSequence, NUOPC_DriverPrint
  use cc_nuopc, only: catchem_SS => SetServices, catchem_SV => SetVM, cc_nuopc_set_config_file, cc_nuopc_set_field_mapping_file
  use cece_cap_mod, only: cece_SS => CECE_SetServices, CECE_SetConfigPath, CECE_SetHostGeometry
  use proto_met, only: met_SS => SetServices, proto_met_configure, TRACER_FIELD, PHASE2
  use proto_totals, only: hosted_spec
  use proto_manifest
  implicit none
  private

  public :: SetServices

  integer, parameter :: N_TILES = 6

  ! What SetRunSequence needs from SetModelServices: how many imports MET hosts, and the labels of the
  ! components that play MET and CECE (empty when the run has none).
  integer, save :: n_hosted = 0
  character(len=ESMF_MAXSTR), save :: hosting_label = "", cece_label = ""

contains

  subroutine SetServices(driver, rc)
    type(ESMF_GridComp) :: driver
    integer, intent(out) :: rc
    rc = ESMF_SUCCESS
    call NUOPC_CompDerive(driver, driverSS, rc=rc)
    if (ESMF_LogFoundError(rcToCheck=rc, msg=ESMF_LOGERR_PASSTHRU, line=__LINE__, file=__FILE__)) return
    call NUOPC_CompSpecialize(driver, specLabel=label_SetModelServices, specRoutine=SetModelServices, rc=rc)
    if (ESMF_LogFoundError(rcToCheck=rc, msg=ESMF_LOGERR_PASSTHRU, line=__LINE__, file=__FILE__)) return
    call NUOPC_CompSpecialize(driver, specLabel=label_SetRunSequence, specRoutine=SetRunSequence, rc=rc)
    if (ESMF_LogFoundError(rcToCheck=rc, msg=ESMF_LOGERR_PASSTHRU, line=__LINE__, file=__FILE__)) return
  end subroutine SetServices

  subroutine SetModelServices(driver, rc)
    type(ESMF_GridComp) :: driver
    integer, intent(out) :: rc
    type(ESMF_Config) :: config
    type(ESMF_VM) :: vm
    type(ESMF_Clock) :: clock
    type(ESMF_Time) :: stop_time
    type(ESMF_TimeInterval) :: step, duration
    type(ESMF_Grid) :: grid
    type(ESMF_GridComp) :: child, met_comp
    type(proto_manifest_type) :: m
    type(hosted_spec), allocatable :: hosted(:)
    character(len=ESMF_MAXPATHLEN) :: manifest, data_root, catchem_config, cece_config, mapping
    character(len=64) :: ccpp_suite
    character(len=ESMF_MAXSTR), allocatable :: comp_labels(:), comp_models(:)
    character(len=ESMF_MAXSTR) :: met_label
    character(len=32) :: grid_source, fv3_like
    character(len=:), allocatable :: mosaic, fix_dir
    character(len=ESMF_MAXSTR) :: msg
    integer :: pet_count, local_pet, per_tile, local_de_count, tile_count, tile_size, t, n_comps, i, run_hours, &
               ccpp_block_size
    integer :: reg_decomp(2, N_TILES), decomp(2)
    type(ESMF_Decomp_Flag) :: decomp_flags(2, N_TILES)
    logical :: have_decomp, have_met, have_cece

    rc = ESMF_SUCCESS
    call ESMF_GridCompGet(driver, config=config, vm=vm, rc=rc)
    if (ESMF_LogFoundError(rcToCheck=rc, msg=ESMF_LOGERR_PASSTHRU, line=__LINE__, file=__FILE__)) return
    call ESMF_VMGet(vm, petCount=pet_count, localPet=local_pet, rc=rc)
    if (ESMF_LogFoundError(rcToCheck=rc, msg=ESMF_LOGERR_PASSTHRU, line=__LINE__, file=__FILE__)) return

    ! --- config keys ---
    call ESMF_ConfigGetAttribute(config, manifest, label="manifest:", rc=rc)
    if (ESMF_LogFoundError(rcToCheck=rc, msg="config key 'manifest:' missing", line=__LINE__, file=__FILE__)) return
    call ESMF_ConfigGetAttribute(config, data_root, label="data_root:", default=".", rc=rc)
    if (ESMF_LogFoundError(rcToCheck=rc, msg=ESMF_LOGERR_PASSTHRU, line=__LINE__, file=__FILE__)) return
    ! The three path keys default to the names a weather-model run directory holds (the CATChem cap's own
    ! defaults, and the name UFSDriver will pass to CECE_SetConfigPath), so a configure file without them,
    ! like the weather model's, runs from a staged directory (ESMF_refdoc 48.3.10: default= applies when the
    ! label is not found).
    call ESMF_ConfigGetAttribute(config, mapping, label="catchem_field_mapping_file:", default="CATChem_field_mapping.yml", rc=rc)
    if (ESMF_LogFoundError(rcToCheck=rc, msg="config key 'catchem_field_mapping_file:'", line=__LINE__, file=__FILE__)) return
    call ESMF_ConfigFindLabel(config, "regdecomp_per_tile:", isPresent=have_decomp, rc=rc)
    if (ESMF_LogFoundError(rcToCheck=rc, msg=ESMF_LOGERR_PASSTHRU, line=__LINE__, file=__FILE__)) return
    ! the component list, the UFSDriver way (ESMF_ConfigGetLen, then the value list)
    n_comps = ESMF_ConfigGetLen(config, label="EARTH_component_list:", rc=rc)
    if (ESMF_LogFoundError(rcToCheck=rc, msg="config key 'EARTH_component_list:' missing", line=__LINE__, file=__FILE__)) return
    if (n_comps < 1) then
      call fail(local_pet, "driver: EARTH_component_list: names no component", rc)
      return
    end if
    allocate (comp_labels(n_comps))
    call ESMF_ConfigGetAttribute(config, valueList=comp_labels, label="EARTH_component_list:", count=n_comps, rc=rc)
    if (ESMF_LogFoundError(rcToCheck=rc, msg="config key 'EARTH_component_list:' unreadable", line=__LINE__, file=__FILE__)) return
    ! the model behind each label, the UFSDriver way (<LABEL>_model:)
    allocate (comp_models(n_comps))
    do i = 1, n_comps
      call ESMF_ConfigGetAttribute(config, comp_models(i), label=trim(comp_labels(i))//"_model:", rc=rc)
      if (ESMF_LogFoundError(rcToCheck=rc, msg="config key '"//trim(comp_labels(i))//"_model:' missing", line=__LINE__, file=__FILE__)) return
      select case (trim(comp_models(i)))
      case ("proto_met", "catchem", "cece")
      case default
        call fail(local_pet, "driver: unknown model '"//trim(comp_models(i))//"' in "//trim(comp_labels(i))// &
                  "_model: (proto_met, catchem, cece)", rc)
        return
      end select
    end do
    have_cece = any(comp_models == "cece")
    call read_hosted_imports(config, hosted, rc); if (rc /= ESMF_SUCCESS) return
    n_hosted = size(hosted)
    ! set again below, per component: SetRunSequence reads what this call found, not an earlier one
    hosting_label = ""
    cece_label = ""

    ! --- the manifest: clock and fix files ---
    call manifest_read(trim(manifest), m, rc)
    if (ESMF_LogFoundError(rcToCheck=rc, msg="driver: manifest "//trim(manifest), line=__LINE__, file=__FILE__)) return
    call ESMF_TimeIntervalSet(step, s=m%step_seconds, rc=rc)
    if (ESMF_LogFoundError(rcToCheck=rc, msg=ESMF_LOGERR_PASSTHRU, line=__LINE__, file=__FILE__)) return
    ! `run_hours:` runs part of the manifest's clock (ESMF_refdoc 48.3.10): a short run on a day's data.
    call ESMF_ConfigGetAttribute(config, run_hours, label="run_hours:", default=m%duration_hours, rc=rc)
    if (ESMF_LogFoundError(rcToCheck=rc, msg="config key 'run_hours:'", line=__LINE__, file=__FILE__)) return
    if (run_hours < 1 .or. run_hours > m%duration_hours) then
      write (msg, '(a,i0,a,i0)') "driver: run_hours: ", run_hours, " is not from 1 to the manifest's clock.duration_hours, ", &
        m%duration_hours
      call ESMF_LogSetError(ESMF_RC_ARG_BAD, msg=trim(msg), line=__LINE__, file=__FILE__, rcToReturn=rc)
      return
    end if
    if (run_hours /= m%duration_hours) then
      write (msg, '(a,i0,a,i0,a)') "driver: run length ", run_hours, " h (run_hours:) of the manifest's ", m%duration_hours, " h"
      call ESMF_LogWrite(trim(msg), ESMF_LOGMSG_INFO)
    end if
    call ESMF_TimeIntervalSet(duration, h=run_hours, rc=rc)
    if (ESMF_LogFoundError(rcToCheck=rc, msg=ESMF_LOGERR_PASSTHRU, line=__LINE__, file=__FILE__)) return
    stop_time = m%start + duration
    clock = ESMF_ClockCreate(name="met_catchem clock", timeStep=step, startTime=m%start, stopTime=stop_time, rc=rc)
    if (ESMF_LogFoundError(rcToCheck=rc, msg=ESMF_LOGERR_PASSTHRU, line=__LINE__, file=__FILE__)) return
    call ESMF_GridCompSet(driver, clock=clock, rc=rc)
    if (ESMF_LogFoundError(rcToCheck=rc, msg=ESMF_LOGERR_PASSTHRU, line=__LINE__, file=__FILE__)) return

    ! --- the PET rule: six tiles, one DE per PET ---
    if (mod(pet_count, N_TILES) /= 0) then
      write (msg, '(a,i0,a)') "met_catchem: PET count ", pet_count, " must be a multiple of 6 (one DE per PET on six tiles)"
      call fail(local_pet, trim(msg), rc)
      return
    end if
    per_tile = pet_count / N_TILES
    if (have_decomp) then
      call ESMF_ConfigGetAttribute(config, decomp, count=2, label="regdecomp_per_tile:", rc=rc)
      if (ESMF_LogFoundError(rcToCheck=rc, msg="config key 'regdecomp_per_tile:' needs two integers", line=__LINE__, file=__FILE__)) return
      if (decomp(1) * decomp(2) /= per_tile) then
        write (msg, '(a,i0,a,i0,a,i0,a)') "met_catchem: regdecomp_per_tile ", decomp(1), " x ", decomp(2), &
          " must equal the PET count per tile ", per_tile, " (one DE per PET)"
        call fail(local_pet, trim(msg), rc)
        return
      end if
    else
      decomp = (/1, per_tile/)
    end if
    do t = 1, N_TILES
      reg_decomp(:, t) = decomp
    end do
    ! FV3's decomposition rule, so a layout that does not divide the tile evenly splits as the ATM cap's
    ! fcst_grid does (UFSATM/fv3/module_fcst_grid_comp.F90:232-241: decompflagPTile SYMMEDGEMAX in both
    ! dimensions of every tile; ESMF's default is BALANCED, ESMF_refdoc 55.14). With one or two DEs along a
    ! dimension of an even tile size the two rules give the same split.
    decomp_flags = ESMF_DECOMP_SYMMEDGEMAX
    ! Several DEs per tile are fine with CECE in the run: its cap closes the corner ring of a DE that does not
    ! reach its tile's upper edges with a halo of the grid's CORNER-stagger coordinates (CECE issue 163).

    ! --- the grid, once: from the task-2 mosaic (tileFilePath: the mosaic's gridlocation is a stale HPC path),
    !     or analytic for the file-free debug mode ---
    call ESMF_ConfigGetAttribute(config, grid_source, label="grid_source:", default="mosaic", rc=rc)
    if (ESMF_LogFoundError(rcToCheck=rc, msg=ESMF_LOGERR_PASSTHRU, line=__LINE__, file=__FILE__)) return
    select case (trim(grid_source))
    case ("mosaic")
      mosaic = join_path(trim(data_root), trim(m%mosaic))
      fix_dir = join_path(trim(data_root), trim(m%fix_directory))//'/'
      grid = ESMF_GridCreateMosaic(filename=mosaic, regDecompPTile=reg_decomp, decompflagPTile=decomp_flags, tileFilePath=fix_dir, &
                                   staggerLocList=(/ESMF_STAGGERLOC_CENTER, ESMF_STAGGERLOC_CORNER/), name=trim(m%resolution), rc=rc)
      if (ESMF_LogFoundError(rcToCheck=rc, msg="driver: ESMF_GridCreateMosaic "//mosaic, line=__LINE__, file=__FILE__)) return
    case ("analytic")
      read (m%resolution(2:), *, iostat=t) tile_size
      if (t /= 0 .or. tile_size <= 0) then
        call fail(local_pet, "met_catchem: cannot read the tile size from resolution '"//trim(m%resolution)//"'", rc)
        return
      end if
      grid = ESMF_GridCreateCubedSphere(tileSize=tile_size, regDecompPTile=reg_decomp, decompflagPTile=decomp_flags, &
                                        coordSys=ESMF_COORDSYS_SPH_DEG, &
                                        staggerLocList=(/ESMF_STAGGERLOC_CENTER, ESMF_STAGGERLOC_CORNER/), name=trim(m%resolution)//"_analytic", rc=rc)
      if (ESMF_LogFoundError(rcToCheck=rc, msg="driver: ESMF_GridCreateCubedSphere", line=__LINE__, file=__FILE__)) return
      call ESMF_LogWrite("driver: grid_source analytic (ESMF_GridCreateCubedSphere, debug mode; the prototype's grid is the mosaic)", &
                         ESMF_LOGMSG_WARNING)
    case default
      call fail(local_pet, "met_catchem: grid_source must be mosaic or analytic, got '"//trim(grid_source)//"'", rc)
      return
    end select
    call ESMF_GridGet(grid, localDECount=local_de_count, tileCount=tile_count, rc=rc)
    if (ESMF_LogFoundError(rcToCheck=rc, msg=ESMF_LOGERR_PASSTHRU, line=__LINE__, file=__FILE__)) return
    if (local_de_count /= 1) then
      write (msg, '(a,i0,a,i0,a)') "met_catchem: PET ", local_pet, " holds ", local_de_count, " DEs; exactly one is required"
      call fail(local_pet, trim(msg), rc)
      return
    end if
    write (msg, '(a,a,a,i0,a,i0,a,i0,a,i0,a)') "driver: grid ", trim(m%resolution), " tileCount=", tile_count, &
      " regDecompPTile=", decomp(1), "x", decomp(2), " per tile, petCount=", pet_count, ", one DE per PET"
    call ESMF_LogWrite(trim(msg), ESMF_LOGMSG_INFO)
    if (local_pet == 0) print '(a)', trim(msg)

    ! --- components, in the order of EARTH_component_list (every initialize phase runs in that order); the
    !     grid goes to MET only ---
    have_met = .false.
    call cc_nuopc_set_field_mapping_file(trim(mapping))
    ! `ccpp_suite:` makes MET the CCPP host of that suite (one of those compiled in: esmApp --ccpp-suites), with
    ! CATChem configured by the file the cap would read.
    call ESMF_ConfigGetAttribute(config, ccpp_suite, label="ccpp_suite:", default="", rc=rc)
    if (ESMF_LogFoundError(rcToCheck=rc, msg="config key 'ccpp_suite:'", line=__LINE__, file=__FILE__)) return
    call ESMF_ConfigGetAttribute(config, catchem_config, label="catchem_config_file:", default="CATChem_new_config.yml", rc=rc)
    if (ESMF_LogFoundError(rcToCheck=rc, msg="config key 'catchem_config_file:'", line=__LINE__, file=__FILE__)) return
    if (len_trim(ccpp_suite) > 0) then
      call ESMF_LogWrite("driver: MET hosts the CCPP suite "//trim(ccpp_suite)//", CATChem config "//trim(catchem_config), &
                         ESMF_LOGMSG_INFO)
    end if
    ! `met_fv3_like: true` makes MET treat its coupler fields as UFSATM does (unconnected exports removed, the
    ! imports checked at phase1's time). Read as a word, so the accepted spellings are these two.
    call ESMF_ConfigGetAttribute(config, fv3_like, label="met_fv3_like:", default="false", rc=rc)
    if (ESMF_LogFoundError(rcToCheck=rc, msg="config key 'met_fv3_like:'", line=__LINE__, file=__FILE__)) return
    if (trim(fv3_like) /= "true" .and. trim(fv3_like) /= "false") then
      call ESMF_LogSetError(ESMF_RC_ARG_BAD, msg="driver: met_fv3_like: "//trim(fv3_like)//" is not true or false", &
                            line=__LINE__, file=__FILE__, rcToReturn=rc)
      return
    end if
    ! `ccpp_block_size:` makes MET call the suite's run phase once per block of that many columns; without it
    ! (or 0) each group runs once over all of a PET's columns, as the fork's host runs the CATChem groups.
    call ESMF_ConfigGetAttribute(config, ccpp_block_size, label="ccpp_block_size:", default=0, rc=rc)
    if (ESMF_LogFoundError(rcToCheck=rc, msg="config key 'ccpp_block_size:'", line=__LINE__, file=__FILE__)) return
    if (ccpp_block_size < 0 .or. (ccpp_block_size > 0 .and. len_trim(ccpp_suite) == 0)) then
      write (msg, '(a,i0,a)') "driver: ccpp_block_size: ", ccpp_block_size, " is negative, or no ccpp_suite: names a suite to block"
      call ESMF_LogSetError(ESMF_RC_ARG_BAD, msg=trim(msg), line=__LINE__, file=__FILE__, rcToReturn=rc)
      return
    end if
    call proto_met_configure(trim(manifest), trim(data_root), trim(mapping), hosted, trim(ccpp_suite), trim(catchem_config), &
                             trim(fv3_like) == "true", ccpp_block_size)
    do i = 1, n_comps
      select case (trim(comp_models(i)))
      case ("catchem")
        call ESMF_ConfigGetAttribute(config, catchem_config, label="catchem_config_file:", default="CATChem_new_config.yml", rc=rc)
        if (ESMF_LogFoundError(rcToCheck=rc, msg="config key 'catchem_config_file:'", line=__LINE__, file=__FILE__)) return
        call cc_nuopc_set_config_file(trim(catchem_config))
        call ESMF_LogWrite("driver: CATChem config "//trim(catchem_config)//", field mapping "//trim(mapping), ESMF_LOGMSG_INFO)
        call add_component(driver, config, trim(comp_labels(i)), pet_count, child, rc, catchem_SS, catchem_SV); if (rc /= ESMF_SUCCESS) return
      case ("proto_met")
        call add_component(driver, config, trim(comp_labels(i)), pet_count, child, rc, met_SS); if (rc /= ESMF_SUCCESS) return
        call ESMF_GridCompSet(child, grid=grid, rc=rc)
        if (ESMF_LogFoundError(rcToCheck=rc, msg=ESMF_LOGERR_PASSTHRU, line=__LINE__, file=__FILE__)) return
        met_comp = child
        met_label = comp_labels(i)
        hosting_label = comp_labels(i)
        have_met = .true.
      case ("cece")
        call ESMF_ConfigGetAttribute(config, cece_config, label="cece_config_file:", default="cece.yaml", rc=rc)
        if (ESMF_LogFoundError(rcToCheck=rc, msg="config key 'cece_config_file:'", line=__LINE__, file=__FILE__)) return
        call ESMF_LogWrite("driver: CECE config "//trim(cece_config), ESMF_LOGMSG_INFO)
        call CECE_SetConfigPath(trim(cece_config), rc)
        if (ESMF_LogFoundError(rcToCheck=rc, msg="CECE_SetConfigPath "//trim(cece_config), line=__LINE__, file=__FILE__)) return
        call add_component(driver, config, trim(comp_labels(i)), pet_count, child, rc, cece_SS); if (rc /= ESMF_SUCCESS) return
        cece_label = comp_labels(i)
      end select
    end do

    ! CECE's grid is the grid of MET's realized tracer field, the ESMF_Grid object CATChem also gets through
    ! reference sharing. Named here, after every component is added; the cap reads the field at the start of
    ! its realize phase and fails by name when MET does not precede CECE in the list (that order is the cap's
    ! to check: the driver only names the source).
    if (have_cece) then
      if (.not. have_met) then
        call fail(local_pet, "driver: a cece component needs a proto_met component in EARTH_component_list (its grid comes "// &
                  "from that component's "//TRACER_FIELD//")", rc)
        return
      end if
      call CECE_SetHostGeometry(met_comp, TRACER_FIELD, rc)
      if (ESMF_LogFoundError(rcToCheck=rc, msg="CECE_SetHostGeometry "//trim(met_label)//"/"//TRACER_FIELD, line=__LINE__, file=__FILE__)) return
      call ESMF_LogWrite("driver: CECE takes its grid from "//trim(met_label)//"/"//TRACER_FIELD, ESMF_LOGMSG_INFO)
    end if
  end subroutine SetModelServices

  !> The optional `met_hosted_imports::` table: one row per field MET hosts as a reference-shared import,
  !! `<standard name> <category> <variable> <source file>` (the last three name the totals record).
  subroutine read_hosted_imports(config, hosted, rc)
    type(ESMF_Config), intent(inout) :: config
    type(hosted_spec), allocatable, intent(out) :: hosted(:)
    integer, intent(out) :: rc
    type(NUOPC_FreeFormat) :: table
    character(len=NUOPC_FreeFormatLen), allocatable :: tokens(:)
    integer :: n, i, n_tokens
    character(len=ESMF_MAXSTR) :: msg
    rc = ESMF_SUCCESS
    table = NUOPC_FreeFormatCreate(config, label="met_hosted_imports::", relaxedflag=.true., rc=rc)
    if (ESMF_LogFoundError(rcToCheck=rc, msg=ESMF_LOGERR_PASSTHRU, line=__LINE__, file=__FILE__)) return
    call NUOPC_FreeFormatGet(table, lineCount=n, rc=rc)
    if (ESMF_LogFoundError(rcToCheck=rc, msg=ESMF_LOGERR_PASSTHRU, line=__LINE__, file=__FILE__)) return
    allocate (hosted(n))
    do i = 1, n
      call NUOPC_FreeFormatGetLine(table, line=i, tokenCount=n_tokens, rc=rc)
      if (ESMF_LogFoundError(rcToCheck=rc, msg=ESMF_LOGERR_PASSTHRU, line=__LINE__, file=__FILE__)) return
      if (n_tokens /= 4) then
        write (msg, '(a,i0,a,i0,a)') "driver: met_hosted_imports:: row ", i, " has ", n_tokens, &
          " tokens; expected <standard name> <category> <variable> <source file>"
        call ESMF_LogSetError(ESMF_RC_ARG_BAD, msg=trim(msg), line=__LINE__, file=__FILE__, rcToReturn=rc)
        return
      end if
      allocate (tokens(n_tokens))
      call NUOPC_FreeFormatGetLine(table, line=i, tokenList=tokens, rc=rc)
      if (ESMF_LogFoundError(rcToCheck=rc, msg=ESMF_LOGERR_PASSTHRU, line=__LINE__, file=__FILE__)) return
      hosted(i)%standard_name = trim(tokens(1))
      hosted(i)%category = trim(tokens(2))
      hosted(i)%variable = trim(tokens(3))
      hosted(i)%file = trim(tokens(4))
      deallocate (tokens)
    end do
    call NUOPC_FreeFormatDestroy(table, rc=rc)
    if (ESMF_LogFoundError(rcToCheck=rc, msg=ESMF_LOGERR_PASSTHRU, line=__LINE__, file=__FILE__)) return
    if (n > 0) then
      write (msg, '(a,i0,a)') "driver: MET hosts ", n, " import(s) from met_hosted_imports::"
      call ESMF_LogWrite(trim(msg), ESMF_LOGMSG_INFO)
    end if
  end subroutine read_hosted_imports

  !> Add a child on its <PREFIX>_petlist_bounds: (default all PETs) and ingest <PREFIX>_attributes::.
  subroutine add_component(driver, config, prefix, pet_count, comp, rc, set_services, set_vm)
    type(ESMF_GridComp) :: driver
    type(ESMF_Config), intent(inout) :: config
    character(len=*), intent(in) :: prefix
    integer, intent(in) :: pet_count
    type(ESMF_GridComp), intent(out) :: comp
    integer, intent(out) :: rc
    interface
      recursive subroutine set_services(gridcomp, rc)
        use ESMF
        implicit none
        type(ESMF_GridComp) :: gridcomp
        integer, intent(out) :: rc
      end subroutine set_services
      recursive subroutine set_vm(gridcomp, rc)
        use ESMF
        implicit none
        type(ESMF_GridComp) :: gridcomp
        integer, intent(out) :: rc
      end subroutine set_vm
    end interface
    optional :: set_vm
    integer :: bounds(2), i
    integer, allocatable :: pet_list(:)
    type(NUOPC_FreeFormat) :: attributes
    character(len=ESMF_MAXSTR) :: msg

    rc = ESMF_SUCCESS
    call ESMF_ConfigGetAttribute(config, bounds, count=2, label=prefix//"_petlist_bounds:", default=-1, rc=rc)
    if (ESMF_LogFoundError(rcToCheck=rc, msg="config key '"//prefix//"_petlist_bounds:'", line=__LINE__, file=__FILE__)) return
    if (bounds(1) < 0) bounds = (/0, pet_count - 1/)
    if (bounds(2) >= pet_count .or. bounds(1) > bounds(2)) then
      write (msg, '(a,a,a,i0,1x,i0,a,i0,a)') "met_catchem: ", prefix, "_petlist_bounds ", bounds(1), bounds(2), &
        " outside 0..", pet_count - 1, ""
      call ESMF_LogSetError(ESMF_RC_ARG_BAD, msg=trim(msg), line=__LINE__, file=__FILE__, rcToReturn=rc)
      return
    end if
    allocate (pet_list(bounds(2) - bounds(1) + 1))
    pet_list = (/(i, i=bounds(1), bounds(2))/)
    if (present(set_vm)) then
      call NUOPC_DriverAddComp(driver, prefix, compSetServicesRoutine=set_services, compSetVMRoutine=set_vm, &
                               petList=pet_list, comp=comp, rc=rc)
    else
      call NUOPC_DriverAddComp(driver, prefix, compSetServicesRoutine=set_services, petList=pet_list, comp=comp, rc=rc)
    end if
    if (ESMF_LogFoundError(rcToCheck=rc, msg="driver: add "//prefix, line=__LINE__, file=__FILE__)) return
    attributes = NUOPC_FreeFormatCreate(config, label=prefix//"_attributes::", relaxedflag=.true., rc=rc)
    if (ESMF_LogFoundError(rcToCheck=rc, msg=ESMF_LOGERR_PASSTHRU, line=__LINE__, file=__FILE__)) return
    call NUOPC_CompAttributeIngest(comp, attributes, addFlag=.true., rc=rc)
    if (ESMF_LogFoundError(rcToCheck=rc, msg=ESMF_LOGERR_PASSTHRU, line=__LINE__, file=__FILE__)) return
    call NUOPC_FreeFormatDestroy(attributes, rc=rc)
    if (ESMF_LogFoundError(rcToCheck=rc, msg=ESMF_LOGERR_PASSTHRU, line=__LINE__, file=__FILE__)) return
    write (msg, '(a,a,a,i0,a,i0)') "driver: added ", prefix, " on PETs ", bounds(1), "..", bounds(2)
    call ESMF_LogWrite(trim(msg), ESMF_LOGMSG_INFO)
  end subroutine add_component

  subroutine SetRunSequence(driver, rc)
    type(ESMF_GridComp) :: driver
    integer, intent(out) :: rc
    type(ESMF_Config) :: config
    type(NUOPC_FreeFormat) :: run_seq
    rc = ESMF_SUCCESS
    call ESMF_GridCompGet(driver, config=config, rc=rc)
    if (ESMF_LogFoundError(rcToCheck=rc, msg=ESMF_LOGERR_PASSTHRU, line=__LINE__, file=__FILE__)) return
    run_seq = NUOPC_FreeFormatCreate(config, label="runSeq::", rc=rc)
    if (ESMF_LogFoundError(rcToCheck=rc, msg="config block 'runSeq::' missing", line=__LINE__, file=__FILE__)) return
    call add_totals_connector(run_seq, rc); if (rc /= ESMF_SUCCESS) return
    call NUOPC_DriverIngestRunSequence(driver, run_seq, autoAddConnectors=.true., rc=rc)
    if (ESMF_LogFoundError(rcToCheck=rc, msg=ESMF_LOGERR_PASSTHRU, line=__LINE__, file=__FILE__)) return
    call NUOPC_FreeFormatDestroy(run_seq, rc=rc)
    if (ESMF_LogFoundError(rcToCheck=rc, msg=ESMF_LOGERR_PASSTHRU, line=__LINE__, file=__FILE__)) return
    call NUOPC_DriverPrint(driver, orderflag=.true., rc=rc)
    if (ESMF_LogFoundError(rcToCheck=rc, msg=ESMF_LOGERR_PASSTHRU, line=__LINE__, file=__FILE__)) return
  end subroutine SetRunSequence

  !> When MET hosts imports and a CECE component runs, insert the line `<cece label> -> <met label>` before
  !! `<met label> phase2` (the phase that totals the hosted imports), unless runSeq:: already has it.
  !! NUOPC_DriverIngestRunSequence(autoAddConnectors=.true.) then creates the connector like any other the
  !! sequence names. NUOPC_FreeFormatAdd with `line` moves the lines from that position on down by one
  !! (NUOPC_FreeFormatDef.F90, ESMF 8.9.1). Without a CECE component nothing is added and MET reports its
  !! hosted import unconnected by name.
  subroutine add_totals_connector(run_seq, rc)
    type(NUOPC_FreeFormat), intent(inout) :: run_seq
    integer, intent(out) :: rc
    character(len=NUOPC_FreeFormatLen), allocatable :: tokens(:)
    character(len=NUOPC_FreeFormatLen) :: connector(1)
    character(len=ESMF_MAXSTR) :: msg
    integer :: n, i, n_tokens, at, stat
    rc = ESMF_SUCCESS
    if (n_hosted == 0 .or. len_trim(cece_label) == 0 .or. len_trim(hosting_label) == 0) return
    call NUOPC_FreeFormatGet(run_seq, lineCount=n, rc=rc)
    if (ESMF_LogFoundError(rcToCheck=rc, msg=ESMF_LOGERR_PASSTHRU, line=__LINE__, file=__FILE__)) return
    at = 0
    do i = 1, n
      call NUOPC_FreeFormatGetLine(run_seq, line=i, tokenCount=n_tokens, rc=rc)
      if (ESMF_LogFoundError(rcToCheck=rc, msg=ESMF_LOGERR_PASSTHRU, line=__LINE__, file=__FILE__)) return
      if (n_tokens < 2) cycle
      allocate (tokens(n_tokens), stat=stat)
      if (ESMF_LogFoundAllocError(statusToCheck=stat, msg="driver: the tokens of a run sequence line", &
                                  line=__LINE__, file=__FILE__, rcToReturn=rc)) return
      call NUOPC_FreeFormatGetLine(run_seq, line=i, tokenList=tokens, rc=rc)
      if (ESMF_LogFoundError(rcToCheck=rc, msg=ESMF_LOGERR_PASSTHRU, line=__LINE__, file=__FILE__)) return
      if (n_tokens >= 3) then
        if (trim(tokens(1)) == trim(cece_label) .and. trim(tokens(2)) == "->" .and. trim(tokens(3)) == trim(hosting_label)) then
          call ESMF_LogWrite('driver: run sequence already has "'//trim(cece_label)//" -> "//trim(hosting_label)//'"', ESMF_LOGMSG_INFO)
          return
        end if
      end if
      if (at == 0 .and. n_tokens == 2) then
        if (trim(tokens(1)) == trim(hosting_label) .and. trim(tokens(2)) == PHASE2) at = i
      end if
      deallocate (tokens)
    end do
    if (at == 0) then
      call ESMF_LogSetError(ESMF_RC_ARG_BAD, msg="driver: runSeq:: has no line `"//trim(hosting_label)//" "//PHASE2// &
                            "`; the connector of MET's hosted imports goes before it", line=__LINE__, file=__FILE__, rcToReturn=rc)
      return
    end if
    connector(1) = "    "//trim(cece_label)//" -> "//trim(hosting_label)
    call NUOPC_FreeFormatAdd(run_seq, stringList=connector, line=at, rc=rc)
    if (ESMF_LogFoundError(rcToCheck=rc, msg=ESMF_LOGERR_PASSTHRU, line=__LINE__, file=__FILE__)) return
    write (msg, '(a,i0,a)') 'driver: run sequence line "'//trim(cece_label)//" -> "//trim(hosting_label)//'" added before "'// &
      trim(hosting_label)//" "//PHASE2//'" (', n_hosted, " hosted import(s))"
    call ESMF_LogWrite(trim(msg), ESMF_LOGMSG_INFO)
  end subroutine add_totals_connector

  !> A clear message on stdout (PET 0) and in the log, then an error return.
  subroutine fail(local_pet, msg, rc)
    integer, intent(in) :: local_pet
    character(len=*), intent(in) :: msg
    integer, intent(out) :: rc
    if (local_pet == 0) then
      print '(a)', msg
      flush (6)
    end if
    call ESMF_LogSetError(ESMF_RC_ARG_BAD, msg=msg, line=__LINE__, file=__FILE__, rcToReturn=rc)
  end subroutine fail

end module proto_driver
