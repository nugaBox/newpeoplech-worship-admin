@echo off
setlocal EnableExtensions
chcp 65001 >nul
call "%~dp0_env.bat" || exit /b 1

echo.
echo ========================================
echo   예배 준비실 - 예배 대시보드 창 열기
echo ========================================
echo.

for /f %%R in ('""%PY%" "%CTL%" running"') do set "RUNNING=%%R"
if /I not "%RUNNING%"=="yes" (
  echo 서버가 꺼져 있어 먼저 시작합니다. ^(포트 %PORT%^)
  "%PY%" "%BIN%_start_server.py"
  "%PY%" "%CTL%" wait-up
  if errorlevel 1 (
    echo.
    echo [오류] 서버가 시작되지 않았습니다.
    echo   app\data\logs\startup-error.log 를 확인하세요.
    call "%~dp0_finish.bat" 8
    exit /b 1
  )
)

set "PYTHONIOENCODING=utf-8"
"%PY%" -m app.engines.dashboard_window
if errorlevel 1 (
  call "%~dp0_finish.bat" 8
  exit /b 1
)
call "%~dp0_finish.bat" 3
