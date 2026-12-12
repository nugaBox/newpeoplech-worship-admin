@echo off
setlocal EnableExtensions
chcp 65001 >nul
rem Sermon title JPG + homepage VIDEO_SERMON dry-run (log: app\data\logs\sermon-post.log)
rem usage: sermon-post-check.bat [YYYY-MM-DD]  (default: today)
call "%~dp0_env.bat" || exit /b 1
set "LOG=%ROOT%\app\data\logs\sermon-post.log"
set "D=%~1"
if "%D%"=="" for /f %%T in ('""%PY%" -c "import datetime;print(datetime.date.today())""') do set "D=%%T"
echo ===== %date% %time% check %D% ===== > "%LOG%"
echo --- reboot >> "%LOG%"
call "%~dp0reboot.bat" >> "%LOG%" 2>&1
echo --- make_sermon_title >> "%LOG%"
"%PY%" -X utf8 scripts\make_sermon_title.py --date %D% >> "%LOG%" 2>&1
echo EXIT_TITLE=%errorlevel% >> "%LOG%"
echo --- upload dry-run >> "%LOG%"
"%PY%" -X utf8 scripts\upload_sermon_video.py --date %D% --dry-run >> "%LOG%" 2>&1
echo EXIT_DRYRUN=%errorlevel% >> "%LOG%"
echo ===== DONE >> "%LOG%"
type "%LOG%"
call "%~dp0_finish.bat" 5
