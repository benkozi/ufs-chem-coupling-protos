!> The kinds CATChem's CCPP drivers take from the host's `machine` module (they `use machine, only: kind_phys`,
!! as every scheme of the UFS physics does). The value is the one capgen is given for kind_phys
!! (protos/ccpp/CMakeLists.txt), so a scheme's reals and the generated caps' agree.
module machine

  use, intrinsic :: iso_fortran_env, only: real64

  implicit none

  private

  integer, parameter, public :: kind_phys = real64  !< the physics real kind

end module machine
