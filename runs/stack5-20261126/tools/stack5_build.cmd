@echo off
setlocal
set "JN=2"
set "ROOT=C:\Users\User\Strata-Adrian-control\runs\stack5-20261126"
set "SRC=%ROOT%\source"
set "BLD=%ROOT%\build"
set "GGML=C:\Users\User\Strata-Adrian\runs\iq3-campaign-020\build-v0142\_deps\strata_llamacpp-src"
mkdir "%ROOT%\scratch\tlogs" >nul 2>&1
mkdir "%ROOT%\out" >nul 2>&1
mkdir "%ROOT%\exe" >nul 2>&1
call "C:\Program Files (x86)\Microsoft Visual Studio\2022\BuildTools\VC\Auxiliary\Build\vcvars64.bat" || exit /b 1
echo START %DATE% %TIME%
cmake -S "%SRC%" -B "%BLD%" -G "NMake Makefiles" -DCMAKE_BUILD_TYPE=Release -DCMAKE_CUDA_ARCHITECTURES=89 -DSTRATA_ENABLE_CUDA=ON -DFETCHCONTENT_SOURCE_DIR_STRATA_LLAMACPP="%GGML%" -DCMAKE_C_COMPILER="C:\Program Files\LLVM\bin\clang-cl.exe" -DCMAKE_CXX_COMPILER="C:\Program Files\LLVM\bin\clang-cl.exe" "-DCMAKE_C_FLAGS=-mfma -mf16c -mavxvnni -ffp-contract=off" "-DCMAKE_CXX_FLAGS=/DWIN32 /D_WINDOWS /EHsc -mfma -mf16c -mavxvnni -ffp-contract=off"
if not "%ERRORLEVEL%"=="0" goto :failed
powershell -NoProfile -Command "$d=$env:BLD+'\CMakeFiles\strata_kernels_cpu.dir\'; foreach($f in 'flags.make','build.make') { $p=$d+$f; if(Test-Path -LiteralPath $p){ $s=[IO.File]::ReadAllText($p); $s=$s.Replace('/arch:AVX512','/arch:AVX512 -mavx512f -mavx512bw -mavx512vl -mavx512dq -mavx512vnni -mavx512vbmi'); $s=$s.Replace('/arch:AVX ', '/arch:AVX -mno-avx2 -mno-fma -mno-f16c -mno-avxvnni '); $s=[regex]::Replace($s,'(?m)/arch:AVX$','/arch:AVX -mno-avx2 -mno-fma -mno-f16c -mno-avxvnni'); [IO.File]::WriteAllText($p,$s); Write-Output ('FIXED '+$f+' len='+$s.Length) } else { Write-Output ('NOFILE '+$p) } }"
echo CFGDONE %DATE% %TIME%
cmake --build "%BLD%" --target strata -j %JN%
set "STRATA_RC=%ERRORLEVEL%"
echo RC_STRATA=%STRATA_RC% %DATE% %TIME%
if not "%STRATA_RC%"=="0" goto :failed
cmake --build "%BLD%" --target file_expert_source_test -j %JN%
echo RC_T1_file_expert=%ERRORLEVEL% %TIME%
cmake --build "%BLD%" --target expert_profile_save_test -j %JN%
echo RC_T2_profile_save=%ERRORLEVEL% %TIME%
cmake --build "%BLD%" --target expert_profile_version_test -j %JN%
echo RC_T3_profile_ver=%ERRORLEVEL% %TIME%
cmake --build "%BLD%" --target verify_parity -j %JN%
echo RC_T4_verify_parity=%ERRORLEVEL% %TIME%
cmake --build "%BLD%" --target shared_expert_parity -j %JN%
echo RC_T5_shared_parity=%ERRORLEVEL% %TIME%
cmake --build "%BLD%" --target native_multi_parity -j %JN%
echo RC_T6_native_multi=%ERRORLEVEL% %TIME%
cmake --build "%BLD%" --target resident_plan_parity -j %JN%
echo RC_T7_resident_plan=%ERRORLEVEL% %TIME%
"C:\Program Files\CMake\bin\ctest.exe" --test-dir "%BLD%" -C Release -R "^(file_expert_source_test|expert_profile_save_test|expert_profile_version_test|verify_parity|shared_expert_parity|native_multi_parity|resident_plan_parity)$" --output-on-failure > "%ROOT%\scratch\tlogs\ctest_stack5.txt" 2>&1
if errorlevel 1 goto :testfailed
type "%ROOT%\scratch\tlogs\ctest_stack5.txt"
echo RC_CTEST=0 %DATE% %TIME%
copy /y "%BLD%\strata.exe" "%ROOT%\exe\strata.exe" || exit /b 1
certutil -hashfile "%ROOT%\exe\strata.exe" SHA256
echo RC_0 %DATE% %TIME%> "%ROOT%\out\build_stack5.log.done"
exit /b 0
:testfailed
type "%ROOT%\scratch\tlogs\ctest_stack5.txt"
echo RC_CTEST=1
:failed
echo RC_1 %DATE% %TIME%> "%ROOT%\out\build_stack5.log.done"
exit /b 1

