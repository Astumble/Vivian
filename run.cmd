@echo off
rem vivian-agent entry (launcher) -------------------------------------------------
rem The session's PowerShell execution policy is Restricted, which blocks `run.ps1`
rem when invoked directly (`& .\run.ps1` => UnauthorizedAccess). This launcher starts
rem Windows PowerShell 5.1 with -ExecutionPolicy Bypass for THIS process only; it
rem changes no machine policy. All real logic stays in run.ps1.
rem
rem Usage:  run.cmd                      (no args => open the desktop shell)
rem         run.cmd -Check
rem         run.cmd "your message"
rem         run.cmd -MessageFile .\prompt.txt -PermissionMode full
setlocal EnableExtensions

rem --- cmd.exe metacharacter guard -------------------------------------------
rem A free-form message is forwarded on a command line, so cmd.exe parses it BEFORE
rem PowerShell sees it: `&` would start a second command, `>` would redirect. Capture
rem the first positional argument with %~1 (the tilde strips the caller's quotes, so
rem the value itself never re-enters the command line unquoted here), then look for the
rem characters that cannot survive that trip. Matches are refused with a pointer at
rem -MessageFile, which never puts the text on a command line at all.
set "FIRST=%~1"
echo "%FIRST%" | findstr /C:"&" /C:"|" /C:">" /C:"<" /C:"^" >nul 2>nul
if not errorlevel 1 goto :special_chars

set "PS=powershell"
where pwsh >nul 2>nul && set "PS=pwsh"
%PS% -NoProfile -ExecutionPolicy Bypass -File "%~dp0run.ps1" %*
exit /b %ERRORLEVEL%

:special_chars
echo [vivian-agent] ERROR: the message contains one of  ^&  ^|  ^>  ^<  ^^  which cmd.exe
echo [vivian-agent] would split before PowerShell sees it.
echo [vivian-agent] Put the message in a file and pass it with -MessageFile instead:
echo [vivian-agent]     Set-Content .\prompt.txt -Value "your message" -Encoding utf8
echo [vivian-agent]     run.cmd -MessageFile .\prompt.txt
exit /b 2
