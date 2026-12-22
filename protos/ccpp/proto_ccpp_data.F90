!> The host's side of the CCPP interface: every variable CATChem's schemes take from the host, by the
!! standard names of proto_ccpp_data.meta (51 variables and the five dimensions). capgen reads the metadata,
!! and the generated caps `use` this module and pass these variables to the schemes; nothing here is
!! computed. The names follow the GFS physics (UFSATM's host) where it has one.
!!
!! Arrays are pointers: the host associates them once with the memory it already holds (MET's fields, DE-local
!! block flattened to columns), so a scheme reads the host's data in place. An array a rung does not have
!! stays null; the schemes declare those arguments optional. Level 1 is the layer next to the surface.
module proto_ccpp_data

  use, intrinsic :: iso_c_binding, only: c_int, c_int64_t
  use ccpp_kinds, only: kind_phys
  use catchem_emis_list, only: catchem_emis_list_t

  implicit none

  public

  !> \section arg_table_proto_ccpp_data  Argument Table
  !! \htmlinclude arg_table_proto_ccpp_data.html
  ! Dimensions.
  integer :: ncols = 0  !< columns of this PET (the DE-local block, flattened)
  integer :: nlev = 0  !< model layers
  integer :: nlevi = 0  !< layer interfaces (nlev + 1)
  integer :: nsoil = 0  !< soil layers
  integer :: nlev_rad = 0  !< layers of the radiation's fields (the cloud fraction); the model's here, as in the GFS without an extra top layer

  ! CATChem's context, the coupling interval and its clock (set by the host each step).
  integer(c_int) :: catchem_context_id = 0_c_int  !< handle of this PET's CATChem context
  integer(c_int64_t) :: catchem_context_generation = 0_c_int64_t  !< generation of the context handle
  integer(c_int64_t) :: catchem_interval_id = 0_c_int64_t  !< count of coupling intervals since initialization
  integer(c_int64_t) :: catchem_interval_token = 0_c_int64_t  !< token of the open coupling interval
  integer(c_int) :: catchem_process_subcycle = 0_c_int  !< subcycle of the process group in this interval
  character(len=64) :: catchem_coupling_site = ''  !< name of the place in the host's step that calls the group
  real(kind_phys) :: catchem_duration_seconds = 0.0_kind_phys  !< length of the coupling interval
  integer :: catchem_year = 0  !< year at the start of the interval
  integer :: catchem_month = 0  !< month at the start of the interval
  integer :: catchem_day = 0  !< day of the month at the start of the interval
  integer :: catchem_day_of_year = 0  !< day of the year at the start of the interval
  integer :: catchem_hour = 0  !< hour at the start of the interval
  integer :: catchem_minute = 0  !< minute at the start of the interval
  integer :: catchem_second = 0  !< second at the start of the interval
  real(kind_phys) :: dtp = 0.0_kind_phys  !< physics time step

  ! Meteorology and surface fields.
  real(kind_phys), pointer :: prsl(:, :) => null()  !< layer mean pressure
  real(kind_phys), pointer :: prsi(:, :) => null()  !< interface pressure
  real(kind_phys), pointer :: tgrs(:, :) => null()  !< layer mean temperature
  real(kind_phys), pointer :: sphum(:, :) => null()  !< specific humidity
  real(kind_phys), pointer :: phii(:, :) => null()  !< interface geopotential
  real(kind_phys), pointer :: cldf(:, :) => null()  !< cloud fraction
  real(kind_phys), pointer :: pfi_lsan(:, :) => null()  !< large-scale ice precipitation flux
  real(kind_phys), pointer :: pfl_lsan(:, :) => null()  !< large-scale liquid precipitation flux
  real(kind_phys), pointer :: pgr(:) => null()  !< surface pressure
  real(kind_phys), pointer :: hpbl(:) => null()  !< boundary layer height
  real(kind_phys), pointer :: rain_cpl(:) => null()  !< total precipitation accumulated for coupling
  real(kind_phys), pointer :: rainc_cpl(:) => null()  !< convective precipitation accumulated for coupling
  real(kind_phys), pointer :: xlat(:) => null()  !< latitude
  real(kind_phys), pointer :: xlon(:) => null()  !< longitude
  real(kind_phys), pointer :: xlat_d(:) => null()  !< latitude in degrees
  real(kind_phys), pointer :: xlon_d(:) => null()  !< longitude in degrees
  real(kind_phys), pointer :: landfrac(:) => null()  !< land fraction of the cell
  real(kind_phys), pointer :: lakefrac(:) => null()  !< lake fraction of the cell
  real(kind_phys), pointer :: oceanfrac(:) => null()  !< sea fraction of the cell
  real(kind_phys), pointer :: fice(:) => null()  !< ice fraction of the sea part
  real(kind_phys), pointer :: sncovr(:) => null()  !< snow cover
  real(kind_phys), pointer :: sncovr_lnd(:) => null()  !< snow cover over land
  real(kind_phys), pointer :: tsfc(:) => null()  !< skin temperature
  real(kind_phys), pointer :: ustar(:) => null()  !< friction velocity
  real(kind_phys), pointer :: zorl(:) => null()  !< roughness length
  real(kind_phys), pointer :: dswsfc(:) => null()  !< downwelling shortwave at the surface
  real(kind_phys), pointer :: ushfsfci(:) => null()  !< upward sensible heat flux
  real(kind_phys), pointer :: u10m(:) => null()  !< zonal wind at 10 m
  real(kind_phys), pointer :: v10m(:) => null()  !< meridional wind at 10 m
  real(kind_phys), pointer :: xlaixy(:) => null()  !< leaf area index
  real(kind_phys), pointer :: vfrac(:) => null()  !< green vegetation fraction
  real(kind_phys), pointer :: wet1(:) => null()  !< wetness of the top soil layer
  real(kind_phys), pointer :: smc(:, :) => null()  !< soil moisture
  integer, pointer :: vtype(:) => null()  !< vegetation class
  integer, pointer :: islmsk(:) => null()  !< sea (0), land (1) or sea ice (2), as the GFS physics' islmsk

  ! The emission fields another component provides (CECE's exports, hosted by MET): one list, each entry a
  ! name, a level count and a pointer to the provider's storage. Filled once at initialization; empty in a
  ! run without hosted imports.
  type(catchem_emis_list_t), target :: catchem_emis_fields  !< the host's emission fields, by name

end module proto_ccpp_data
