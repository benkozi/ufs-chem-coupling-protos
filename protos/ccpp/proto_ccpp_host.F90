!> The prototypes' CCPP host: what the host does with capgen's generated cap (module proto_ccpp_cap, built by
!! protos/ccpp/CMakeLists.txt from the suites of protos/ccpp/suites).
!!
!! The lifecycle follows the host of bbakernoaa/fv3atm (ccpp/CCPP_driver.F90, the `catchem_host_*` routines
!! and the steps of CCPP_step), call for call:
!!
!!   ccpp_host_init    CATChem's context (species count from the manifest of the science config, create, bind,
!!                     initialize the model), ccpp_register, the constituent array, ccpp_init,
!!                     ccpp_physics_init for every group
!!   ccpp_host_step    the interval's identity and clock, ccpp_physics_timestep_init, the host's tracers into
!!                     the constituent array, ccpp_physics_run for each group of the suite in order, the
!!                     constituents back into the host's tracers, ccpp_physics_timestep_final
!!   ccpp_host_final   ccpp_physics_final, the constituent array, the context, ccpp_final
!!
!!   ccpp_host_add_emission_field   one entry of the emission field list the schemes are given: a name and
!!                     the provider's storage (no copy). Called once per field after ccpp_host_init, before
!!                     the first step; ccpp_host_final empties the list.
!!
!! The state is this process's: one context for the PET's block of columns. The host associates the
!! meteorology pointers of proto_ccpp_data before ccpp_host_init and owns that memory; the tracers are the
!! host's array, passed to ccpp_host_step. The framework owns the constituent array (one copy of every
!! CATChem species, columns by layers), so the tracers are copied in and out each step, as the fork's host
!! does; the copy converts units, which the fork's does not.
module proto_ccpp_host

  use, intrinsic :: iso_c_binding, only: c_int, c_int64_t
  use, intrinsic :: iso_fortran_env, only: error_unit
  use, intrinsic :: ieee_arithmetic, only: ieee_is_finite
  use machine, only: kind_phys
  use proto_ccpp_cap, only: ccpp_register, ccpp_init, ccpp_physics_init, ccpp_physics_timestep_init, ccpp_physics_run, &
                            ccpp_physics_timestep_final, ccpp_physics_final, ccpp_final, ccpp_physics_suite_list, &
                            ccpp_physics_suite_part_list
  use ccpp_host_constituents, only: ccpp_register_constituents, ccpp_initialize_constituents, ccpp_constituents_array, &
                                    ccpp_model_const_properties, ccpp_deallocate_dynamic_constituents
  use ccpp_constituent_prop_mod, only: ccpp_constituent_properties_t, ccpp_constituent_prop_ptr_t
  use CATChem_API, only: CATChem_Manifest
  use CATChem_Context_Registry, only: ccpp_context_handle, ccpp_context_create, ccpp_context_bind_manifest, &
                                      ccpp_context_initialize_model, ccpp_context_destroy, CCPP_CTX_OK
  use proto_ccpp_data, only: ncols, nlev, nlevi, nlev_rad, nsoil, dtp, catchem_context_id, catchem_context_generation, &
                             catchem_interval_id, catchem_interval_token, catchem_process_subcycle, catchem_coupling_site, &
                             catchem_duration_seconds, catchem_year, catchem_month, catchem_day, catchem_day_of_year, &
                             catchem_hour, catchem_minute, catchem_second, catchem_emis_fields
  use catchem_emis_list, only: catchem_emis_list_add

  implicit none

  private

  public :: ccpp_host_print_suites, ccpp_host_init, ccpp_host_step, ccpp_host_final, ccpp_host_mass_ratio_factor
  public :: ccpp_host_add_emission_field, ccpp_host_emission_field_count, ccpp_host_block_count

  integer, parameter :: NAME_LEN = 64
  !> What the fork's host names the place in its step that runs the CATChem groups.
  character(len=*), parameter :: COUPLING_SITE = 'catchem-processes'
  !> A mass ratio above this after a step is reported (the fork's host uses the same bound).
  real(kind_phys), parameter :: RANGE_WARNING = 1.0e-2_kind_phys

  type(ccpp_context_handle), save :: handle
  character(len=NAME_LEN), save :: suite = ''
  character(len=NAME_LEN), allocatable, save :: groups(:)
  integer, save :: n_tracers = 0
  !> For each host tracer: its slot in the constituent array (0: CATChem has no such species) and the factor
  !! that turns the host's units into the constituent's.
  integer, allocatable, save :: slot(:)
  real(kind_phys), allocatable, save :: to_constituent(:)
  !> Columns per call of the run phase; 0 is one call over all of the process's columns, as the fork's host
  !! makes for the CATChem groups (fv3atm ccpp/CCPP_driver.F90: lb=1, ub=GFS_control%ncols).
  integer, save :: block_size = 0
  logical, save :: started = .false.

contains

  !> Print the suites compiled into this executable and each one's groups, one line per suite:
  !!   ccpp.n_suites=<n>
  !!   ccpp.suite=<name> groups=<group>[,<group>...]
  !! Suites are build inputs under capgen, so this is the list a run can name. failure is empty on success.
  subroutine ccpp_host_print_suites(unit, failure)
    integer, intent(in) :: unit
    character(len=*), intent(out) :: failure

    character(len=256), allocatable :: suites(:), parts(:)
    character(len=512) :: errmsg
    character(len=1024) :: line
    integer :: errflg, i, j

    failure = ''
    call ccpp_physics_suite_list(suites)
    write (unit, '(a,i0)') 'ccpp.n_suites=', size(suites)
    do i = 1, size(suites)
      call ccpp_physics_suite_part_list(trim(suites(i)), parts, errmsg, errflg)
      if (errflg /= 0) then
        failure = 'ccpp_physics_suite_part_list: '//trim(errmsg)
        return
      end if
      line = 'ccpp.suite='//trim(suites(i))//' groups='
      do j = 1, size(parts)
        if (j > 1) line = trim(line)//','
        line = trim(line)//trim(parts(j))
      end do
      write (unit, '(a)') trim(line)
    end do
  end subroutine ccpp_host_print_suites

  !> The factor that turns a mass ratio in `units` into kg/kg; negative when the units are not a mass ratio
  !! this host knows.
  pure function ccpp_host_mass_ratio_factor(units) result(factor)
    character(len=*), intent(in) :: units
    real(kind_phys) :: factor
    select case (trim(adjustl(units)))
    case ('kg/kg', 'kg kg-1')
      factor = 1.0_kind_phys
    case ('ug/kg', 'ug kg-1')
      factor = 1.0e-9_kind_phys
    case default
      factor = -1.0_kind_phys
    end select
  end function ccpp_host_mass_ratio_factor

  !> Start the suite on this process's block: n_columns columns of n_levels layers. The meteorology pointers
  !! of proto_ccpp_data must be associated. tracer_names and tracer_units describe the array ccpp_host_step
  !! will be given; a tracer CATChem has no species for is left alone. `report` says what was started.
  subroutine ccpp_host_init(suite_name, config_file, n_columns, n_levels, n_soil, columns_per_block, step_seconds, &
                            tracer_names, tracer_units, report, failure)
    character(len=*), intent(in) :: suite_name, config_file
    integer, intent(in) :: n_columns, n_levels, n_soil
    !> Columns per call of the run phase (the last block of a process may be shorter); 0 for one call.
    integer, intent(in) :: columns_per_block
    real(kind_phys), intent(in) :: step_seconds
    character(len=*), intent(in) :: tracer_names(:), tracer_units(:)
    character(len=*), intent(out) :: report, failure

    type(CATChem_Manifest) :: manifest
    type(ccpp_constituent_properties_t), allocatable :: host_constituents(:)
    type(ccpp_constituent_prop_ptr_t), pointer :: properties(:)
    character(len=512) :: errmsg
    character(len=NAME_LEN) :: species, units
    real(kind_phys) :: host_factor, constituent_factor
    integer(c_int) :: status
    integer :: errflg, rc, species_count, i, t, index, n_exchanged

    report = ''
    failure = ''
    if (started) then
      failure = 'ccpp_host_init: the suite '//trim(suite)//' is already started on this process'
      return
    end if
    if (columns_per_block < 0) then
      write (failure, '(a,i0,a)') 'ccpp_host_init: ', columns_per_block, ' columns per block is not zero or more'
      return
    end if
    block_size = columns_per_block
    suite = suite_name
    ncols = n_columns
    nlev = n_levels
    nlevi = n_levels + 1
    nlev_rad = n_levels
    nsoil = n_soil
    dtp = step_seconds
    n_tracers = size(tracer_names)

    ! The groups, in the suite's order. An unknown suite stops here, with the cap's message.
    call ccpp_physics_suite_part_list(trim(suite), groups, errmsg, errflg)
    if (errflg /= 0) then
      failure = 'ccpp_host_init: '//trim(errmsg)//' (esmApp --ccpp-suites lists the suites compiled in)'
      return
    end if

    ! CATChem's context: the species count comes from the manifest of the science config.
    call manifest%open(trim(config_file), rc)
    if (rc /= 0) then
      failure = 'ccpp_host_init: cannot read the manifest of '//trim(config_file)//': '//trim(manifest%last_error)
      return
    end if
    call manifest%species_count(species_count, rc)
    if (rc /= 0 .or. species_count <= 0) then
      failure = 'ccpp_host_init: '//trim(config_file)//' has no valid species manifest'
      return
    end if
    call ccpp_context_create(ncols, nlev, species_count, handle, status)
    if (status == CCPP_CTX_OK) call ccpp_context_bind_manifest(handle, trim(config_file), status)
    if (status == CCPP_CTX_OK) call ccpp_context_initialize_model(handle, ncols, nlev, status)
    if (status /= CCPP_CTX_OK) then
      write (failure, '(a,i0,a)') 'ccpp_host_init: CATChem context of '//trim(config_file)//' not initialized, status=', &
        status, ' (CATChem reports the cause on stdout or stderr)'
      return
    end if
    call manifest%close(rc)
    catchem_context_id = handle%id
    catchem_context_generation = handle%generation
    catchem_interval_id = 0_c_int64_t
    catchem_interval_token = 0_c_int64_t

    ! The schemes' register phases declare CATChem's species; the framework then allocates the array.
    call ccpp_register(ccpp_suite=trim(suite), errmsg=errmsg, errflg=errflg)
    if (errflg /= 0) then
      failure = 'ccpp_register: '//trim(errmsg)
      return
    end if
    allocate (host_constituents(0))
    call ccpp_register_constituents(host_constituents, errflg, errmsg)
    if (errflg /= 0) then
      failure = 'ccpp_register_constituents: '//trim(errmsg)
      return
    end if
    call ccpp_initialize_constituents(ncols, nlev, errflg, errmsg)
    if (errflg /= 0) then
      failure = 'ccpp_initialize_constituents: '//trim(errmsg)
      return
    end if
    call ccpp_init(ccpp_suite=trim(suite), errmsg=errmsg, errflg=errflg)
    if (errflg /= 0) then
      failure = 'ccpp_init: '//trim(errmsg)
      return
    end if
    call ccpp_physics_init(ccpp_suite=trim(suite), group_name='all', lb=1, ub=ncols, mythread=1, nthreads=1, &
                           nphys_threads=1, errflg=errflg, errmsg=errmsg)
    if (errflg /= 0) then
      failure = 'ccpp_physics_init: '//trim(errmsg)
      return
    end if

    ! Host tracer -> constituent slot, by the constituent's diagnostic name (the species name), and the unit
    ! factor between the two.
    properties => ccpp_model_const_properties()
    if (.not. associated(properties)) then
      failure = 'ccpp_host_init: the framework has no constituent properties after registration'
      return
    end if
    allocate (slot(n_tracers), to_constituent(n_tracers))
    slot = 0
    to_constituent = 1.0_kind_phys
    n_exchanged = 0
    do i = 1, size(properties)
      call properties(i)%diagnostic_name(species, errflg, errmsg)
      if (errflg == 0) call properties(i)%const_index(index, errflg, errmsg)
      if (errflg == 0) call properties(i)%units(units, errflg, errmsg)
      if (errflg /= 0) then
        failure = 'ccpp_host_init: constituent properties: '//trim(errmsg)
        return
      end if
      do t = 1, n_tracers
        if (lower(trim(tracer_names(t))) /= lower(trim(species))) cycle
        host_factor = ccpp_host_mass_ratio_factor(tracer_units(t))
        constituent_factor = ccpp_host_mass_ratio_factor(units)
        if (host_factor < 0.0_kind_phys .or. constituent_factor < 0.0_kind_phys) then
          failure = 'ccpp_host_init: tracer '//trim(tracer_names(t))//' in '//trim(tracer_units(t))//' and constituent '// &
                    trim(species)//' in '//trim(units)//': no conversion between these units'
          return
        end if
        slot(t) = index
        to_constituent(t) = host_factor / constituent_factor
        n_exchanged = n_exchanged + 1
        exit
      end do
    end do
    started = .true.
    write (report, '(a,i0,a,i0,a,i0,a,i0,a)') 'suite '//trim(suite)//' groups '//trim(joined(groups))//': ', species_count, &
      ' CATChem species, ', size(properties), ' constituents, ', n_exchanged, ' of ', n_tracers, ' host tracers exchanged'
  end subroutine ccpp_host_init

  !> One coupling interval starting at the given time: tracers(column, layer, tracer) in the host's units are
  !! read, the suite's groups run, and the tracers are overwritten with the result.
  subroutine ccpp_host_step(year, month, day, hour, minute, second, day_of_year, tracers, failure)
    integer, intent(in) :: year, month, day, hour, minute, second, day_of_year
    real(kind_phys), intent(inout) :: tracers(ncols, nlev, n_tracers)
    character(len=*), intent(out) :: failure

    real(kind_phys), pointer :: constituents(:, :, :)
    character(len=512) :: errmsg
    integer :: errflg, g, t, lb, ub

    failure = ''
    if (.not. started) then
      failure = 'ccpp_host_step: no suite is started on this process'
      return
    end if
    if (catchem_interval_id == huge(catchem_interval_id)) then
      failure = 'ccpp_host_step: interval identifier exhausted'
      return
    end if
    ! The interval's identity (the token is the core's interval id, so the two are equal) and its clock.
    catchem_interval_id = catchem_interval_id + 1_c_int64_t
    catchem_interval_token = catchem_interval_id
    catchem_process_subcycle = 1_c_int
    catchem_coupling_site = COUPLING_SITE
    catchem_year = year
    catchem_month = month
    catchem_day = day
    catchem_hour = hour
    catchem_minute = minute
    catchem_second = second
    catchem_day_of_year = day_of_year
    catchem_duration_seconds = dtp

    call ccpp_physics_timestep_init(ccpp_suite=trim(suite), group_name='all', lb=1, ub=ncols, mythread=1, nthreads=1, &
                                    nphys_threads=1, errflg=errflg, errmsg=errmsg)
    if (errflg /= 0) then
      failure = 'ccpp_physics_timestep_init: '//trim(errmsg)
      return
    end if

    constituents => ccpp_constituents_array()
    if (.not. associated(constituents)) then
      failure = 'ccpp_host_step: the framework has no constituent array'
      return
    end if
    if (size(constituents, 1) /= ncols .or. size(constituents, 2) /= nlev) then
      failure = 'ccpp_host_step: the host tracers and the constituent array differ in extent'
      return
    end if
    ! CATChem's conversion contract takes no negative amount: clip on the way in, as the fork's host does.
    do t = 1, n_tracers
      if (slot(t) == 0) cycle
      constituents(:, :, slot(t)) = max(0.0_kind_phys, tracers(:, :, t) * to_constituent(t))
    end do

    ! The run phase is the one phase a host may call on part of its columns (lb and ub are the generated cap's
    ! horizontal_loop_begin and horizontal_loop_end). Each group goes over every block before the next group
    ! starts, as the fork's host orders its chunked groups.
    do g = 1, size(groups)
      lb = 1
      do while (lb <= ncols)
        ub = ncols
        if (block_size > 0) ub = min(ncols, lb + block_size - 1)
        call ccpp_physics_run(ccpp_suite=trim(suite), group_name=trim(groups(g)), lb=lb, ub=ub, mythread=1, nthreads=1, &
                              nphys_threads=1, errflg=errflg, errmsg=errmsg)
        if (errflg /= 0) then
          write (failure, '(a,i0,a,i0,a)') 'ccpp_physics_run group '//trim(groups(g))//', columns ', lb, ' to ', ub, &
            ': '//trim(errmsg)
          return
        end if
        lb = ub + 1
      end do
    end do

    do t = 1, n_tracers
      if (slot(t) == 0) cycle
      if (.not. all(ieee_is_finite(constituents(:, :, slot(t))))) then
        write (failure, '(a,i0,a,i0)') 'ccpp_host_step: constituent slot ', slot(t), ' is not finite after interval ', &
          catchem_interval_id
        return
      end if
      if (maxval(constituents(:, :, slot(t))) > RANGE_WARNING) then
        write (error_unit, '(a,i0,a,es14.6,a,i0)') 'proto_ccpp_host: constituent slot ', slot(t), ' out of range: max=', &
          maxval(constituents(:, :, slot(t))), ' kg/kg after interval ', catchem_interval_id
      end if
      tracers(:, :, t) = constituents(:, :, slot(t)) / to_constituent(t)
    end do

    call ccpp_physics_timestep_final(ccpp_suite=trim(suite), group_name='all', lb=1, ub=ncols, mythread=1, nthreads=1, &
                                     nphys_threads=1, errflg=errflg, errmsg=errmsg)
    if (errflg /= 0) then
      failure = 'ccpp_physics_timestep_final: '//trim(errmsg)
      return
    end if
  end subroutine ccpp_host_step

  !> Add one field to the list the emission scheme and the dust scheme are given (standard name
  !! catchem_emission_field_list). `data` is the provider's storage as (column, level), level 1 the surface,
  !! columns in the order of the meteorology; it is not copied and must outlive the last step. `name` is the
  !! name the emission configuration looks for, extemis_<category>_<field>.
  subroutine ccpp_host_add_emission_field(name, data, failure)
    character(len=*), intent(in) :: name
    real(kind_phys), pointer, intent(in) :: data(:, :)
    character(len=*), intent(out) :: failure

    character(len=512) :: errmsg
    integer :: errflg

    failure = ''
    if (.not. started) then
      failure = 'ccpp_host_add_emission_field: no suite is started on this process'
      return
    end if
    if (associated(data)) then
      if (size(data, 1) /= ncols) then
        write (failure, '(a,i0,a,i0,a)') 'ccpp_host_add_emission_field: '//trim(name)//' has ', size(data, 1), &
          ' columns, the host has ', ncols, ' (a field covers the block of this process)'
        return
      end if
      if (size(data, 2) /= 1 .and. size(data, 2) /= nlev) then
        write (failure, '(a,i0,a,i0)') 'ccpp_host_add_emission_field: '//trim(name)//' has ', size(data, 2), &
          ' levels; expected 1 or ', nlev
        return
      end if
    end if
    call catchem_emis_list_add(catchem_emis_fields, name, data, errmsg, errflg)
    if (errflg /= 0) failure = 'ccpp_host_add_emission_field: '//trim(errmsg)
  end subroutine ccpp_host_add_emission_field

  !> Fields in the emission list.
  !> How many calls of the run phase each group of the suite gets per step on this process.
  integer function ccpp_host_block_count() result(n)
    n = 1
    if (block_size > 0 .and. ncols > 0) n = (ncols + block_size - 1) / block_size
  end function ccpp_host_block_count

  integer function ccpp_host_emission_field_count() result(n)
    n = catchem_emis_fields%nfields
  end function ccpp_host_emission_field_count

  !> Stop the suite: the schemes' final phases, the constituent array, CATChem's context, the framework.
  subroutine ccpp_host_final(failure)
    character(len=*), intent(out) :: failure

    character(len=512) :: errmsg
    integer(c_int) :: status
    integer :: errflg

    failure = ''
    if (.not. started) return
    started = .false.
    call ccpp_physics_final(ccpp_suite=trim(suite), group_name='all', lb=1, ub=ncols, mythread=1, nthreads=1, &
                            nphys_threads=1, errflg=errflg, errmsg=errmsg)
    if (errflg /= 0) then
      failure = 'ccpp_physics_final: '//trim(errmsg)
      return
    end if
    call ccpp_deallocate_dynamic_constituents()
    call ccpp_context_destroy(handle, status)
    if (status /= CCPP_CTX_OK) then
      write (failure, '(a,i0)') 'ccpp_host_final: CATChem context not destroyed, status=', status
      return
    end if
    catchem_context_id = 0_c_int
    catchem_context_generation = 0_c_int64_t
    call ccpp_final(ccpp_suite=trim(suite), errmsg=errmsg, errflg=errflg)
    if (errflg /= 0) failure = 'ccpp_final: '//trim(errmsg)
    deallocate (slot, to_constituent, groups)
    ! The list held pointers only: the fields are their provider's.
    if (allocated(catchem_emis_fields%fields)) deallocate (catchem_emis_fields%fields)
    catchem_emis_fields%nfields = 0
  end subroutine ccpp_host_final

  pure function joined(names) result(text)
    character(len=*), intent(in) :: names(:)
    character(len=:), allocatable :: text
    integer :: i
    text = ''
    do i = 1, size(names)
      if (i > 1) text = text//','
      text = text//trim(names(i))
    end do
  end function joined

  pure function lower(text) result(out)
    character(len=*), intent(in) :: text
    character(len=len(text)) :: out
    integer :: i, c
    out = text
    do i = 1, len(text)
      c = iachar(text(i:i))
      if (c >= iachar('A') .and. c <= iachar('Z')) out(i:i) = achar(c + 32)
    end do
  end function lower

end module proto_ccpp_host
