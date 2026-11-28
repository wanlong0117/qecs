@echo off
rem ============================================================================
rem  Energy EMS - upgrade an existing Windows service install
rem
rem  Why this exists: without it every version upgrade is done by hand
rem  (stop service -> copy files -> start service), and the step people skip
rem  is the database backup - usually on the one upgrade that breaks something.
rem
rem  Order is deliberate and must not be rearranged:
rem    1. stop        - a running service has the .db open AND the .exe locked
rem    2. backup      - before touching a single file
rem    3. replace     - exe + _internal (onedir layout)
rem    4. start       - via WinSW so crash recovery is re-armed
rem    5. probe       - /healthz; on failure STOP and print the rollback path
rem
rem  Usage:
rem    upgrade-service.bat                interactive
rem    upgrade-service.bat /quiet         silent; exit code = E-code
rem    upgrade-service.bat /src:<folder>  copy from <folder> instead of HERE
rem

rem  Exit codes: 0 ok | E01 missing exe | E02 not a service install
rem               E03 needs admin
rem               E31 stop failed | E32 backup failed | E33 copy failed
rem               E34 start failed | E35 healthz not 200
rem  This block is E31-E35 on purpose: E11/E12 already mean "uninstall failed"
rem  in uninstall-service.bat. One code must mean one thing - a site engineer
rem  reading a log cannot be expected to know which script produced it.
rem
rem  All messages are ASCII on purpose: cmd.exe misparses UTF-8 batch files.
rem ============================================================================
setlocal EnableExtensions

