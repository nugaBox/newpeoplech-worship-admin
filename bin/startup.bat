@echo off
setlocal EnableExtensions
chcp 65001 >nul
call "%~dp0_env.bat" || exit /b 1

for /f %%R in ('""%PY%" "%CTL%" running"') do set "RUNNING=%%R"
if /I "%RUNNING%"=="yes" (
  echo.
  echo [안내] 서버가 이미 실행 중입니다. ^(포트 %PORT%^)
  echo   http://127.0.0.1:%PORT%
  call "%~dp0_finish.bat" 5
  exit /b 0
)

echo.
echo ========================================
echo   예배 준비실 - 서버 시작 (포트 %PORT%)
echo ========================================
echo.

"%PY%" "%BIN%_start_server.py"

echo 서버 기동 확인 중...
"%PY%" "%CTL%" wait-up
if errorlevel 1 (
  echo.
  echo [오류] 서버가 시작되지 않았습니다.
  echo   app\data\logs\startup-error.log 를 확인하세요.
  call "%~dp0_finish.bat" 8
  exit /b 1
)

echo.
echo 서버를 백그라운드에서 시작했습니다. ^(창 없음^)
echo 브라우저: http://127.0.0.1:%PORT%
call "%~dp0_finish.bat" 3
