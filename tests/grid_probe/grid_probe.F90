!> grid_probe: what each PET can read from the task-2 mosaic grid (the task-4 corner-ring spike).
!!
!!   grid_probe <mosaic file> <tile directory/> [<DEs along i> <DEs along j>]
!!
!! Creates the grid exactly as proto_driver does (regDecompPTile 1 x petCount/6 unless the two optional
!! arguments give the per-tile decomposition, CENTER and CORNER staggers)
!! and prints, per PET: the DE's tile (ESMF_GridGet localDE/tile), the exclusive and total bounds of the
!! centre and corner coordinate blocks (ESMF_GridGetCoord), the DE's tile-global index block from the
!! DistGrid (ESMF_DistGridGet minIndexPDe/maxIndexPDe/deToTileMap), a few coordinate values, and the
!! global cell-area check. The question it answers: does a DE own a closed (nx+1) x (ny+1) corner ring?
!!
!! The corner-halo experiment (CECE issue 163): a CORNER-stagger field with totalUWidth 1 holds the corner
!! coordinates and an index code, is haloed once (ESMF_FieldHaloStore/ESMF_FieldHalo, ESMF_refdoc 27.6.60,
!! 27.6.58), and each PET reports whether its (nx+1) x (ny+1) ring is closed, how many corners came from
!! neighbouring DEs and whether each of them carries the code of the corner it should be. It runs on the
!! mosaic grid (fatal on error; the ring is written to corner_ring_mosaic_pet<p>.txt), on ESMF's analytic
!! cubed sphere, and on a cubed sphere whose CORNER stagger was added without padding (staggerEdgeUWidth 0,
!! ESMF_refdoc 32.6.4): the layout in which no DE can close the ring of a tile's upper edge.
program grid_probe
  use ESMF
  implicit none

  type(ESMF_VM) :: vm
  type(ESMF_Grid) :: grid, cubed, cubed_nopad
  type(ESMF_DistGrid) :: distgrid
  type(ESMF_Field) :: area_field
  character(len=ESMF_MAXPATHLEN) :: mosaic, fix_dir
  integer :: rc, pet_count, local_pet, per_tile, t, tile_count, local_de_count, tile, de_count, dim_count, de
  integer :: reg_decomp(2, 6), decomp(2), ios
  character(len=32) :: arg
  integer, allocatable :: min_pde(:, :), max_pde(:, :), de_to_tile(:), local_de_to_de(:)
  real(ESMF_KIND_R8), pointer :: p2(:, :)
  real(ESMF_KIND_R8) :: area_sum(1), area_total
  character(len=512) :: line

  call ESMF_Initialize(defaultCalKind=ESMF_CALKIND_GREGORIAN, logkindflag=ESMF_LOGKIND_MULTI, vm=vm, rc=rc)
  if (rc /= ESMF_SUCCESS) error stop "grid_probe: ESMF_Initialize failed"
  call ESMF_VMGet(vm, petCount=pet_count, localPet=local_pet, rc=rc)
  call check(rc, "ESMF_VMGet")
  if (command_argument_count() < 2) call abort_with("usage: grid_probe <mosaic> <tile directory/>")
  call get_command_argument(1, mosaic)
  call get_command_argument(2, fix_dir)
  if (mod(pet_count, 6) /= 0) call abort_with("grid_probe: PET count must be a multiple of 6")
  per_tile = pet_count / 6
  decomp = (/1, per_tile/)
  if (command_argument_count() >= 4) then
    do t = 1, 2
      call get_command_argument(2 + t, arg)
      read (arg, *, iostat=ios) decomp(t)
      if (ios /= 0) call abort_with("grid_probe: the per-tile decomposition must be two integers")
    end do
    if (decomp(1) * decomp(2) /= per_tile) call abort_with("grid_probe: the per-tile decomposition must multiply to petCount/6")
  end if
  do t = 1, 6
    reg_decomp(:, t) = decomp
  end do
  write (line, '(a,i0,a,i0,a,i0)') "probe PET ", local_pet, ": regDecompPTile ", decomp(1), " x ", decomp(2)
  call say(line)

  grid = ESMF_GridCreateMosaic(filename=trim(mosaic), regDecompPTile=reg_decomp, tileFilePath=trim(fix_dir), &
                               staggerLocList=(/ESMF_STAGGERLOC_CENTER, ESMF_STAGGERLOC_CORNER/), name="probe", rc=rc)
  call check(rc, "ESMF_GridCreateMosaic")

  call ESMF_GridGet(grid, dimCount=dim_count, tileCount=tile_count, localDECount=local_de_count, distgrid=distgrid, rc=rc)
  call check(rc, "ESMF_GridGet (object-wide)")
  call ESMF_GridGet(grid, localDE=0, tile=tile, rc=rc)
  call check(rc, "ESMF_GridGet (localDE tile)")
  write (line, '(a,i0,a,i0,a,i0,a,i0,a,i0)') "probe PET ", local_pet, ": tileCount=", tile_count, " localDECount=", local_de_count, &
    " tile=", tile, " dimCount=", dim_count
  call say(line)

  call describe_stagger(grid, ESMF_STAGGERLOC_CENTER, "CENTER", local_pet)
  call describe_stagger(grid, ESMF_STAGGERLOC_CORNER, "CORNER", local_pet)

  ! DistGrid view: every DE's tile-global index block and tile
  call ESMF_DistGridGet(distgrid, deCount=de_count, rc=rc)
  call check(rc, "ESMF_DistGridGet deCount")
  allocate (min_pde(dim_count, de_count), max_pde(dim_count, de_count), de_to_tile(de_count), local_de_to_de(local_de_count))
  call ESMF_DistGridGet(distgrid, minIndexPDe=min_pde, maxIndexPDe=max_pde, deToTileMap=de_to_tile, &
                        localDeToDeMap=local_de_to_de, rc=rc)
  call check(rc, "ESMF_DistGridGet per DE")
  de = local_de_to_de(1)
  write (line, '(a,i0,a,i0,a,i0,a,i0,a,i0,a,i0,a,i0)') "probe PET ", local_pet, ": DistGrid de=", de, " tile=", de_to_tile(de + 1), &
    " minIndexPDe=", min_pde(1, de + 1), ",", min_pde(2, de + 1), " maxIndexPDe=", max_pde(1, de + 1), ",", max_pde(2, de + 1)
  call say(line)
  if (local_pet == 0) then
    do de = 0, de_count - 1
      write (line, '(a,i0,a,i0,a,i0,a,i0,a,i0,a,i0)') "probe all DEs: de=", de, " tile=", de_to_tile(de + 1), " block ", &
        min_pde(1, de + 1), "..", max_pde(1, de + 1), " x ", min_pde(2, de + 1), "..", max_pde(2, de + 1)
      call say(line)
    end do
  end if

  ! The area check of task 3 (square radians on the unit sphere)
  area_field = ESMF_FieldCreate(grid, typekind=ESMF_TYPEKIND_R8, staggerloc=ESMF_STAGGERLOC_CENTER, rc=rc)
  call check(rc, "ESMF_FieldCreate area")
  call ESMF_FieldRegridGetArea(area_field, rc=rc)
  call check(rc, "ESMF_FieldRegridGetArea")
  nullify (p2)
  call ESMF_FieldGet(area_field, farrayPtr=p2, rc=rc)
  call check(rc, "ESMF_FieldGet area")
  area_sum(1) = sum(p2)
  call ESMF_VMAllFullReduce(vm, area_sum, area_total, 1, ESMF_REDUCE_SUM, rc=rc)
  call check(rc, "ESMF_VMAllFullReduce")
  write (line, '(a,i0,a,f12.8)') "probe PET ", local_pet, ": global area / 4pi = ", area_total / (4.0d0 * acos(-1.0d0))
  call say(line)

  ! The corner-halo experiment
  call corner_halo(grid, vm, "mosaic", local_pet, dump=.true., fatal=.true.)
  cubed = ESMF_GridCreateCubedSphere(tileSize=8, regDecompPTile=reg_decomp, coordSys=ESMF_COORDSYS_SPH_DEG, &
                                     staggerLocList=(/ESMF_STAGGERLOC_CENTER, ESMF_STAGGERLOC_CORNER/), name="cubed", rc=rc)
  if (soft(rc, "cubed", "ESMF_GridCreateCubedSphere", local_pet)) &
    call corner_halo(cubed, vm, "cubed", local_pet, dump=.false., fatal=.false.)
  cubed_nopad = ESMF_GridCreateCubedSphere(tileSize=8, regDecompPTile=reg_decomp, coordSys=ESMF_COORDSYS_SPH_DEG, &
                                           staggerLocList=(/ESMF_STAGGERLOC_CENTER/), name="cubed_nopad", rc=rc)
  if (soft(rc, "cubed_nopad", "ESMF_GridCreateCubedSphere", local_pet)) then
    call ESMF_GridAddCoord(cubed_nopad, staggerloc=ESMF_STAGGERLOC_CORNER, staggerEdgeUWidth=(/0, 0/), rc=rc)
    if (soft(rc, "cubed_nopad", "ESMF_GridAddCoord staggerEdgeUWidth 0", local_pet)) &
      call corner_halo(cubed_nopad, vm, "cubed_nopad", local_pet, dump=.false., fatal=.false.)
  end if
  if (local_pet == 0) print '(a)', "grid_probe: done"
  call ESMF_Finalize(rc=rc)

