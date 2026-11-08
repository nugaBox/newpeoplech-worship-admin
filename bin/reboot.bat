@echo off
setlocal EnableExtensions
chcp 65001 >nul
call "%~dp0_env.bat" || exit /b 1

echo.
echo ========================================
echo   예배 준비실 - 서버 재시작 (포트 %PORT%)
echo ========================================
echo.

for /f %%R in ('""%PY%" "%CTL%" running"') do set "RUNNING=%%R"
if /I "%RUNNING%"=="yes" (
  echo [1/3] 실행 중인 서버 종료...
  "%PY%" "%CTL%" kill >nul
  echo [2/3] 포트 해제 대기...
  "%PY%" "%CTL%" wait
) else (
  echo [1/3] 실행 중인 서버 없음
  echo [2/3] 건너뜀
)

echo [3/3] 서버 시작...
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
echo 재시작 요청을 보냈습니다. ^(창 없이 백그라운드 실행^)
echo 브라우저: http://127.0.0.1:%PORT%
call "%~dp0_finish.bat" 3
