@echo off
rem ============================================================================
rem  Energy EMS - install as a Windows service (WinSW)
rem
rem  Usage:
rem    install-service.bat            interactive: asks for UAC if needed
rem    install-service.bat /quiet     no prompts, no waits; exit code = E-code
rem
rem  Exit codes (so a caller / upgrade script can react):
rem    0  success         E01 missing energy_ems.exe   E02 missing WinSW.exe
rem    E03 needs admin    E04 copy failed              E05 register failed
rem    E06 start failed / healthz not 200
rem
rem  All messages are ASCII on purpose: cmd.exe misparses UTF-8 batch files.
rem  Chinese documentation: README_DEPLOY.md section 9.
rem ============================================================================
setlocal EnableExtensions
cd /d "%~dp0"

set "QUIET="
if /i "%~1"=="/quiet" set "QUIET=1"

rem --- UAC self-elevation -----------------------------------------------------
rem Re-launch ourselves elevated instead of telling the user to right-click.
rem -Wait matters for /quiet: the caller needs OUR exit code, and without it
rem Start-Process returns immediately while the elevated copy still runs.
net session >nul 2>&1
if errorlevel 1 (
  echo [energy-ems] requesting administrator privileges ...
  if defined QUIET (
    rem -PassThru + exit $p.ExitCode is required. Start-Process -Wait returns
    rem PowerShell's OWN exit code, not the child's. Without this, a successful
    rem elevated install looks like a failure to the caller, and upgrade-service
    rem would roll back a perfectly good install.
    powershell -NoProfile -Command "$p = Start-Process -FilePath '%~f0' -ArgumentList '/quiet' -Verb RunAs -Wait -PassThru; if ($p) { exit $p.ExitCode } else { exit 1 }"
    exit /b %ERRORLEVEL%
  )
  powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
  exit /b 0
)

echo [energy-ems] installing Windows service ...
echo.

if not exist "energy_ems.exe" goto :no_exe
if not exist "WinSW.exe" goto :no_winsw

rem WinSW requires <exe name> to match <xml name>: energy-ems-service.exe/xml
copy /y "WinSW.exe" "energy-ems-service.exe" >nul
if errorlevel 1 goto :copy_fail

rem stop/uninstall failures are expected on a first install - keep them silent
"%~dp0energy-ems-service.exe" stop >nul 2>&1
"%~dp0energy-ems-service.exe" uninstall >nul 2>&1
"%~dp0energy-ems-service.exe" install
if errorlevel 1 goto :install_fail

if not defined QUIET echo [1/3] service registered.
"%~dp0energy-ems-service.exe" start
if errorlevel 1 goto :start_fail
if not defined QUIET echo [2/3] service started.

rem /quiet skips the wait: a caller that needs healthz should probe it itself.
if defined QUIET goto :probe_quiet

if not defined QUIET echo [3/3] probing http://127.0.0.1:8000/healthz ...
timeout /t 6 /nobreak >nul

:probe_quiet
set "CODE=0"
for /f "usebackq delims=" %%c in (`powershell -NoProfile -Command "try{(Invoke-WebRequest -UseBasicParsing 'http://127.0.0.1:8000/healthz' -TimeoutSec 8).StatusCode}catch{0}"`) do set "CODE=%%c"
if "%CODE%"=="200" goto :ok

if defined QUIET (
  echo [E06] /healthz did not return 200 ^(got: %CODE%^).
  goto :fail
)
echo.
echo [WARN] /healthz did not return 200 (got: %CODE%).
echo        Check logs\ems-*.log and make sure port 8000 is free.
echo        Service may still be starting; wait 30s and open http://127.0.0.1:8000/
goto :done

:ok
if defined QUIET (
  echo [OK] service installed and healthy.
  goto :done
)
echo.
echo [OK] Energy EMS is running as an auto-start Windows service.
echo      Dashboard: http://127.0.0.1:8000/
echo      Logs     : %~dp0logs\ems-*.log
echo      Remove   : run uninstall-service.bat as Administrator.
goto :done

:no_exe
echo [E01] energy_ems.exe not found in:
echo       %CD%
echo       Copy this folder's files next to energy_ems.exe, then run again.
goto :fail

:no_winsw
echo [E02] WinSW.exe not found.
echo       It ships inside the release package (scripts\windows\WinSW.exe).
echo       If it is missing, the package is incomplete - re-extract the zip
echo       instead of downloading from the internet on site.
echo       No WinSW at all? Use install-autostart-task.bat (autostart only,
echo       no crash recovery).
goto :fail

:copy_fail
echo [E04] Failed to copy WinSW.exe to energy-ems-service.exe.
echo       The file may be locked by a previous install. Stop the service first.
goto :fail

:install_fail
echo [E05] Service registration failed. Check that .NET Framework 4.6.1+ is present.
goto :fail

:start_fail
echo [E06] Service could not start.
if not defined QUIET (
  echo       Logs      : %~dp0logs\ems-*.log
  echo       Event log : powershell -NoProfile -Command "Get-WinEvent -ProviderName energy-ems -MaxEvents 20"
  echo       Not writable? Installing under C:\Program Files may block the
  echo       database. Set EMS_DATA_DIR to a writable local folder, e.g.
  echo       %%~dp0..\EnergyEMS, then restart the service.
)
goto :fail

:fail
endlocal & exit /b 1

:done
endlocal & exit /b 0