contains

  subroutine describe_stagger(grid, stagger, label, local_pet)
    type(ESMF_Grid), intent(in) :: grid
    type(ESMF_StaggerLoc), intent(in) :: stagger
    character(len=*), intent(in) :: label
    integer, intent(in) :: local_pet
    real(ESMF_KIND_R8), pointer :: lon(:, :), lat(:, :)
    integer :: elb(2), eub(2), tlb(2), tub(2), clb(2), cub(2), nx, ny, rc
    character(len=512) :: line
    nullify (lon, lat)
    call ESMF_GridGetCoord(grid, coordDim=1, staggerloc=stagger, localDE=0, farrayPtr=lon, exclusiveLBound=elb, &
                           exclusiveUBound=eub, computationalLBound=clb, computationalUBound=cub, totalLBound=tlb, totalUBound=tub, rc=rc)
    call check(rc, "ESMF_GridGetCoord dim 1 "//label)
    call ESMF_GridGetCoord(grid, coordDim=2, staggerloc=stagger, localDE=0, farrayPtr=lat, rc=rc)
    call check(rc, "ESMF_GridGetCoord dim 2 "//label)
    nx = size(lon, 1); ny = size(lon, 2)
    write (line, '(a,i0,a,a,a,i0,a,i0,a,i0,a,i0,a,i0,a,i0,a,i0,a,i0,a,i0,a,i0,a,i0,a,i0,a,i0,a,i0)') &
      "probe PET ", local_pet, ": ", label, " pointer ", nx, "x", ny, " exclusive ", elb(1), "..", eub(1), " x ", elb(2), "..", eub(2), &
      " computational ", clb(1), "..", cub(1), " x ", clb(2), "..", cub(2), " total ", tlb(1), "..", tub(1), " x ", tlb(2), "..", tub(2)
    call say(line)
    write (line, '(a,i0,a,a,a,f10.4,a,f9.4,a,f10.4,a,f9.4,a,f10.4,a,f10.4)') "probe PET ", local_pet, ": ", label, &
      " first (", lon(lbound(lon, 1), lbound(lon, 2)), ",", lat(lbound(lat, 1), lbound(lat, 2)), ") last (", &
      lon(ubound(lon, 1), ubound(lon, 2)), ",", lat(ubound(lat, 1), ubound(lat, 2)), ") lon range ", minval(lon), "..", maxval(lon)
    call say(line)
  end subroutine describe_stagger

  !> The corner-halo experiment on one grid (see the file header). The third component of the field is an
  !> index code, tile * 1e6 + j * 1e3 + i with tile-global i and j, so a halo element says where it came from.
  subroutine corner_halo(grid, vm, label, local_pet, dump, fatal)
    type(ESMF_Grid), intent(in) :: grid
    type(ESMF_VM), intent(in) :: vm
    character(len=*), intent(in) :: label
    integer, intent(in) :: local_pet
    logical, intent(in) :: dump, fatal
    real(ESMF_KIND_R8), parameter :: sentinel = huge(1.0_ESMF_KIND_R8)
    type(ESMF_Field) :: field
    type(ESMF_RouteHandle) :: handle
    type(ESMF_DistGrid) :: distgrid
    real(ESMF_KIND_R8), pointer :: clon(:, :), klon(:, :), klat(:, :), p(:, :, :)
    integer, allocatable :: min_pde(:, :), local_de_to_de(:)
    integer :: elb(3), eub(3), tlb(3), tub(3), nx, ny, kx, ky, a, b, i, j, tile, de, de_count, i0, j0, rc, unit
    integer :: owned, from_halo, beyond_filled, beyond_total
    integer(ESMF_KIND_I4) :: local_open(1), local_wrong(1), all_open, all_wrong
    real(ESMF_KIND_R8) :: beyond_sample
    character(len=512) :: line
    character(len=64) :: name

    local_open = 0; local_wrong = 0; owned = 0; from_halo = 0; beyond_filled = 0; beyond_total = 0; beyond_sample = 0.0d0
    nullify (clon, klon, klat, p)
    call ESMF_GridGet(grid, distgrid=distgrid, rc=rc)
    if (.not. step(rc, label, local_pet, fatal, "ESMF_GridGet distgrid")) return
    call ESMF_GridGet(grid, localDE=0, tile=tile, rc=rc)
    if (.not. step(rc, label, local_pet, fatal, "ESMF_GridGet tile")) return
    call ESMF_DistGridGet(distgrid, deCount=de_count, rc=rc)
    if (.not. step(rc, label, local_pet, fatal, "ESMF_DistGridGet deCount")) return
    allocate (min_pde(2, de_count), local_de_to_de(1))
    call ESMF_DistGridGet(distgrid, minIndexPDe=min_pde, localDeToDeMap=local_de_to_de, rc=rc)
    if (.not. step(rc, label, local_pet, fatal, "ESMF_DistGridGet minIndexPDe")) return
    de = local_de_to_de(1)
    i0 = min_pde(1, de + 1); j0 = min_pde(2, de + 1)
    call ESMF_GridGetCoord(grid, coordDim=1, staggerloc=ESMF_STAGGERLOC_CENTER, localDE=0, farrayPtr=clon, rc=rc)
    if (.not. step(rc, label, local_pet, fatal, "ESMF_GridGetCoord centre")) return
    nx = size(clon, 1); ny = size(clon, 2)
    call ESMF_GridGetCoord(grid, coordDim=1, staggerloc=ESMF_STAGGERLOC_CORNER, localDE=0, farrayPtr=klon, rc=rc)
    if (.not. step(rc, label, local_pet, fatal, "ESMF_GridGetCoord corner lon")) return
    call ESMF_GridGetCoord(grid, coordDim=2, staggerloc=ESMF_STAGGERLOC_CORNER, localDE=0, farrayPtr=klat, rc=rc)
    if (.not. step(rc, label, local_pet, fatal, "ESMF_GridGetCoord corner lat")) return
    kx = size(klon, 1); ky = size(klon, 2)

    field = ESMF_FieldCreate(grid, typekind=ESMF_TYPEKIND_R8, staggerloc=ESMF_STAGGERLOC_CORNER, ungriddedLBound=(/1/), &
                             ungriddedUBound=(/3/), totalUWidth=(/1, 1/), name="corner_halo_"//label, rc=rc)
    if (.not. step(rc, label, local_pet, fatal, "ESMF_FieldCreate CORNER totalUWidth 1")) return
    call ESMF_FieldGet(field, localDe=0, farrayPtr=p, exclusiveLBound=elb, exclusiveUBound=eub, totalLBound=tlb, totalUBound=tub, rc=rc)
    if (.not. step(rc, label, local_pet, fatal, "ESMF_FieldGet")) return
    write (line, '(*(g0))') "probe PET ", local_pet, ": halo ", label, &
      " cells ", nx, "x", ny, " grid corners ", kx, "x", ky, " field exclusive ", elb(1), "..", eub(1), " x ", elb(2), "..", eub(2), &
      " total ", tlb(1), "..", tub(1), " x ", tlb(2), "..", tub(2), " origin ", i0, ",", j0
    call say(line)
    if (eub(1) - elb(1) + 1 /= kx .or. eub(2) - elb(2) + 1 /= ky) then
      if (.not. step(ESMF_FAILURE, label, local_pet, fatal, "the field's exclusive region and the grid's corner arrays disagree")) return
    end if
    p = sentinel
    do b = 0, ky - 1
      do a = 0, kx - 1
        p(elb(1) + a, elb(2) + b, 1) = klon(lbound(klon, 1) + a, lbound(klon, 2) + b)
        p(elb(1) + a, elb(2) + b, 2) = klat(lbound(klat, 1) + a, lbound(klat, 2) + b)
        p(elb(1) + a, elb(2) + b, 3) = code(tile, i0 + a, j0 + b)
      end do
    end do
    call ESMF_FieldHaloStore(field, routehandle=handle, rc=rc)
    if (.not. step(rc, label, local_pet, fatal, "ESMF_FieldHaloStore")) return
    call ESMF_FieldHalo(field, routehandle=handle, rc=rc)
    if (.not. step(rc, label, local_pet, fatal, "ESMF_FieldHalo")) return
    call ESMF_FieldHaloRelease(routehandle=handle, rc=rc)
    if (.not. step(rc, label, local_pet, fatal, "ESMF_FieldHaloRelease")) return

    ! The ring this DE needs: offsets 0..nx, 0..ny from the exclusive lower bound.
    do b = 0, ny
      do a = 0, nx
        i = elb(1) + a; j = elb(2) + b
        if (i > tub(1) .or. j > tub(2)) then
          local_open(1) = local_open(1) + 1
        else if (any(p(i, j, :) == sentinel)) then
          local_open(1) = local_open(1) + 1
        else
          if (a < kx .and. b < ky) then
            owned = owned + 1
          else
            from_halo = from_halo + 1
          end if
          if (p(i, j, 3) /= code(tile, i0 + a, j0 + b)) local_wrong(1) = local_wrong(1) + 1
        end if
      end do
    end do
    ! What the halo did outside the ring (the extra element of a DE on a tile's upper edge).
    do j = tlb(2), tub(2)
      do i = tlb(1), tub(1)
        if (i - elb(1) <= nx .and. j - elb(2) <= ny) cycle
        beyond_total = beyond_total + 1
        if (p(i, j, 3) /= sentinel) then
          beyond_filled = beyond_filled + 1
          beyond_sample = p(i, j, 3)
        end if
      end do
    end do
    write (line, '(*(g0))') "probe PET ", local_pet, ": halo ", label, " tile ", tile, &
      " ring ", nx + 1, "x", ny + 1, ": owned ", owned, " from neighbours ", from_halo, " open ", local_open(1), " wrong code ", &
      local_wrong(1), "; outside the ring ", beyond_filled, " of ", beyond_total, " filled, sample code ", beyond_sample
    call say(line)
    call ESMF_VMAllFullReduce(vm, local_open, all_open, 1, ESMF_REDUCE_SUM, rc=rc)
    if (.not. step(rc, label, local_pet, fatal, "ESMF_VMAllFullReduce open")) return
    call ESMF_VMAllFullReduce(vm, local_wrong, all_wrong, 1, ESMF_REDUCE_SUM, rc=rc)
    if (.not. step(rc, label, local_pet, fatal, "ESMF_VMAllFullReduce wrong")) return
    if (local_pet == 0) then
      write (line, '(a,a,a,i0,a,i0)') "grid_probe: corner halo ", label, ": all PETs open=", all_open, " wrong=", all_wrong
      call say(line)
    end if
    if (dump .and. local_open(1) == 0) then
      write (name, '(a,a,a,i0,a)') "corner_ring_", label, "_pet", local_pet, ".txt"
      open (newunit=unit, file=trim(name), status="replace", action="write")
      write (unit, '(5(i0,1x))') tile, i0, j0, nx, ny
      do b = 0, ny
        do a = 0, nx
          write (unit, '(i0,1x,i0,2(1x,es24.16))') i0 + a, j0 + b, p(elb(1) + a, elb(2) + b, 1), p(elb(1) + a, elb(2) + b, 2)
        end do
      end do
      close (unit)
    end if
    call ESMF_FieldDestroy(field, rc=rc)
    if (.not. step(rc, label, local_pet, fatal, "ESMF_FieldDestroy")) return

  end subroutine corner_halo

  pure real(ESMF_KIND_R8) function code(tile, i, j)
    integer, intent(in) :: tile, i, j
    code = 1.0d6 * tile + 1.0d3 * j + i
  end function code

  !> A step of the corner-halo experiment: ends the probe when fatal, otherwise reports and returns .false.
  logical function step(code_in, label, local_pet, fatal, what)
    integer, intent(in) :: code_in, local_pet
    character(len=*), intent(in) :: label, what
    logical, intent(in) :: fatal
    if (fatal) then
      call check(code_in, "corner halo "//label//": "//what)
      step = .true.
    else
      step = soft(code_in, label, what, local_pet)
    end if
  end function step

  !> A step of an experiment that may fail without ending the probe: .false. and one line when it did.
  logical function soft(code_in, label, what, local_pet)
    integer, intent(in) :: code_in, local_pet
    character(len=*), intent(in) :: label, what
    character(len=512) :: line
    soft = code_in == ESMF_SUCCESS
    if (soft) return
    write (line, '(a,i0,a,a,a,a,a,i0)') "probe PET ", local_pet, ": halo ", label, ": ", what, " FAILED rc=", code_in
    call say(line)
  end function soft

  subroutine say(text)
    character(len=*), intent(in) :: text
    print '(a)', trim(text)
    flush (6)
    call ESMF_LogWrite(trim(text), ESMF_LOGMSG_INFO)
  end subroutine say

  subroutine check(code, what)
    integer, intent(in) :: code
    character(len=*), intent(in) :: what
    if (code == ESMF_SUCCESS) return
    if (ESMF_LogFoundError(rcToCheck=code, msg="grid_probe: "//what//" failed", line=__LINE__, file=__FILE__)) &
      call abort_with("grid_probe: "//what//" failed (see PET*.ESMF_LogFile)")
  end subroutine check

  subroutine abort_with(msg)
    character(len=*), intent(in) :: msg
    integer :: ignore
    print '(a)', msg
    flush (6)
    call ESMF_LogWrite(msg, ESMF_LOGMSG_ERROR, rc=ignore)
    call ESMF_Finalize(endflag=ESMF_END_ABORT, rc=ignore)
    error stop 1
  end subroutine abort_with

end program grid_probe
