!> The probe's scheme (tests/ccpp_probe): it defines the list type the host fills, as CATChem will for the
!! emission fields (issue #30, step 6), reads the list's field through its pointer, adds it to the host's
!! surface array, and records the address of the first element of each as it received them. The host compares
!! those addresses with its own arrays': equal addresses are memory shared without a copy.
module emis_probe

  use, intrinsic :: iso_c_binding, only: c_intptr_t, c_loc
  use ccpp_kinds, only: kind_phys

  implicit none

  private

  public :: emis_probe_run, emis_field_t, emis_list_t, seen_surface_address, seen_field_address

  !> One field of the list: a name and a pointer the host associates with its own memory.
  type emis_field_t
    character(len=64) :: name = ''
    real(kind=kind_phys), pointer :: data(:, :) => null()
  end type emis_field_t

  !> \section arg_table_emis_list_t  Argument Table
  !! \htmlinclude arg_table_emis_list_t.html
  type emis_list_t
    integer :: nfields = 0
    type(emis_field_t), allocatable :: fields(:)
  end type emis_list_t

  integer(c_intptr_t), protected :: seen_surface_address = 0_c_intptr_t  !< address of sfc(1) in the last call
  integer(c_intptr_t), protected :: seen_field_address = 0_c_intptr_t  !< address of the list's first field, element (1, 1)

contains

  !> \section arg_table_emis_probe_run  Argument Table
  !! \htmlinclude arg_table_emis_probe_run.html
  subroutine emis_probe_run(ncol, lb, sfc, emis, errmsg, errflg)
    integer, intent(in) :: ncol  !< columns in this call
    integer, intent(in) :: lb  !< the host's index of this call's first column
    real(kind=kind_phys), target, intent(inout) :: sfc(:)  !< the host's surface array, this call's columns
    type(emis_list_t), target, intent(in) :: emis  !< the list, every column of the host
    character(len=512), intent(out) :: errmsg
    integer, intent(out) :: errflg

    integer :: i

    errmsg = ''
    errflg = 0
    if (emis%nfields < 1 .or. .not. allocated(emis%fields)) then
      errmsg = 'emis_probe_run: the list has no field'
      errflg = 1
      return
    end if
    if (.not. associated(emis%fields(1)%data)) then
      errmsg = 'emis_probe_run: field '//trim(emis%fields(1)%name)//' is not associated'
      errflg = 1
      return
    end if
    seen_surface_address = transfer(c_loc(sfc(1)), seen_surface_address)
    seen_field_address = transfer(c_loc(emis%fields(1)%data(1, 1)), seen_field_address)
    ! The list is not sliced by the cap, so the scheme offsets into it by the host's first column.
    do i = 1, ncol
      sfc(i) = sfc(i) + emis%fields(1)%data(lb + i - 1, 1)
    end do
  end subroutine emis_probe_run

end module emis_probe
