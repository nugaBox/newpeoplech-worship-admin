@echo off
setlocal EnableExtensions
chcp 65001 >nul
rem Homepage VIDEO_SERMON upload (log: app\data\logs\sermon-post-upload.log)
rem usage: sermon-post-upload.bat [YYYY-MM-DD]  (default: today)
call "%~dp0_env.bat" || exit /b 1
set "LOG=%ROOT%\app\data\logs\sermon-post-upload.log"
set "D=%~1"
if "%D%"=="" for /f %%T in ('""%PY%" -c "import datetime;print(datetime.date.today())""') do set "D=%%T"
echo ===== %date% %time% upload %D% ===== > "%LOG%"
"%PY%" -X utf8 scripts\upload_sermon_video.py --date %D% >> "%LOG%" 2>&1
echo EXIT_UPLOAD=%errorlevel% >> "%LOG%"
echo ===== DONE >> "%LOG%"
type "%LOG%"
call "%~dp0_finish.bat" 5
