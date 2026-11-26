@echo off
setlocal
set "ROOT=C:\Users\User\Strata-Adrian-control\runs\stack5-20261126"
set "STRATA_B6_MMVQ_ROWS=1"
set "STRATA_Q80_ROWS1=1"
set "STRATA_GU_SWIGLU=1"
"C:\Program Files\CMake\bin\ctest.exe" --test-dir "%ROOT%\build" -C Release -R "^(mmvq_multi_parity|iq_multi_parity|native_grouped_parity|native_multi_parity)$" -V
exit /b %ERRORLEVEL%
