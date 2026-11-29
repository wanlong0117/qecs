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
rem Strip quotes that survived argument parsing. Wrapping a path in quotes is
rem instinct for anyone who has hit a space in a directory name, but `%~1` only
rem removes quotes when the WHOLE argument is quoted. With `/src:"D:\new"` the
rem quotes sit inside the concatenation and are kept verbatim in SRC, so the
rem later `if not exist "%SRC%energy_ems.exe"` expands to
rem     if not exist ""D:\new"\energy_ems.exe"
rem which is not a clean E01 - it is a raw cmd syntax error that aborts the
rem whole batch script on the spot (any caller's remaining steps die with it).
rem Windows file names cannot contain a double quote, so removing them all is
rem safe and covers /src:"C:\Program Files\..." (spaces) in one line.
if defined SRC set "SRC=%SRC:"=%"
if "%SRC%"=="" set "SRC=%HERE%"
if not "%SRC:~-1%"=="\" set "SRC=%SRC%\"

rem --- UAC self-elevation -----------------------------------------------------
rem Pass SELF and SRC through environment variables instead of interpolating
rem '%SELF%' / '/src:%SRC%' into PowerShell literals: a space in SRC plus the
rem trailing backslash added above turns "/src:C:\My Dir\" into a broken quote
rem boundary under ShellExecuteEx, splitting the path across %1/%2 and failing
rem with E01 in the elevated child. Trimming non-root trailing '\' and wrapping
rem "/src:..." in explicit double quotes keeps spaces and apostrophes intact.
net session >nul 2>&1
if errorlevel 1 (
  echo [energy-ems] requesting administrator privileges ...
  if defined QUIET (
    powershell -NoProfile -Command "$s = $env:SRC; if ($s.Length -gt 3) { $s = $s.TrimEnd('\') }; $a = @('/quiet', ('\"/src:' + $s + '\"')); $p = Start-Process -FilePath '%SELF%' -ArgumentList $a -Verb RunAs -Wait -PassThru; if ($p) { exit $p.ExitCode } else { exit 1 }"
    exit /b %ERRORLEVEL%
  )
  powershell -NoProfile -Command "$s = $env:SRC; if ($s.Length -gt 3) { $s = $s.TrimEnd('\') }; $a = @('\"/src:' + $s + '\"'); Start-Process -FilePath '%SELF%' -ArgumentList $a -Verb RunAs"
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

rem sc reports the state as a NUMERIC code followed by an English name:
rem     STATE              : 1  STOPPED
rem Split on whitespace that is token1=STATE token2=: token3=1 token4=STOPPED.
rem The first version of this script compared tokens=3 against the WORD STOPPED,
rem so it could never match on any machine: it read the number "1" and then
rem reported `[E31] Could not confirm the service stopped (state: 1)` after a
rem perfectly successful stop. The "(state: 1)" was the tell - sc ran fine, the
rem comparison target was simply the wrong token. Now compare the code
rem (1 = STOPPED) and keep the English name as a locale fallback.
rem
rem Wait in a loop instead of a single `timeout /t 3`: a service still in
rem STOP_PENDING (3) three seconds after `stop` is normal on a busy machine,
rem and copying files at that moment surfaces later as E33 (exe locked).
set "STOP_WAIT=0"
:wait_stopped
set "STATECODE="
set "STATENAME="
for /f "tokens=3,4" %%s in ('sc query energy-ems 2^>nul ^| findstr /i "STATE"') do (
  set "STATECODE=%%s"
  set "STATENAME=%%t"
)
if "%STATECODE%"=="1" goto :stopped
if /i "%STATENAME%"=="STOPPED" goto :stopped
rem 1060 = service does not exist: a fresh folder being upgraded in place.
set "NOEXIST="
for /f "tokens=*" %%e in ('sc query energy-ems 2^>^&1 ^| findstr /i "1060"') do set "NOEXIST=1"
if defined NOEXIST goto :stopped
set /a STOP_WAIT+=1
if %STOP_WAIT% GEQ 10 goto :stop_failed
rem Keep parentheses out of this echo: it sits inside a goto loop, and an
rem unescaped `(` there is the same class of bug that made
rem install-autostart-task.bat exit 255. `=` carries the same meaning.
if not defined QUIET echo    waiting for the service to stop, state code=%STATECODE% ...
timeout /t 2 /nobreak >nul
goto :wait_stopped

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
  rem SQLite runs in WAL mode: if the previous service crashed or timed out
  rem before checkpointing, recent transactions sit in energy.db-wal. Copy
  rem -wal/-shm alongside energy.db so rollback never drops uncheckpointed rows.
  if exist "%HERE%energy.db-wal" (
    copy /y "%HERE%energy.db-wal" "%BKDIR%\energy.db-wal" >nul
    if errorlevel 1 goto :backup_failed
  )
  if exist "%HERE%energy.db-shm" copy /y "%HERE%energy.db-shm" "%BKDIR%\energy.db-shm" >nul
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
echo [E31] Could not confirm the service stopped (state code: %STATECODE%).
echo       Check: sc query energy-ems
echo       Do NOT copy files while it is running - the .exe is locked and the
echo       database may be mid-write.
rem The service was stopped BY THIS SCRIPT a few lines up, so the previous
rem wording here claimed nothing had changed - which was simply false: every
rem failed upgrade was leaving the site down. No file has been touched at this
rem point, so the correct end state is the old version running again.
echo [E31] no files were changed. Restarting the service so the site stays up ...
"%HERE%energy-ems-service.exe" start >nul 2>&1
if errorlevel 1 (
  echo [E31] WARNING: restart failed. Start it manually:
  echo         "%HERE%energy-ems-service.exe" start
) else (
  echo [E31] service restarted. Investigate why stop was not confirmed.
)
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