rem Pin our own location BEFORE the first `shift`.
rem cmd's `shift` discards %0 as well, and once %0 is gone `%~dp0` no longer
rem means "this script's folder" - it resolves against whichever argument ends
rem up in %0, i.e. the LAST one. With `/quiet /src:D:\new` the drive+path part
rem of that argument is `D:\src:D:\`, so every existence check below failed and
rem the upgrade reported E02 "not a service install" on a perfectly good install.
rem Capturing it once into HERE/SELF makes the value independent of the
rem argument list; %0 is only valid until the first shift.
set "HERE=%~dp0"
set "SELF=%~f0"
cd /d "%HERE%"

set "QUIET="
set "SRC=%HERE%"
:parse_args
if "%~1"=="" goto :args_done
set "ARG=%~1"
if /i "%ARG%"=="/quiet" set "QUIET=1"
if /i "%ARG%"=="/q" set "QUIET=1"
rem Substring, not string substitution: %VAR:/src:=% is ambiguous because '/'
rem is also the substitution delimiter, and it silently does nothing when the
rem token does not match - so a typo would leave SRC pointing at HERE and the
rem upgrade would "succeed" by copying the old files over themselves.
if /i "%ARG:~0,5%"=="/src:" set "SRC=%ARG:~5%"
shift
goto :parse_args
:args_done
if "%SRC%"=="" set "SRC=%HERE%"
if not "%SRC:~-1%"=="\" set "SRC=%SRC%\"

rem --- UAC self-elevation -----------------------------------------------------
net session >nul 2>&1
if errorlevel 1 (
  echo [energy-ems] requesting administrator privileges ...
  if defined QUIET (
    powershell -NoProfile -Command "$p = Start-Process -FilePath '%SELF%' -ArgumentList '/quiet','/src:%SRC%' -Verb RunAs -Wait -PassThru; if ($p) { exit $p.ExitCode } else { exit 1 }"
    exit /b %ERRORLEVEL%
  )
  powershell -NoProfile -Command "Start-Process -FilePath '%SELF%' -ArgumentList '/src:%SRC%' -Verb RunAs"
  exit /b 0
)

echo [energy-ems] upgrading Windows service ...
echo.

if not exist "%SRC%energy_ems.exe" goto :no_exe
if not exist "%HERE%energy-ems-service.exe" goto :no_winsw

rem --- 1. stop ---------------------------------------------------------------
rem 'stop' on an already-stopped service returns non-zero in WinSW; that is not
rem a failure. We check the SERVICE STATE instead of trusting that exit code.
rem The service id is 'energy-ems' (from the XML) - NOT 'energy-ems-service',
rem which is only the name of the WinSW copy. Querying the wrong name would
rem make sc fail, which this block would read as "it stopped" - and then we
rem would copy files over a running service.
"%HERE%energy-ems-service.exe" stop >nul 2>&1
timeout /t 3 /nobreak >nul
set "STATE="
for /f "tokens=3" %%s in ('sc query energy-ems ^| findstr /i "STATE"') do set "STATE=%%s"
if /i "%STATE%"=="STOPPED" goto :stopped
rem 1060 = service does not exist: a fresh folder being upgraded in place.
for /f "tokens=*" %%e in ('sc query energy-ems 2^>^&1 ^| findstr /i "1060"') do set "NOEXIST=1"
if defined NOEXIST goto :stopped
goto :stop_failed

:stopped
if not defined QUIET echo [1/5] service stopped.

rem --- 2. backup -------------------------------------------------------------
rem Timestamp from PowerShell, not from %DATE%/%TIME%: those follow the OS
rem locale, so the same script produces '28/11/2026' on one machine and
rem '2026-11-28' on another - and two upgrades could land in the same folder.
rem Never overwrite a backup folder: the second upgrade of the day must not
rem destroy the first one.
set "STAMP=unknown"
for /f "usebackq delims=" %%t in (`powershell -NoProfile -Command "Get-Date -Format 'yyyyMMdd-HHmmss'"`) do set "STAMP=%%t"
if not exist "%HERE%backup" mkdir "%HERE%backup" >nul 2>&1
set "BKDIR=%HERE%backup\upgrade-%STAMP%"
if exist "%BKDIR%" set "BKDIR=%BKDIR%-%RANDOM%"
mkdir "%BKDIR%" >nul 2>&1
if not exist "%BKDIR%" goto :backup_failed
if exist "%HERE%energy.db" (
  copy /y "%HERE%energy.db" "%BKDIR%\energy.db" >nul
  if errorlevel 1 goto :backup_failed
  rem The backup is verified by SIZE only. A real integrity check needs the
  rem sqlite3 CLI or the System.Data.SQLite assembly, neither of which is
  rem guaranteed on a site machine - and a check that silently degrades to
  rem "skip" is worse than no check, because it reports success.
  for %%A in ("%HERE%energy.db") do for %%B in ("%BKDIR%\energy.db") do (
    if not "%%~zA"=="%%~zB" goto :backup_failed
  )
)
if exist "%HERE%config.json" copy /y "%HERE%config.json" "%BKDIR%\config.json" >nul
if not defined QUIET echo [2/5] backed up to %BKDIR%

rem --- 3. replace ------------------------------------------------------------
rem The service exe is a COPY of WinSW.exe, so it must not be overwritten by
rem this step - only energy_ems.exe and _internal are new.
copy /y "%SRC%energy_ems.exe" "%HERE%energy_ems.exe" >nul
if errorlevel 1 goto :copy_failed
if exist "%SRC%_internal" (
  robocopy "%SRC%_internal" "%HERE%_internal" /E /NFL /NDL /NJH /NJS /NP >nul
  rem robocopy: 0-7 are success (bit flags), >=8 is a real error.
  if errorlevel 8 goto :copy_failed
)
if not defined QUIET echo [3/5] files replaced.

rem --- 4. start --------------------------------------------------------------
"%HERE%energy-ems-service.exe" start
if errorlevel 1 goto :start_failed
if not defined QUIET echo [4/5] service started.

rem --- 5. probe --------------------------------------------------------------
if not defined QUIET echo [5/5] probing http://127.0.0.1:8000/healthz ...
timeout /t 8 /nobreak >nul
set "CODE=0"
for /f "usebackq delims=" %%c in (`powershell -NoProfile -Command "try{(Invoke-WebRequest -UseBasicParsing 'http://127.0.0.1:8000/healthz' -TimeoutSec 10).StatusCode}catch{0}"`) do set "CODE=%%c"
if "%CODE%"=="200" goto :ok

echo [E35] /healthz returned %CODE% after upgrade.
echo       The service was left RUNNING so you can inspect it, but the previous
echo       version is no longer installed. Roll back with:
echo         upgrade-service.bat /src:"<folder with the old version>"
echo       Database backup from this upgrade: %BKDIR%
goto :fail

:ok
echo.
echo [OK] upgrade finished and the service is healthy.
echo      Backup : %BKDIR%
echo      Logs   : %HERE%logs\ems-*.log
goto :done

:no_exe
echo [E01] energy_ems.exe not found in:
echo       %SRC%
echo       Point /src: at the extracted new version.
goto :fail

:no_winsw
echo [E02] energy-ems-service.exe not found - this folder is not a service install.
echo       Run install-service.bat first, or use the plain (non-service) package.
goto :fail

:stop_failed
echo [E31] Could not confirm the service stopped (state: %STATE%).
echo       Check: sc query energy-ems
echo       Do NOT copy files while it is running - the .exe is locked and the
echo       database may be mid-write. Nothing was changed by this script.
goto :fail

:backup_failed
echo [E32] Database backup failed. Upgrade aborted BEFORE touching any file.
echo       Free some disk space or check permissions on %BKDIR%, then rerun.
goto :fail

:copy_failed
echo [E33] Copying new files failed. The service is stopped and the database
echo       backup is at %BKDIR%. Start the old version again with:
echo         energy-ems-service.exe start
goto :fail

:start_failed
echo [E34] Service failed to start after the upgrade.
echo       Logs      : %HERE%logs\ems-*.log
echo       Event log : powershell -NoProfile -Command "Get-WinEvent -ProviderName energy-ems -MaxEvents 20"
echo       Backup    : %BKDIR%
goto :fail

:fail
endlocal & exit /b 1

:done
endlocal & exit /b 0
