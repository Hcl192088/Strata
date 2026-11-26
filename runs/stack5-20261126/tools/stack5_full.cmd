@echo off
setlocal
set "ROOT=C:\Users\User\Strata-Adrian-control\runs\stack5-20261126"
set "BLD=%ROOT%\build"
call "C:\Program Files (x86)\Microsoft Visual Studio\2022\BuildTools\VC\Auxiliary\Build\vcvars64.bat" || exit /b 1
cmake --build "%BLD%" --target strata -j 2
set "STRATA_RC=%ERRORLEVEL%"
echo RC_STRATA=%STRATA_RC%
if not "%STRATA_RC%"=="0" exit /b %STRATA_RC%
copy /y "%BLD%\strata.exe" "%ROOT%\exe\strata.exe" || exit /b 1
certutil -hashfile "%ROOT%\exe\strata.exe" SHA256
cmake --build "%BLD%" -j 2
set "BUILD_RC=%ERRORLEVEL%"
echo RC_BUILD=%BUILD_RC%
if not "%BUILD_RC%"=="0" exit /b %BUILD_RC%
"C:\Program Files\CMake\bin\ctest.exe" --test-dir "%BLD%" -C Release --output-on-failure
set "CTEST_RC=%ERRORLEVEL%"
echo RC_CTEST=%CTEST_RC%
exit /b %CTEST_RC%
