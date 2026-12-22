!> The prototypes' CCPP host: what the host does with capgen's generated cap (module proto_ccpp_cap, built by
!! protos/ccpp/CMakeLists.txt from the suites of protos/ccpp/suites). Step 2 of issue #30 holds the build
!! only, so the one routine here lists what was built in; the lifecycle (register, init, the per-step calls,
!! finalize) is step 3's.
module proto_ccpp_host

  use proto_ccpp_cap, only: ccpp_physics_suite_list, ccpp_physics_suite_part_list

  implicit none

  private

  public :: ccpp_host_print_suites

contains

  !> Print the suites compiled into this executable and each one's groups, one line per suite:
  !!   ccpp.n_suites=<n>
  !!   ccpp.suite=<name> groups=<group>[,<group>...]
  !! Suites are build inputs under capgen, so this is the list a run can name. failure is empty on success.
  subroutine ccpp_host_print_suites(unit, failure)
    integer, intent(in) :: unit
    character(len=*), intent(out) :: failure

    character(len=256), allocatable :: suites(:), groups(:)
    character(len=512) :: errmsg
    character(len=1024) :: line
    integer :: errflg, i, j

    failure = ''
    call ccpp_physics_suite_list(suites)
    write (unit, '(a,i0)') 'ccpp.n_suites=', size(suites)
    do i = 1, size(suites)
      call ccpp_physics_suite_part_list(trim(suites(i)), groups, errmsg, errflg)
      if (errflg /= 0) then
        failure = 'ccpp_physics_suite_part_list: '//trim(errmsg)
        return
      end if
      line = 'ccpp.suite='//trim(suites(i))//' groups='
      do j = 1, size(groups)
        if (j > 1) line = trim(line)//','
        line = trim(line)//trim(groups(j))
      end do
      write (unit, '(a)') trim(line)
    end do
  end subroutine ccpp_host_print_suites

end module proto_ccpp_host
