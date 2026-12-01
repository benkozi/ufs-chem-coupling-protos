! Initializes ESMF and prints the version of the library it runs against, as numbers and as ESMF's string;
! the test expects the numbers of the ESMF the build was configured with (tests/smoke/CMakeLists.txt).
! Return codes are checked with the ESMF_LogFoundError idiom used throughout the CATChem and CECE
! caps and apps; at program level a failure aborts through ESMF_Finalize(endflag=ESMF_END_ABORT).
program esmf_version
  use ESMF
  implicit none
  integer :: rc

  call ESMF_Initialize(logkindflag=ESMF_LOGKIND_NONE, rc=rc)
  if (ESMF_LogFoundError(rcToCheck=rc, msg=ESMF_LOGERR_PASSTHRU, &
                         line=__LINE__, file=__FILE__)) call ESMF_Finalize(endflag=ESMF_END_ABORT)

  print '(a,i0,a,i0,a,i0,a,a)', "esmf_version: major.minor.revision=", ESMF_VERSION_MAJOR, ".", &
    ESMF_VERSION_MINOR, ".", ESMF_VERSION_REVISION, " string=", ESMF_VERSION_STRING

  call ESMF_Finalize()
end program esmf_version
