@echo off
rem ============================================================================
rem  Energy EMS - auto-start at boot WITHOUT WinSW / NSSM
rem  Uses a Windows Scheduled Task (runs as SYSTEM at startup).
rem  Run as Administrator - or just double-click: the script asks for UAC itself.
rem  Usage: install-autostart-task.bat [/quiet]
rem  Exit codes: 0 ok, E01 missing exe, E03 needs admin, E21 create failed, E22 run failed.
rem ============================================================================
setlocal EnableExtensions
cd /d "%~dp0"

set "QUIET="
if /i "%~1"=="/quiet" set "QUIET=1"

set "TASK_NAME=Energy EMS"
set "EXE=%~dp0energy_ems.exe"

if not exist "%EXE%" goto :no_exe

rem --- UAC self-elevation (same shape as install-service.bat) -----------------
net session >nul 2>&1
if errorlevel 1 (
  if defined QUIET (
    rem -PassThru + exit $p.ExitCode is required: Start-Process -Wait on its own
    rem returns 0 as soon as the child is launched-and-finished AS A PROCESS,
    rem and PowerShell's own exit code says nothing about whether the child
    rem succeeded. Without this, a successful elevated install would be
    rem reported as a failure by the parent, and a silent upgrade would
    rem roll back a perfectly good install.
    powershell -NoProfile -Command "$p = Start-Process -FilePath '%~f0' -ArgumentList '/quiet' -Verb RunAs -Wait -PassThru; if ($p) { exit $p.ExitCode } else { exit 1 }"
    exit /b %ERRORLEVEL%
  )
  echo [energy-ems] requesting administrator privileges ...
  powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
  exit /b 0
)

echo [energy-ems] registering startup task "%TASK_NAME%" ...
schtasks /create /tn "%TASK_NAME%" /tr "\"%EXE%\"" /sc onstart /delay 0000:30 /ru SYSTEM /rl HIGHEST /f
if errorlevel 1 goto :create_fail

if not defined QUIET echo [1/2] task registered (runs 30s after boot, as SYSTEM).
schtasks /run /tn "%TASK_NAME%"
if errorlevel 1 goto :run_fail
if not defined QUIET echo [2/2] task triggered.

echo.
echo [OK] Dashboard: http://127.0.0.1:8000/
echo      Verify : schtasks /query /tn "%TASK_NAME%"
echo      Remove : run uninstall-autostart-task.bat as Administrator.
rem The parentheses in the block below MUST be escaped. cmd.exe parses a whole
rem `if (` block before running any line of it, so a bare (WinSW) down there
rem closes the block early; the real closing paren then has nothing left to
rem close and cmd exits 255 with a syntax error instead of printing the note.
rem This is independent of the branch actually being taken, so the script also
rem failed in interactive mode - while the task had already been registered and
rem triggered. The site reads that as "not installed", reruns, or rolls back a
rem working install. So: `^(` and `^)` keep them as literal text.
rem Keep parens out of `rem` lines inside blocks as well - they are parsed too.
if not defined QUIET (
  echo.
  echo [NOTE] A scheduled task is not a service: it does not restart a crashed
  echo        process. For 7x24 unattended site use install-service.bat ^(WinSW^).
)
goto :done

:no_exe
echo [E01] energy_ems.exe not found in:
echo       %CD%
goto :fail

:no_admin
echo [E03] Administrator privileges required.
echo       Right-click this file -^> "Run as administrator".
goto :fail

:create_fail
echo [E21] schtasks /create failed. Check Task Scheduler service is running.
goto :fail

:run_fail
echo [E22] Task registered but could not be started now; it will run at next boot.
goto :fail

:fail
endlocal & exit /b 1

:done
endlocal & exit /b 0
