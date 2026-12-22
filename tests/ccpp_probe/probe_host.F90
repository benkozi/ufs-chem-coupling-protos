!> The probe's host data (tests/ccpp_probe): a derived type with a pointer component, as the GFS physics
!! types have, and a variable of the list type the scheme defines. capgen's caps `use` this module.
module probe_host

  use ccpp_kinds, only: kind_phys
  use emis_probe, only: emis_list_t

  implicit none

  public

  !> \section arg_table_probe_state_t  Argument Table
  !! \htmlinclude arg_table_probe_state_t.html
  type probe_state_t
    real(kind=kind_phys), pointer :: sfc(:) => null()
  end type probe_state_t

  !> \section arg_table_probe_host  Argument Table
  !! \htmlinclude arg_table_probe_host.html
  integer :: ncols = 0
  integer :: nlev = 0
  type(probe_state_t) :: state
  type(emis_list_t) :: emis_list

end module probe_host
