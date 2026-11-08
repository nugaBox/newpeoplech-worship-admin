@echo off

rem 실행 결과 확인 후 자동 종료 (pause 대용)

setlocal EnableExtensions

set "SEC=5"

if not "%~1"=="" set "SEC=%~1"

echo.

echo %SEC%초 후 창이 닫힙니다...

set /a _TICKS=%SEC%+1

ping 127.0.0.1 -n %_TICKS% >nul 2>&1

exit /b 0

