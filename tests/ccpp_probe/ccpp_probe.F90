!> ccpp_probe: does a scheme behind capgen's caps read and write the host's memory in place?
!!
!!   ccpp_probe [shared|copy|unknown-suite]
!!
!! The host's surface array reaches the scheme as a pointer component of a host type, its flux array through
!! a list type the scheme defines; the scheme adds the flux to the surface array and records the addresses it
!! was given (emis_probe.F90). Two calls: every column, then columns 3 to 5.
!!   shared         (default) the host points both at its own arrays; passes when the values and addresses match
!!   copy           the failure case: the host points the scheme at a copy, and the probe has to say so
!!   unknown-suite  the failure case: a suite the build does not hold is refused by the generated cap
!! Prints "ccpp_probe: done" on success, "ccpp_probe: FAILED: <why>" and a non-zero status otherwise.
program ccpp_probe

  use, intrinsic :: iso_c_binding, only: c_intptr_t, c_loc
  use ccpp_kinds, only: kind_phys
  use emis_probe, only: seen_surface_address, seen_field_address
  use probe_host, only: ncols, nlev, state, emis_list
  use probe_ccpp_cap, only: ccpp_register, ccpp_init, ccpp_physics_init, ccpp_physics_timestep_init, &
    ccpp_physics_run, ccpp_physics_timestep_final, ccpp_physics_final, ccpp_final

  implicit none

  integer, parameter :: n = 6, first = 3, last = 5
  character(len=*), parameter :: group = 'emis'
  real(kind=kind_phys), allocatable, target :: surface(:), flux(:, :), copy(:)
  real(kind=kind_phys) :: expected(n)
  character(len=64) :: mode, suite
  character(len=512) :: errmsg
  integer :: errflg, i

  mode = 'shared'
  if (command_argument_count() >= 1) call get_command_argument(1, mode)
  suite = 'probe_suite'
  if (trim(mode) == 'unknown-suite') suite = 'nope'

  ncols = n
  nlev = 1
  allocate(surface(n), flux(n, 1), copy(n))
  surface = [(real(i, kind_phys), i = 1, n)]
  flux(:, 1) = [(10.0_kind_phys * real(i, kind_phys), i = 1, n)]
  copy = surface
  state%sfc => surface
  if (trim(mode) == 'copy') state%sfc => copy
  emis_list%nfields = 1
  allocate(emis_list%fields(1))
  emis_list%fields(1)%name = 'probe_flux'
  emis_list%fields(1)%data => flux

  call ccpp_register(trim(suite), errflg, errmsg)
  call check('ccpp_register')
  call ccpp_init(trim(suite), errflg, errmsg)
  call check('ccpp_init')
  call ccpp_physics_init(trim(suite), group, 1, n, 1, 1, 1, errflg, errmsg)
  call check('ccpp_physics_init')
  call ccpp_physics_timestep_init(trim(suite), group, 1, n, 1, 1, 1, errflg, errmsg)
  call check('ccpp_physics_timestep_init')

  ! Every column.
  expected = surface + flux(:, 1)
  call ccpp_physics_run(trim(suite), group, 1, n, 1, 1, 1, errflg, errmsg)
  call check('ccpp_physics_run, columns 1 to 6')
  if (any(surface /= expected)) call fail("the scheme did not write the host's array")
  if (seen_surface_address /= address(surface(1))) call fail("the scheme's array is not at the host's address")
  if (seen_field_address /= address(flux(1, 1))) call fail("the list's field is not at the host's address")

  ! A range: the cap hands the scheme a section of the same memory, and the other columns keep their values.
  expected(first:last) = surface(first:last) + flux(first:last, 1)
  call ccpp_physics_run(trim(suite), group, first, last, 1, 1, 1, errflg, errmsg)
  call check('ccpp_physics_run, columns 3 to 5')
  if (any(surface /= expected)) call fail('a call for columns 3 to 5 changed other columns or missed its own')
  if (seen_surface_address /= address(surface(first))) call fail("the section is not at the host's column 3")
  if (seen_field_address /= address(flux(1, 1))) call fail('the list moved between calls')

  call ccpp_physics_timestep_final(trim(suite), group, 1, n, 1, 1, 1, errflg, errmsg)
  call check('ccpp_physics_timestep_final')
  call ccpp_physics_final(trim(suite), group, 1, n, 1, 1, 1, errflg, errmsg)
  call check('ccpp_physics_final')
  call ccpp_final(trim(suite), errflg, errmsg)
  call check('ccpp_final')

  write(*, '(a,i0,a,i0,a,i0,a)') "ccpp_probe: the scheme read and wrote the host's memory in place (", n, &
    ' columns, then columns ', first, ' to ', last, '; pointer component and scheme-defined list type)'
  write(*, '(a)') 'ccpp_probe: done'

contains

  !> The address of a host array element, as the scheme records its own.
  function address(x) result(a)
    real(kind=kind_phys), target, intent(in) :: x
    integer(c_intptr_t) :: a
    a = transfer(c_loc(x), a)
  end function address

  subroutine check(what)
    character(len=*), intent(in) :: what
    if (errflg /= 0) call fail(what//': '//trim(errmsg))
  end subroutine check

  subroutine fail(why)
    character(len=*), intent(in) :: why
    write(*, '(a)') 'ccpp_probe: FAILED: '//why
    error stop 1
  end subroutine fail

end program ccpp_probe
